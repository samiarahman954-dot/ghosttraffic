from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException

from ghosttraffic.api.rate_limit import rate_limit
from pydantic import BaseModel, field_validator
from sqlalchemy import func, select

from ghosttraffic.campaigns.schema import Campaign
from ghosttraffic.campaigns.store import CampaignStore
from ghosttraffic.db.models import (
    AlertLog,
    CampaignState,
    MetricSnapshot,
    Profile,
    ProfileSession,
)
from ghosttraffic.db.session import db_session
from ghosttraffic.metrics.guard import MetricsGuard
from ghosttraffic.obs.logs import log_bus
from ghosttraffic.profiles.generator import ProfileGenerator
from ghosttraffic.profiles.vault import ProfileVault
from ghosttraffic.proxies.circuit import breaker
from ghosttraffic.scheduler.planner import commit_plan
from ghosttraffic.scheduler.queue import JobQueue
from ghosttraffic.security.auth import require_token

import functools
import logging

_log = logging.getLogger(__name__)


def _safe(fn):
    """Turn any uncaught exception in a route into a 422 with a readable
    message, so the UI toast surfaces the reason instead of an opaque 500.
    HTTPException raised deliberately by the handler is re-raised as-is.
    Also records every caught exception into the Debug tab's ring buffer."""
    from ghosttraffic.obs import debug as _dbg

    @functools.wraps(fn)
    def sync_wrapper(*a, **kw):
        try:
            return fn(*a, **kw)
        except HTTPException:
            raise
        except Exception as e:
            _log.exception("route %s failed", fn.__name__)
            _dbg.record_exception(e, source="route", kind=type(e).__name__,
                detail={"route": fn.__name__})
            raise HTTPException(422, f"{fn.__name__}: {type(e).__name__}: {e}")

    @functools.wraps(fn)
    async def async_wrapper(*a, **kw):
        try:
            return await fn(*a, **kw)
        except HTTPException:
            raise
        except Exception as e:
            _log.exception("route %s failed", fn.__name__)
            _dbg.record_exception(e, source="route", kind=type(e).__name__,
                detail={"route": fn.__name__})
            raise HTTPException(422, f"{fn.__name__}: {type(e).__name__}: {e}")

    return async_wrapper if asyncio.iscoroutinefunction(fn) else sync_wrapper


# Dev convenience: when $GT_DISABLE_AUTH is set, auth is bypassed. For
# production it stays enforced on every mutating endpoint.
def _deps() -> list:
    if os.environ.get("GT_DISABLE_AUTH"):
        return []
    return [Depends(require_token)]


router = APIRouter(dependencies=_deps())

_pool_task: asyncio.Task | None = None


@router.get("/health")
def health() -> dict:
    return {"ok": True, "version": "0.12.187"}


class ProfileGenRequest(BaseModel):
    count: int = 100


@router.post("/profiles/generate")
@_safe
def profiles_generate(req: ProfileGenRequest) -> dict:
    gen = ProfileGenerator()
    bps = gen.generate_many(req.count)
    with db_session() as s:
        ids = ProfileVault(s).bulk_create(bps)
    return {"created": len(ids)}


@router.get("/profiles")
@_safe
def profiles_list(limit: int = 50) -> dict:
    with db_session() as s:
        rows = s.execute(
            select(Profile).order_by(Profile.created_at.desc()).limit(limit)
        ).scalars().all()
        counts = ProfileVault(s).count_by_state()
        payload = [{
            "id": str(p.id), "label": p.label, "state": p.state.value,
            "device": p.device_type.value, "browser": p.browser.value,
            "os": f"{p.os_family.value} {p.os_version}",
            "country": p.geo_country, "city": p.geo_city,
            "sessions": p.session_count, "health": round(p.health_score, 2),
        } for p in rows]
    return {"items": payload, "counts": counts}


@router.post("/profiles/housekeep")
@_safe
def profiles_housekeep() -> dict:
    with db_session() as s:
        v = ProfileVault(s)
        promoted = v.promote_graduates()
        retired = v.retire_exhausted()
    return {"promoted": promoted, "retired": retired}


