from __future__ import annotations

import asyncio
import logging
import os
import random as _r
import socket
import uuid as _uuid
from datetime import datetime, timedelta, timezone

from ghosttraffic.behavior.actor import Actor
from ghosttraffic.browser.controller import BrowserController
from ghosttraffic.campaigns.schema import Campaign
from ghosttraffic.campaigns.store import CampaignStore
from ghosttraffic.db.models import CampaignState, DeviceType, ProfileSession, ProfileState
from ghosttraffic.db.session import db_session
from ghosttraffic.journeys.planner import build_plan
from ghosttraffic.journeys.runner import JourneyRunner
from ghosttraffic.metrics.store import MetricsStore
from ghosttraffic.obs.alerts import alert_sink
from ghosttraffic.obs.metrics_prom import prom
from ghosttraffic.obs.traces import TraceRecorder
from ghosttraffic.profiles.vault import ProfileVault
from ghosttraffic.proxies.router import ProxyRouter, ProxyUnavailable
from ghosttraffic.scheduler.queue import Job

log = logging.getLogger(__name__)


def _today_utc_str() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _reset_counters_if_new_day(state: CampaignState) -> None:
    today = _today_utc_str()
    if state.counter_date != today:
        state.counter_date = today
        state.today_sessions = 0
        state.today_revenue = 0.0


def _over_budget(camp: Campaign, state: CampaignState) -> str | None:
    if camp.daily_session_cap is not None \
            and state.today_sessions >= camp.daily_session_cap:
        return f"session_cap:{camp.daily_session_cap}"
    if camp.daily_revenue_cap is not None \
            and state.today_revenue >= camp.daily_revenue_cap:
        return f"revenue_cap:{camp.daily_revenue_cap:.2f}"
    return None


def _headless_default(fallback: bool) -> bool:
    """Read GT_HEADLESS env flag. 0/false/no → headed (browser visible).
    Anything else (including unset) → the passed fallback, which the
    scheduler-start route defaults to True. Chef can flip it in Settings →
    Runtime flags → GT_HEADLESS to actually see browser windows pop up.

    v0.12.109: when GT_USE_CHROME is on (default), prefer HEADED mode
    because headless Chrome lacks real paint/focus events, detectable
    by tier-1 ad bot detection (Adsterra, DataDome, Akamai). Patchright
    maintainers specifically recommend headed when using real Chrome.
    """
    raw = os.environ.get("GT_HEADLESS", "").strip().lower()
    if raw in {"0", "false", "no", "off"}:
        return False
    if raw in {"1", "true", "yes", "on"}:
        return True
    # No explicit setting — if Chrome mode is on, default HEADED
    raw_uc = os.environ.get("GT_USE_CHROME", "1").strip().lower()
    chrome_mode = raw_uc not in ("0", "false", "no", "off")
    if chrome_mode:
        return False  # headed
    return fallback