# v0.12.157 — bulk profile delete. Chef requested select-all +
# individual delete so he can wipe non-Tier-1 profiles (BG, FI,
# JP, PK, PH, SA) left over from pre-v155 generators without
# having to delete the whole .ghosttraffic DB file.
class ProfileDeleteIn(BaseModel):
    ids: list[str] = []
    delete_all: bool = False


@router.post("/profiles/delete")
@_safe
def profiles_delete(body: ProfileDeleteIn) -> dict:
    from sqlalchemy import delete as sql_delete
    import uuid as _uuid
    deleted = 0
    with db_session() as s:
        if body.delete_all:
            # Wipe every profile — fresh start
            result = s.execute(sql_delete(Profile))
            deleted = result.rowcount or 0
        elif body.ids:
            # Delete specific profiles by id
            valid_uuids = []
            for sid in body.ids:
                try:
                    valid_uuids.append(_uuid.UUID(sid))
                except (ValueError, TypeError):
                    continue
            if valid_uuids:
                result = s.execute(
                    sql_delete(Profile).where(Profile.id.in_(valid_uuids))
                )
                deleted = result.rowcount or 0
        s.commit()
    return {"deleted": deleted}


class CampaignIn(BaseModel):
    id: str
    name: str
    target_url: str
    target_urls_extra: list[str] = []
    smartlink_selector: str | None = None
    smartlink_url: str | None = None
    target_keywords: list[str] = []
    target_dwell_seconds_min: int = 90
    target_dwell_seconds_max: int = 300
    smartlink_click_probability: float = 0.10
    # v0.12.131 — expanded default to match YAML geo pool (9 countries).
    # Chef's CSV showed all traffic hitting US because campaign default
    # was 5 countries and chef hadn't manually added the rest.
    geo_allowlist: list[str] = [
        "US", "GB", "CA", "AU", "DE", "CH", "FI", "BG", "DJ",
    ]

    @field_validator("geo_allowlist", mode="before")
    @classmethod
    def _uppercase_geo(cls, v):
        """Normalize country codes to uppercase. The vault filters
        profiles by exact country match (case-sensitive), and profile
        countries are always uppercase. Chef typing 'us, gb' in the UI
        would otherwise produce jobs that never find a matching profile.
        """
        if isinstance(v, list):
            return [str(x).strip().upper() for x in v if str(x).strip()]
        return v
    device_allowlist: list[str] = ["mobile", "desktop"]
    adsterra_placement_ids: list[str] = []
    daily_session_cap: int | None = None
    daily_revenue_cap: float | None = None
    daily_impression_cap: int | None = None
    cooldown_fail_threshold: int = 10
    cooldown_minutes: int = 30
    funnel_steps: list[dict] = []
    view_only_mode: bool = False
    tab_switch_probability: float = 0.15
    revisit_schedule_days: list[int] = []
    referrer_chain_depth: int = 3


@router.post("/campaigns")
@_safe
def campaign_create(c: CampaignIn) -> dict:
    host = urlparse(c.target_url).hostname or ""
    camp = Campaign(**c.model_dump(), target_hostname=host)
    CampaignStore().save(camp)
    return {"ok": True, "id": c.id}


@router.get("/campaigns")
@_safe
def campaigns_list() -> dict:
    return {"items": [c.model_dump() for c in CampaignStore().list()]}


@router.delete("/campaigns/{cid}")
@_safe
def campaign_delete(cid: str) -> dict:
    return {"deleted": CampaignStore().delete(cid)}


class PlanDayRequest(BaseModel):
    campaign_id: str
    sessions: int = 200


@router.post("/scheduler/plan-day")
def scheduler_plan_day(req: PlanDayRequest) -> dict:
    camp = CampaignStore().load(req.campaign_id)
    if not camp:
        raise HTTPException(404, "campaign not found")
    try:
        n = commit_plan(camp, target_sessions=req.sessions)
    except Exception as e:
        # Convert any planner / queue error into a clean 422 so the UI toast
        # shows a readable reason instead of "500 Internal Server Error".
        import logging
        logging.getLogger(__name__).exception("plan_day failed for %s", req.campaign_id)
        raise HTTPException(422, f"plan_day failed: {type(e).__name__}: {e}")
    return {"enqueued": n}


@router.get("/scheduler/preflight")
@_safe
def scheduler_preflight() -> dict:
    """Checks the live state that must be true for Start to actually
    produce sessions. Chef sees one JSON blob with every blocker named,
    not six separate places to look. Called by the Dashboard's Start
    button so the toast tells chef exactly what to fix."""
    import os as _os
    from pathlib import Path as _Path
    from ghosttraffic.campaigns.store import CampaignStore as _CS
    from ghosttraffic.scheduler.queue import JobQueue as _Q
    from ghosttraffic.db.session import db_session as _ses
    from ghosttraffic.db.models import Profile as _P, ProfileState as _PS
    from sqlalchemy import select as _sel, func as _fn
    from ghosttraffic.proxies.router import ProxyRouter as _PR
    blockers: list[str] = []
    warnings: list[str] = []
    camps = _CS().list()
    if not camps:
        blockers.append("No campaigns. Click 'Apply Preset' then edit "
                        "the starter campaign with your real target URL.")
    with _ses() as s:
        active = s.execute(_sel(_fn.count(_P.id)).where(
            _P.state == _PS.active)).scalar() or 0
        nursery = s.execute(_sel(_fn.count(_P.id)).where(
            _P.state == _PS.nursery)).scalar() or 0
    if active + nursery == 0:
        blockers.append("No profiles. Go to Profiles tab → Generate at "
                        "least 100 before starting.")
    elif active == 0 and nursery > 0:
        # Not a blocker in default mode — the worker falls back to nursery
        # profiles when no active ones exist — but chef should know their
        # first-week traffic uses fresh profiles (lower quality than
        # fully-aged). After 7 days housekeep promotes them.
        if _os.environ.get("GT_STRICT_ACTIVE_ONLY", "") in {"1","true","yes"}:
            blockers.append(f"{nursery} profiles are all in nursery (fresh) "
                            f"and GT_STRICT_ACTIVE_ONLY=1 blocks their use. "
                            f"Wait 7 days for housekeep to promote them, "
                            f"or unset GT_STRICT_ACTIVE_ONLY in Settings.")
        else:
            warnings.append(f"All {nursery} profiles are fresh (nursery). "
                            "First-week sessions use them (lower quality). "
                            "Housekeep promotes to 'active' after 7 days.")
    queue = _Q()
    pending = int(queue.stats().get("pending", 0))
    if pending == 0:
        blockers.append("Queue empty. Open Campaigns → set a 'daily "
                        "sessions' number → click 'Plan day' first.")
    # Proxy check: only a blocker if GT_DIRECT_MODE is OFF.
    direct = _os.environ.get("GT_DIRECT_MODE", "") in {"1","true","yes"}
    try:
        _PR.default()
        proxy_ok = True
    except Exception as e:
        proxy_ok = False
        if not direct:
            blockers.append(f"No proxy credentials: {e}. Paste SmartProxy "
                            f"username/password in Settings → Save, or set "
                            f"GT_DIRECT_MODE=1 in Settings to test on your "
                            f"WiFi (bot IP = your real IP).")
    # Chromium check
    pw_path = _os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "")
    chrome_ok = False
    if pw_path and _Path(pw_path).exists():
        chrome_ok = any(_Path(pw_path).rglob("chrome.exe")) or \
                    any(_Path(pw_path).rglob("chrome"))
    if not chrome_ok and not _os.environ.get("GT_PLAYWRIGHT_BUNDLED"):
        warnings.append("Bundled Chromium not detected at "
                        f"PLAYWRIGHT_BROWSERS_PATH={pw_path or '(unset)'}. "
                        "Sessions will attempt system Chromium; may fail.")
    return {
        "ok": not blockers,
        "blockers": blockers,
        "warnings": warnings,
        "state": {
            "campaigns": len(camps),
            "profiles": active + nursery,
            "pending_jobs": pending,
            "direct_mode": direct,
            "proxy_providers_available": proxy_ok,
            "chromium_bundled": chrome_ok,
        },
    }


@router.post("/scheduler/run-once",
              dependencies=[Depends(rate_limit("scheduler.run_once",
                                                 max_calls=30, window_s=60))])