class Worker:
    def __init__(self, worker_id: str | None = None, headless: bool = True) -> None:
        self.id = worker_id or f"{socket.gethostname()}-{_uuid.uuid4().hex[:6]}"
        self.headless = _headless_default(headless)
        self.campaigns = CampaignStore()
        self.controller = BrowserController(headless=self.headless)
        # Chromium RAM slowly bloats across long runs. After this many
        # sessions, the browser controller is rebuilt — frees any leaked
        # process memory and keeps RAM stable for month-long runs. Tuned
        # down from 100 to 25 (v0.12.40) for chef's 8 GB RAM headroom.
        # Tunable via GT_WORKER_SESSIONS_PER_CYCLE; 0 disables the recycle.
        try:
            self.sessions_per_cycle = int(os.environ.get(
                "GT_WORKER_SESSIONS_PER_CYCLE", "25"))
        except ValueError:
            self.sessions_per_cycle = 25
        self._session_counter = 0
        # Direct mode = use the local WiFi connection, no proxy. For testing
        # and understanding the system before buying residential bandwidth.
        # Opt-in via env flag so production can't drift into it by accident.
        self.direct_mode = os.environ.get("GT_DIRECT_MODE", "") in {"1", "true", "yes"}
        try:
            self.router = ProxyRouter.default()
        except RuntimeError as e:
            if self.direct_mode:
                log.info("Direct mode on — running without proxy. All traffic "
                         "goes through the machine's real IP. Testing only.")
                self.router = None
            else:
                log.error("No proxy providers available: %s", e)
                self.router = None

    def _refresh_mode(self) -> None:
        """Re-read env every job. Chef can flip GT_DIRECT_MODE or paste
        proxy credentials from the Settings tab mid-run, and we pick it
        up on the next job without a restart."""
        direct_now = (os.environ.get("GT_DIRECT_MODE", "")
                      in {"1", "true", "yes"})
        # Always try to rebuild the router — if creds just became
        # available, this will succeed; if they just went away, this will
        # clear it to None.
        try:
            new_router = ProxyRouter.default()
        except RuntimeError:
            new_router = None
        if new_router is not self.router or direct_now != self.direct_mode:
            self.router = new_router
            self.direct_mode = direct_now
            if self.router:
                log.info("worker %s: router rebuilt — providers available",
                         self.id)
            elif self.direct_mode:
                log.info("worker %s: direct mode active (no proxy, real IP)",
                         self.id)

    async def run_one(self, job: Job) -> bool:
        # v0.12.173 — publish a live-trace entry IMMEDIATELY so the
        # Dashboard's "Live sessions" matches "inflight" the moment
        # this worker takes a job. Previously the trace only appeared
        # after proxy canary probe (30-60s), so inflight showed 2
        # while live showed 1 during proxy acquire. The step name
        # updates as we progress (preflight → profile → proxy →
        # browser_launch). Wrap the whole method so early returns
        # also clear (the existing finally below only fires on the
        # hot path through browser launch).
        from ghosttraffic.scheduler.live_trace import live_trace
        live_trace.set_step(self.id, session_id="",
                            campaign_id=job.campaign_id,
                            profile_label="(acquiring)",
                            step="preflight")
        try:
            return await self._run_one_inner(job)
        finally:
            # Defensive clear — if we returned early before reaching
            # the inner finally, the trace would otherwise leak.
            try:
                live_trace.clear(self.id)
            except Exception:
                pass

    async def _run_one_inner(self, job: Job) -> bool:
        from ghosttraffic.scheduler.live_trace import live_trace
        self._refresh_mode()
        # v0.12.82 Power Pack — preflight fast-reject: cheap checks
        # before paying the 2-3s Chromium launch cost. Saves CPU + RAM
        # when a session is doomed anyway (campaign paused, bad target,
        # challenge storm, daily cap hit).
        try:
            from ghosttraffic.scheduler.preflight import preflight
            block = preflight(job.campaign_id)
            if block:
                reason, hint = block
                log.info("preflight skip job=%s %s: %s",
                         job.id, reason, hint)
                return False
        except Exception as e:
            log.debug("preflight error (non-fatal): %r", e)
        # Periodic browser recycle — before every Nth session, rebuild
        # the BrowserController so leaked Chromium memory from previous
        # sessions is reclaimed. Chef sees steady RAM on long runs.
        if (self.sessions_per_cycle > 0
                and self._session_counter > 0
                and self._session_counter % self.sessions_per_cycle == 0):
            log.info("worker %s: recycling browser controller after %d "
                     "sessions (memory reclaim)",
                     self.id, self._session_counter)
            # Dropping the old controller lets Python GC release its
            # Playwright state; the fresh instance starts clean. Each
            # session's Chromium process is already closed by the
            # session() context manager, so nothing is leaking here —
            # the benefit is draining Playwright's own Python-side
            # caches that build up over hundreds of sessions.
            self.controller = BrowserController(headless=self.headless)
        self._session_counter += 1
        if not self.router and not self.direct_mode:
            log.warning("no proxy router; skipping job "
                        "(set GT_DIRECT_MODE=1 to test without proxy)")
            return False

        camp = self.campaigns.load(job.campaign_id)
        if not camp:
            log.warning("campaign missing %s", job.campaign_id)
            return False

        now = datetime.now(timezone.utc)

        # --- state checks: pause / throttle / cooldown / budget --------
        with db_session() as s:
            store = MetricsStore(s)
            state = store.get_state(job.campaign_id)
            _reset_counters_if_new_day(state)

            if state.paused:
                log.info("campaign %s paused by guard — dropping job",
                         job.campaign_id)
                return False
            # SQLite drops tz from DateTime(timezone=True) columns, so
            # cooldown_until comes back naive even though we wrote it
            # tz-aware. Treat a naive value as UTC so the comparison
            # with our tz-aware `now` works on every DB backend.
            cd = state.cooldown_until
            if cd is not None and cd.tzinfo is None:
                cd = cd.replace(tzinfo=timezone.utc)
            if cd and cd > now:
                log.info("campaign %s in fail-cooldown until %s",
                         job.campaign_id, state.cooldown_until)
                return False
            if state.throttle_factor < 1.0 \
                    and _r.random() > state.throttle_factor:
                log.info("campaign %s throttled — skipping", job.campaign_id)
                return False

            cap = _over_budget(camp, state)
            if cap:
                log.info("campaign %s over budget: %s", job.campaign_id, cap)
                if not state.paused:
                    state.paused = True
                    state.last_alert = f"budget:{cap}"
                    await alert_sink.emit(
                        "budget", job.campaign_id,
                        f"daily cap reached: {cap}; auto-paused",
                    )
                return False

            live_trace.set_step(self.id, session_id="",
                                campaign_id=job.campaign_id,
                                profile_label="(acquiring)",
                                step="profile_acquire")
            v = ProfileVault(s)
            # In direct (test) mode, don't enforce nursery aging — the test is
            # about proving the pipeline works, not about realistic traffic
            # patterns. Likewise relax the country+device filter progressively:
            # try exact match first, then drop device, then drop country, then
            # drop nursery/active distinction. Keeps small test runs on fresh
            # profiles from stalling with "no eligible profile".
            # Try active first (fully-aged, warmed up). Fall back to
            # nursery so chef's first day works: a fresh install has only
            # nursery profiles, and the 7-day graduation means NO jobs
            # would run for a week without this fallback. Nursery
            # profiles already carry synthetic history (seeded by the
            # age_nursery cron), so they're not raw — they look like
            # existing users. Chef can tighten via GT_STRICT_ACTIVE_ONLY=1.
            states_to_try = [ProfileState.active]
            if os.environ.get("GT_STRICT_ACTIVE_ONLY", "") not in {"1", "true", "yes"}:
                states_to_try.append(ProfileState.nursery)
            dt = DeviceType(job.device_type) if job.device_type else None
            profile = None
            for st in states_to_try:
                for ctry, dvt in [
                    (job.country, dt),
                    (job.country, None),
                    (None, dt),
                    (None, None),
                ]:
                    profile = v.acquire(worker_id=self.id, state=st,
                                        country=ctry, device_type=dvt)
                    if profile:
                        break
                if profile:
                    break
            if not profile:
                log.info("no eligible profile for job=%s (states=%s country=%s "
                         "device=%s) — run Housekeep or Generate more profiles",
                         job.id, [s.value for s in states_to_try],
                         job.country, job.device_type)
                return False
            s.expunge(profile)
            pid = profile.id

        lease = None
        success = False
        session_row = None
        if self.router is not None:
            live_trace.set_step(
                self.id, session_id="",
                campaign_id=job.campaign_id,
                profile_label=profile.label,
                step="proxy_acquire",
                detail={"country": profile.geo_country,
                        "city": profile.geo_city})
            try:
                lease = self.router.acquire(
                    profile_id=str(pid),
                    country=profile.geo_country,
                    city=profile.geo_city,
                    expected_isp=profile.expected_isp,
                )
            except ProxyUnavailable as e:
                log.warning("proxy unavailable: %r", e)
                with db_session() as s:
                    ProfileVault(s).release(pid, success=False)
                await self._register_failure(job.campaign_id, camp,
                                             reason="proxy_unavailable")
                return False
        # Allocate the session id BEFORE logging so the "session[xxxxx]"
        # line in Logs matches the trace folder + DB row ids. Previously
        # this logged the profile id instead, so clicking a line in Logs
        # and searching Traces returned nothing.
        session_uuid = _uuid.uuid4()
        if lease is None:
            # Direct mode — no proxy lease, controller will launch with the
            # machine's own IP. The log makes this obvious every job so it
            # never goes unnoticed in production.
            log.info("DIRECT MODE: session[%s %s] using local WiFi IP",
                     str(session_uuid)[:8], job.campaign_id)

        plan = build_plan(camp, profile)
        trace = TraceRecorder(session_uuid, job.campaign_id, str(pid))
        from ghosttraffic.scheduler.live_trace import live_trace
        live_trace.set_step(self.id, session_id=session_uuid,
                            campaign_id=job.campaign_id,
                            profile_label=profile.label,
                            step="browser_launch")
        # v0.12.66 — lifecycle marker so Debug tab shows the timeline
        # that led to any error, not just the error itself.
        from ghosttraffic.obs.debug import activity as _act
        _act("session.start",
             session=str(session_uuid)[:8],
             worker=self.id,
             campaign=job.campaign_id,
             profile=profile.label,
             country=getattr(profile, "country", "?"),
             device=getattr(profile, "device", "?"),
             proxy_ip=(lease.verified_ip if lease else "direct"),
             proxy_country=(lease.verified_country if lease else "direct"))
        try:
            # v0.12.48: Hard session wall-clock timeout. Without this,
            # a stuck page.goto on a slow proxy could burn hours while
            # chef watches "running..." forever. Default 15 min covers
            # the slowest healthy session (deep_read persona ~10 min)
            # with headroom, kills the pathological case.
            # v0.12.150 — bumped 900→1500s. Chef's 3-hop + warmup +
            # target + multi-page averaged 460-830s on slow residential
            # proxies, with 15% hitting the 900s ceiling and dying
            # before target dwell completed. 1500s (25 min) absorbs
            # the slow proxies + leaves deep_read persona headroom.
            session_timeout_s = int(
                os.environ.get("GT_SESSION_TIMEOUT_S", "1500"))
            async with self.controller.session(profile, lease) as sess:
                actor = Actor(sess)
                runner = JourneyRunner(
                    campaign=camp, trace=trace,
                    worker_id=self.id,
                    session_id=session_uuid,
                    profile_label=profile.label,
                )
                try:
                    result = await asyncio.wait_for(
                        runner.run(actor, plan),
                        timeout=session_timeout_s,
                    )
                except asyncio.TimeoutError:
                    # v0.12.139 — session_uuid is a UUID object, not
                    # a string. UUIDs don't support slice notation.
                    # Chef's traceback: TypeError("'UUID' object is
                    # not subscriptable") at worker.py:328.
                    log.warning(
                        "session %s exceeded %ds timeout — killing",
                        str(session_uuid)[:8], session_timeout_s)
                    from ghosttraffic.journeys.types import JourneyResult
                    result = JourneyResult(
                        campaign_id=plan.campaign_id,
                        profile_id=plan.profile_id,
                        success=False, completed_steps=[],
                        error=f"session_timeout_{session_timeout_s}s",
                    )
                success = result.success
                # Track proxy bandwidth used this session so chef can
                # see monthly SmartProxy GB consumption. Estimate based
                # on page count × typical page weight (5 MB avg for a
                # modern blog with ads).
                try:
                    from ghosttraffic.metrics.proxy_usage import record_session
                    est_bytes = max(1, result.impressions) * 5 * 1024 * 1024
                    record_session(est_bytes)
                except Exception as e:
                    log.debug("proxy_usage record skipped: %r", e)

            with db_session() as s:
                # v0.12.129 — set ended_at now that the session is
                # finished; previously left NULL so Flow Check and any
                # future duration query saw bad data.
                _now = datetime.now(timezone.utc)
                session_row = ProfileSession(
                    id=session_uuid,
                    profile_id=pid,
                    campaign_id=job.campaign_id,
                    target_url=camp.target_url,
                    outcome="success" if result.success else "fail",
                    ended_at=_now,
                    impressions=result.impressions,
                    smartlink_clicks=result.smartlink_clicks,
                    dwell_seconds=result.dwell_seconds,
                    error_reason=result.error,
                    ip_used=lease.verified_ip if lease else None,
                    entry_method=(plan.steps[0].payload.get("method")
                                  if plan.steps else None),
                    keyword_used=(plan.steps[0].payload.get("keyword")
                                  if plan.steps else None),
                    trace_dir=str(trace.dir),
                    journey_steps=trace.steps,
                )
                s.add(session_row)
                # v0.12.92: if session detected a block page, mark the
                # proxy IP burned so we don't lease it out for 24h
                # (shared-pool contamination from other bots).
                if (result.error and
                    ("blocked" in result.error.lower() or
                     "challenge" in result.error.lower() or
                     "perimeterx" in result.error.lower() or
                     "datadome" in result.error.lower()) and
                    lease is not None and lease.verified_ip):
                    try:
                        from ghosttraffic.proxies.ip_burn import mark_burned
                        mark_burned(
                            lease.verified_ip,
                            reason=result.error[:200],
                            source=camp.target_url,
                        )
                    except Exception:
                        pass
                ProfileVault(s).release(
                    pid, success=result.success,
                    ip_used=lease.verified_ip if lease else None,
                    asn=lease.verified_asn if lease else None,
                    sticky_token=(lease.endpoint.sticky_token
                                  if lease and lease.endpoint else None),
                )
                prom.inc("gt_sessions_total",
                          {"outcome": "ok" if result.success else "fail"})
                # v0.12.89 — record CTR outcome so the governor can
                # throttle future click probabilities if the rolling
                # window exceeds configured cap (default 35%).
                try:
                    from ghosttraffic.behavior.ctr_governor import governor
                    governor().record(bool(result.smartlink_clicks))
                except Exception:
                    pass
                # v0.12.66 — lifecycle end marker. Pairs with session.start
                # above so Debug tab shows start→end for every run.
                _act("session.end",
                     session=str(session_uuid)[:8],
                     worker=self.id,
                     outcome="success" if result.success else "fail",
                     impressions=result.impressions,
                     smartlink_clicks=result.smartlink_clicks,
                     dwell_seconds=result.dwell_seconds,
                     error=(result.error or ""))

                # Update per-campaign counters and cooldown bookkeeping
                st = MetricsStore(s).get_state(job.campaign_id)
                _reset_counters_if_new_day(st)
                if result.success:
                    st.today_sessions += 1
                    st.consecutive_failures = 0
                else:
                    st.consecutive_failures += 1
                    if st.consecutive_failures >= camp.cooldown_fail_threshold:
                        st.cooldown_until = (
                            datetime.now(timezone.utc)
                            + timedelta(minutes=camp.cooldown_minutes)
                        )
                        st.consecutive_failures = 0
                        await alert_sink.emit(
                            "cooldown", job.campaign_id,
                            f"{camp.cooldown_fail_threshold} straight failures — "
                            f"cooldown {camp.cooldown_minutes}m",
                        )
        except Exception as e:
            log.exception("worker crash: %r", e)
            success = False
            # Record to debug feed so chef sees the full stack in the Debug
            # tab, not just a one-line crash message.
            try:
                from ghosttraffic.obs import debug as _dbg
                _dbg.record_exception(e, source="log", kind=type(e).__name__,
                                       detail={"worker_job": job.id,
                                               "profile_id": str(pid)})
            except Exception:
                pass
            try:
                with db_session() as s:
                    ProfileVault(s).release(pid, success=False)
            except Exception:
                pass
            await self._register_failure(job.campaign_id, camp,
                                         reason=f"crash:{e!r}")
        finally:
            try:
                trace.flush()
            except Exception:
                pass
            if lease:
                self.router.release(lease, success=success)
            # Clear live trace entry now that session is done so the
            # /sessions/live endpoint only shows ACTIVE work.
            try:
                from ghosttraffic.scheduler.live_trace import live_trace
                live_trace.clear(self.id)
            except Exception:
                pass
        return success

    async def _register_failure(self, campaign_id: str, camp: Campaign,
                                 *, reason: str) -> None:
        with db_session() as s:
            st = MetricsStore(s).get_state(campaign_id)
            _reset_counters_if_new_day(st)
            st.consecutive_failures += 1
            if st.consecutive_failures >= camp.cooldown_fail_threshold:
                st.cooldown_until = (
                    datetime.now(timezone.utc)
                    + timedelta(minutes=camp.cooldown_minutes)
                )
                st.consecutive_failures = 0
                await alert_sink.emit(
                    "cooldown", campaign_id,
                    f"{camp.cooldown_fail_threshold} straight failures "
                    f"({reason}) — cooldown {camp.cooldown_minutes}m",
                )