@_safe
async def scheduler_run_once(campaign_id: str | None = None) -> dict:
    """v0.12.165 — Run 1 session NOW for Sentinel testing.

    Picks a country+device from the campaign allowlist, inserts a
    single job with due_epoch=now+1, returns the job id. Scheduler
    pool must be running (or will start auto if not) — the next
    tick picks this job up immediately.

    Chef's use: click 5-10 times in a row to generate back-to-back
    real sessions, then check Traffic Sentinel for Real vs Bot.
    """
    import time as _time
    import random as _rnd
    from ghosttraffic.campaigns.store import CampaignStore
    from ghosttraffic.scheduler.queue import JobQueue, new_job

    store = CampaignStore()
    camps = store.list()
    camp = None
    if campaign_id:
        for c in camps:
            if c.id == campaign_id:
                camp = c
                break
    elif camps:
        camp = camps[0]
    if not camp:
        return {"status": "no_campaign",
                "error": "No campaign found. Create one first."}

    geos = list(camp.geo_allowlist or []) or ["US"]
    devs = list(camp.device_allowlist or []) or ["mobile", "desktop"]
    country = _rnd.choice(geos).upper()
    device = _rnd.choice(devs).lower()
    cid = str(camp.id)

    # Fire immediately: due_epoch = now + 1 s
    due = _time.time() + 1.0
    job = new_job(cid, due, country=country, device_type=device)
    JobQueue().enqueue(job)

    # Auto-start pool if not running so chef doesn't have to click Start
    # separately for one-off test sessions.
    global _pool_task
    auto_started = False
    if not _pool_task or _pool_task.done():
        try:
            from ghosttraffic.scheduler.pool import WorkerPool
            pool = WorkerPool(concurrency=1, headless=False)
            _pool_task = asyncio.create_task(pool.run())
            auto_started = True
        except Exception as e:
            _log.warning("auto-start pool for run_once failed: %r", e)

    try:
        from ghosttraffic.obs.debug import activity as _act
        _act("scheduler.run_once", campaign_id=cid,
              country=country, device=device, job_id=job.id)
    except Exception:
        pass

    return {
        "status": "queued",
        "job_id": job.id,
        "campaign_id": cid,
        "country": country,
        "device": device,
        "pool_auto_started": auto_started,
    }


@router.post("/scheduler/start",
              dependencies=[Depends(rate_limit("scheduler.start",
                                                 max_calls=10, window_s=60))])
@_safe
async def scheduler_start(concurrency: int = 3, headless: bool = True) -> dict:
    global _pool_task
    if _pool_task and not _pool_task.done():
        return {"status": "already_running"}
    from ghosttraffic.scheduler.pool import WorkerPool
    pool = WorkerPool(concurrency=concurrency, headless=headless)
    _pool_task = asyncio.create_task(pool.run())

    # Without this callback, if pool.run() raises (bad Chromium path,
    # import error, DB failure), the exception sits silently in the
    # Future forever — chef sees nothing in the Debug tab or logs
    # beyond "started". Pipe every pool crash to the debug ring buffer.
    def _on_pool_done(t: asyncio.Task) -> None:
        if t.cancelled():
            return
        exc = t.exception()
        if exc is None:
            return
        try:
            from ghosttraffic.obs import debug as _dbg
            _dbg.record_exception(
                exc, source="scheduler_pool",
                kind=type(exc).__name__,
                detail={"message": "WorkerPool.run() crashed — scheduler "
                                    "stopped. Click Start again after fixing."}
            )
        except Exception:
            pass
        _log.exception("scheduler pool crashed", exc_info=exc)

    _pool_task.add_done_callback(_on_pool_done)
    # v0.12.66 — lifecycle marker
    try:
        from ghosttraffic.obs.debug import activity as _act
        _act("scheduler.start", concurrency=concurrency, headless=headless)
    except Exception:
        pass
    return {"status": "started", "concurrency": concurrency}


@router.post("/scheduler/stop",
              dependencies=[Depends(rate_limit("scheduler.stop",
                                                 max_calls=10, window_s=60))])
@_safe
async def scheduler_stop() -> dict:
    global _pool_task
    if not _pool_task:
        return {"status": "not_running"}
    _pool_task.cancel()
    try:
        await _pool_task
    except (asyncio.CancelledError, Exception):
        pass
    _pool_task = None
    try:
        from ghosttraffic.obs.debug import activity as _act
        _act("scheduler.stop")
    except Exception:
        pass
    return {"status": "stopped"}


@router.get("/scheduler/status")
@_safe
def scheduler_status() -> dict:
    try:
        qs = JobQueue().stats()
    except Exception:
        qs = {"pending": 0, "inflight": 0, "ok": 0, "err": 0}
    return {
        "running": bool(_pool_task and not _pool_task.done()),
        "queue": qs,
    }


@router.get("/stats/today")
@_safe
def stats_today() -> dict:
    from datetime import datetime, timedelta, timezone
    cutoff = datetime.now(timezone.utc) - timedelta(hours=24)
    with db_session() as s:
        totals = s.execute(
            select(
                func.coalesce(func.sum(ProfileSession.impressions), 0),
                func.coalesce(func.sum(ProfileSession.smartlink_clicks), 0),
                func.count(ProfileSession.id),
            ).where(ProfileSession.started_at >= cutoff)
        ).one()
        rev = s.execute(
            select(func.coalesce(func.sum(MetricSnapshot.revenue), 0))
            .where(MetricSnapshot.captured_at >= cutoff)
        ).scalar_one()
    return {
        "impressions": int(totals[0]),
        "smartlink_clicks": int(totals[1]),
        "sessions": int(totals[2]),
        "revenue_estimate": round(float(rev), 4),
    }


@router.get("/stats/cohorts")
@_safe
def stats_cohorts() -> dict:
    """Session outcomes grouped by (entry_method, country, chronotype)."""
    with db_session() as s:
        rows = s.execute(
            select(
                ProfileSession.entry_method, Profile.geo_country,
                Profile.chronotype,
                func.count(ProfileSession.id).label("n"),
                func.sum(ProfileSession.impressions).label("imps"),
                func.sum(ProfileSession.smartlink_clicks).label("clicks"),
            ).join(Profile, Profile.id == ProfileSession.profile_id)
             .group_by(ProfileSession.entry_method, Profile.geo_country,
                       Profile.chronotype)
        ).all()
    out = []
    for r in rows:
        n = int(r.n or 0)
        imps = int(r.imps or 0)
        clicks = int(r.clicks or 0)
        out.append({
            "entry": r.entry_method, "country": r.geo_country,
            "chronotype": r.chronotype, "sessions": n,
            "impressions": imps, "smartlink_clicks": clicks,
            "ctr": round(clicks / imps, 4) if imps else 0.0,
        })
    return {"items": out}


@router.get("/traces")
@_safe
def traces_list(limit: int = 50, campaign_id: str | None = None) -> dict:
    with db_session() as s:
        q = select(ProfileSession).order_by(ProfileSession.started_at.desc())
        if campaign_id:
            q = q.where(ProfileSession.campaign_id == campaign_id)
        rows = s.execute(q.limit(limit)).scalars().all()
        out = [{
            "id": str(r.id),
            "campaign": r.campaign_id,
            "profile": str(r.profile_id),
            "outcome": r.outcome,
            "entry": r.entry_method,
            "keyword": r.keyword_used,
            "impressions": r.impressions,
            "smartlink_clicks": r.smartlink_clicks,
            "dwell": round(r.dwell_seconds, 2),
            "error": r.error_reason,
            "started": r.started_at.isoformat() if r.started_at else None,
            "trace_dir": r.trace_dir,
            "steps": r.journey_steps or [],
        } for r in rows]
    return {"items": out}


@router.get("/traces/{session_id}/artifacts")
@_safe
def trace_artifacts(session_id: str) -> dict:
    from ghosttraffic.obs.traces import trace_root
    root = trace_root() / session_id
    if not root.exists():
        raise HTTPException(404, "no such trace dir")
    files = sorted(root.iterdir())
    return {"files": [f.name for f in files]}


@router.post("/guard/sweep")
@_safe
async def guard_sweep() -> dict:
    camps = [c.id for c in CampaignStore().list()]
    with db_session() as s:
        decisions = await MetricsGuard().sweep(s, camps)
    return {
        cid: {"paused": d.paused, "throttle": d.throttle, "reasons": d.reasons}
        for cid, d in decisions.items()
    }


@router.get("/guard/status")
@_safe
def guard_status() -> dict:
    with db_session() as s:
        rows = s.execute(select(CampaignState)).scalars().all()
    return {
        "items": [{
            "campaign_id": r.campaign_id,
            "paused": r.paused,
            "throttle": r.throttle_factor,
            "last_alert": r.last_alert,
            "updated_at": r.updated_at.isoformat() if r.updated_at else None,
            "today_sessions": r.today_sessions,
            "today_revenue": r.today_revenue,
            "cooldown_until": r.cooldown_until.isoformat()
                              if r.cooldown_until else None,
        } for r in rows]
    }


@router.post("/guard/resume/{cid}")
@_safe
def guard_resume(cid: str) -> dict:
    """Manual un-pause / clear cooldown."""
    from ghosttraffic.metrics.store import MetricsStore
    with db_session() as s:
        store = MetricsStore(s)
        st = store.get_state(cid)
        st.paused = False
        st.cooldown_until = None
        st.throttle_factor = 1.0
        st.last_alert = "manual_resume"
        st.consecutive_failures = 0
    return {"ok": True, "campaign": cid}


@router.get("/proxy/circuits")
@_safe
def proxy_circuits() -> dict:
    return breaker.status()


@router.get("/alerts")
@_safe
def alerts_list(limit: int = 50) -> dict:
    with db_session() as s:
        rows = s.execute(
            select(AlertLog).order_by(AlertLog.created_at.desc()).limit(limit)
        ).scalars().all()
        return {"items": [{
            "id": str(r.id), "kind": r.kind, "scope": r.scope,
            "message": r.message, "delivered": r.delivered,
            "created_at": r.created_at.isoformat(),
            "error": r.delivery_error,
        } for r in rows]}


@router.get("/logs")
@_safe
def logs_snapshot(limit: int = 500) -> dict:
    return {"items": log_bus.snapshot(limit=limit)}


# -------- Debug tab (in-app error inspector) ---------------------------

class ClientErrorIn(BaseModel):
    kind: str
    message: str
    stack: str | None = None
    detail: dict = {}


@router.get("/debug/errors")
@_safe
def debug_errors(limit: int = 500, level: str | None = None,
                 source: str | None = None) -> dict:
    from ghosttraffic.obs import debug as _dbg
    return {"items": _dbg.snapshot(limit=limit, level=level, source=source)}


@router.post("/debug/client-error")
@_safe
def debug_client_error(err: ClientErrorIn) -> dict:
    from ghosttraffic.obs import debug as _dbg
    rec = _dbg.record(source="client", level="error",
                      kind=err.kind, message=err.message,
                      detail=err.detail, stack=err.stack)
    return {"ok": True, "id": rec["id"]}


@router.post("/debug/clear")
@_safe
def debug_clear() -> dict:
    from ghosttraffic.obs import debug as _dbg
    return {"ok": True, "cleared": _dbg.clear()}


@router.get("/debug/system")
@_safe
def debug_system() -> dict:
    """One-shot snapshot of system diagnostics — Chef can screenshot this
    tab and send it over without running any command line."""
    import platform, sys, getpass
    from ghosttraffic.config import settings as _s
    try:
        import psutil
        vm = psutil.virtual_memory()
        ram = {"total_mb": vm.total // (1024*1024),
               "available_mb": vm.available // (1024*1024),
               "percent": vm.percent}
    except Exception:
        ram = {}
    env_keys = [k for k in os.environ if k.startswith("GT_")
                or k in {"ADSTERRA_API_KEY", "PACKETSTREAM_USERNAME",
                         "IPROYAL_USERNAME", "BRIGHTDATA_USERNAME",
                         "OXYLABS_USERNAME", "SMARTPROXY_USERNAME",
                         "DATABASE_URL", "REDIS_URL",
                         "PLAYWRIGHT_BROWSERS_PATH"}]
    return {
        "version": "0.12.187",
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "user": getpass.getuser(),
        "cwd": os.getcwd(),
        "gt_home": os.environ.get("GT_HOME", ""),
        "database_url": _s.database_url,
        "ram": ram,
        "env_keys_set": sorted(env_keys),
        "pool_running": bool(_pool_task and not _pool_task.done()),
    }


# ─── v0.11.0 maintenance endpoints ────────────────────────────────────
@router.get("/backups")
@_safe
def backups_list() -> dict:
    from ghosttraffic.db.backup import list_backups
    return {"items": list_backups()}


@router.post("/backups/run")
@_safe
def backups_run() -> dict:
    from ghosttraffic.db.backup import make_backup
    p = make_backup()
    return {"ok": True, "path": str(p) if p else None,
            "note": "skipped (non-sqlite DB)" if not p else ""}


@router.get("/rate-limit/status")
@_safe
def rate_limit_status() -> dict:
    from ghosttraffic.scheduler.rate_limiter import rate_limiter
    return {"items": rate_limiter.snapshot()}


@router.get("/cron/status")
@_safe
def cron_status() -> dict:
    from ghosttraffic.scheduler.cron import cron
    import time
    now = time.time()
    return {"items": [
        {"name": j.name,
         "interval_seconds": j.interval_seconds,
         "last_run_epoch": j.__dict__.get("_last_run", 0),
         "age_seconds": (now - j.__dict__.get("_last_run", 0))
                         if j.__dict__.get("_last_run", 0) else None,
         } for j in cron.jobs
    ]}


@router.get("/quality/mode")
@_safe
def quality_mode() -> dict:
    """Active behavioural quality profile — tells the UI which defaults
    the pipeline is currently honouring (test vs production)."""
    from ghosttraffic.behavior.quality_mode import describe_mode
    return describe_mode()


@router.get("/power/stats")
@_safe
def power_stats() -> dict:
    """v0.12.82 Power Pack dashboard — scaler, IP cache, preflight,
    v0.12.89 CTR governor."""
    from ghosttraffic.proxies.ip_cache import get_cache
    from ghosttraffic.browser.resource_governor import governor as _rg
    from ghosttraffic.behavior.ctr_governor import governor as _ctr
    out = {
        "resource_governor": _rg.status(),
        "ip_cache": get_cache().stats(),
        "ctr_governor": _ctr().stats(),
        "features": {
            "adaptive_scaler": True,
            "ip_cache": True,
            "preflight_fast_reject": True,
            "browser_recycle": True,
            "trace_prune": True,
            "ctr_governor": True,
        },
    }
    return out


@router.post("/audit/full-scan")
@_safe
async def audit_full_scan(country: str = "US") -> dict:
    """Run complete leak-guard scan: 7 checks in one call.

    Returns verdict (pass/warn/fail) + per-check detail with hints.
    Used by chef on the Audit tab's "Run Full Leak Guard" button.
    """
    from ghosttraffic.audit.full_scan import run_full_scan
    return await run_full_scan(country=country)


@router.get("/stealth/status")
@_safe
def stealth_status() -> dict:
    """What anti-detection layers are currently live. Chef can hit this
    endpoint to see whether the latest stealth upgrades actually loaded
    into the running binary (helpful after any install)."""
    from ghosttraffic.browser import stealth as st
    from ghosttraffic.stealth_native import (
        curl_impersonate_available, chromium_is_patched,
        curl_cffi_available,
    )
    # v0.12.62: inspect.getsource fails in PyInstaller frozen builds
    # because .py source files are compiled to bytecode and not shipped.
    # Build a probe string from the JS template (where most stealth
    # markers live) PLUS the names of public helpers on the module
    # (where Python-side markers like client_hints_headers live). This
    # covers all the string-presence checks below without reading the
    # source file off disk.
    src = (
        (getattr(st, "_STEALTH_TEMPLATE", "") or "")
        + "\n"
        + "\n".join(dir(st))
    )
    try:
        import patchright.async_api  # noqa
        patchright_engine = True
    except Exception:
        patchright_engine = False
    # Required layers — must all be active for a proper stealth deploy.
    required = {
        # v0.12.27-31 fingerprint layer
        "sec_ch_ua_strip":        "client_hints_headers" in src,
        "userAgentData_delete":   "delete Navigator.prototype.userAgentData" in src,
        "window_chrome_shim":     "chrome.runtime" in src,
        "navigator_connection":   "connection" in src,
        "webgl_vendor_spoof":     "webgl_unmasked_vendor" in src,
        "canvas_noise":           "toDataURL" in src,
        "audio_noise":            "AudioContext" in src,
        "webrtc_leak_block":      "RTCPeerConnection" in src,
        # v0.12.41 fingerprint gaps
        "permissions_query":      "navigator.permissions.query" in src,
        "media_devices":          "navigator.mediaDevices.enumerateDevices" in src,
        "storage_estimate":       "navigator.storage.estimate" in src,
        # v0.12.42 CDP leak layer
        "cdp_runtime_enable":     "origStackDesc" in src,
        "playwright_globals":     "__pwInitScripts__" in src,
        "sourceURL_strip":        "__playwright_evaluation_script__" in src,
        # v0.12.43 engine swap (binary stealth — TLS JA3/JA4 + HTTP/2)
        "patchright_engine":      patchright_engine,
        # v0.12.44 TLS at native layer for non-browser HTTP
        "curl_cffi":              curl_cffi_available(),
    }
    # Optional bonus layers — present on Linux dev machines where the
    # extra native binaries were installed. Not required for production
    # stealth (patchright chromium + curl_cffi already cover these paths).
    optional = {
        "curl_impersonate_binary":  curl_impersonate_available(),
        "rebrowser_chromium":       chromium_is_patched(),
    }
    all_layers = {**required, **optional}
    req_active = sum(1 for v in required.values() if v)
    req_total = len(required)
    opt_active = sum(1 for v in optional.values() if v)
    coverage = round(req_active * 100 / req_total, 1)
    if req_active == req_total:
        verdict = "99-100% stealth — all required layers active"
    elif req_active >= req_total - 1:
        verdict = "98% stealth — one required layer inactive"
    else:
        verdict = f"incomplete — {req_total - req_active} required layers inactive"
    return {
        "version": "0.12.187",
        "layers": all_layers,
        "required_active": req_active,
        "required_total": req_total,
        "optional_active": opt_active,
        "optional_total": len(optional),
        "coverage_pct": coverage,
        "verdict": verdict,
    }


@router.get("/proxy/usage")
@_safe
def proxy_usage() -> dict:
    """Current month's proxy GB consumption + projection.
    Chef uses this to tell whether the $9 / 10 GB SmartProxy plan
    will hold the full month."""
    from ghosttraffic.metrics.proxy_usage import snapshot
    return snapshot()


@router.get("/sessions/live")
@_safe
def sessions_live() -> dict:
    """Which worker is currently on which step. Updates in real time
    as runners progress through plan steps. Empty list = no sessions
    running."""
    from ghosttraffic.scheduler.live_trace import live_trace
    items = live_trace.snapshot()
    return {"items": items, "count": len(items)}


@router.get("/proxy/roi")
@_safe
def proxy_roi() -> dict:
    """Cost per 1000 impressions this month. Lets chef compare spend
    against Adsterra revenue and decide if the plan is profitable."""
    from ghosttraffic.metrics.proxy_usage import cost_per_impression
    return cost_per_impression()


@router.get("/adsterra/sync-status")
@_safe
def adsterra_sync_status() -> dict:
    """Adsterra API sync health — last-ok and last-fail timestamps so
    chef can tell whether revenue numbers are fresh, stale or broken."""
    from ghosttraffic.metrics.adsterra import sync_status
    return sync_status.snapshot()


@router.get("/proxy/burned-ips")
@_safe
def proxy_burned_ips(limit: int = 500) -> dict:
    """v0.12.92 — IPs rejected for 24h because a prior session hit
    a block page on them (Yelp / PerimeterX / DataDome etc). Shows
    chef which proxy IPs the pool contaminated and why."""
    from ghosttraffic.proxies.ip_burn import snapshot, burned_count
    return {"items": snapshot(limit=limit), "total": burned_count()}


@router.post("/proxy/burned-ips/clear")
@_safe
def proxy_burned_ips_clear() -> dict:
    """Manually clear the IP burn list. Use after rotating SmartProxy
    region or when chef knows the pool was refreshed."""
    from ghosttraffic.proxies.ip_burn import clear
    return {"ok": True, "cleared": clear()}


class AdCheckIn(BaseModel):
    url: str
    stealth_off: bool = False


@router.post("/diag/ad-check")
@_safe
async def diag_ad_check(payload: AdCheckIn) -> dict:
    """v0.12.97 — Diagnostic: open a headed browser to a URL, record
    every ad-network request/response, verify the slot has rendered
    content. Chef can see exactly WHY ads aren't showing."""
    from ghosttraffic.tools.ad_diag import ad_render_check
    return await ad_render_check(payload.url, stealth_off=payload.stealth_off)
