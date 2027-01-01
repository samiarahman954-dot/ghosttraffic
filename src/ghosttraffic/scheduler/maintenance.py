"""Cron job targets.

These are the actual `async def` callables the CronRunner fires. Each
is small, logs its own start/end, catches its own errors so the runner's
catch is only a last resort."""
from __future__ import annotations

import logging

log = logging.getLogger(__name__)


async def job_housekeep() -> None:
    """Promote nursery → active (once profiles are >= 7 days old) and
    retire exhausted active profiles. v0.12.175 also retires any
    Safari/Firefox profiles left from pre-v171 — Sentinel still
    caught them at 2027-01-01 12:02 + 12:04 because old profiles
    in the DB were still being picked up."""
    try:
        from ghosttraffic.db.session import db_session
        from ghosttraffic.profiles.vault import ProfileVault
        from ghosttraffic.db.models import (
            Profile, BrowserFamily, ProfileState,
        )
        with db_session() as s:
            v = ProfileVault(s)
            promoted = v.promote_graduates()
            retired = v.retire_exhausted()
            # v0.12.175 — one-shot sweep: retire any non-Chromium
            # profile left from a pre-v171 install. These trigger
            # "Browser engine does not match the claimed browser or
            # version +50" on Sentinel. Chromium families stay:
            # chrome, chrome_android, samsung, edge.
            non_chromium = (BrowserFamily.safari,
                            BrowserFamily.safari_ios,
                            BrowserFamily.firefox)
            q = s.query(Profile).filter(
                Profile.browser_family.in_(non_chromium),
                Profile.state != ProfileState.retired,
            )
            retired_webkit = 0
            for p in q.all():
                p.state = ProfileState.retired
                retired_webkit += 1
            s.commit()
        log.info(
            "cron.housekeep: promoted=%d retired=%d retired_webkit=%d",
            promoted, retired, retired_webkit,
        )
    except Exception as e:
        log.exception("cron.housekeep failed: %r", e)


async def job_guard_sweep() -> None:
    """Pull latest Adsterra metrics and update per-campaign throttle /
    pause state. No-op if no API key configured."""
    try:
        import os
        if not os.environ.get("ADSTERRA_API_KEY"):
            log.debug("cron.guard_sweep: ADSTERRA_API_KEY unset, skipping")
            return
        # The guard's real API is a class with sweep(session, campaign_ids).
        # Pass every known campaign so the sweep covers the whole set.
        from ghosttraffic.metrics.guard import MetricsGuard
        from ghosttraffic.campaigns.store import CampaignStore
        from ghosttraffic.db.session import db_session
        cids = [c.id for c in CampaignStore().list()]
        if not cids:
            log.debug("cron.guard_sweep: no campaigns registered")
            return
        with db_session() as session:
            results = await MetricsGuard().sweep(session, cids)
        log.info("cron.guard_sweep: evaluated %d campaigns",
                 len(results))
        # v0.12.47: real-time IVT alert when any campaign crosses the
        # 5% threshold — chef hears from us BEFORE Adsterra's warning.
        try:
            await _ivt_threshold_alert(results)
        except Exception as e:
            log.warning("ivt alert dispatch failed: %r", e)
        # v0.12.90: feed authoritative Adsterra CTR into the governor
        # so it suppresses based on what Adsterra actually sees, not
        # just internal rolling. Volume-weighted across all placements.
        try:
            from ghosttraffic.metrics.adsterra import AdsterraClient
            from ghosttraffic.behavior.ctr_governor import governor
            snaps = AdsterraClient().today_snapshots()
            total_imps = sum(int(getattr(s, "impressions", 0) or 0) for s in snaps)
            total_clicks = sum(int(getattr(s, "clicks", 0) or 0) for s in snaps)
            if total_imps > 0:
                adsterra_ctr = total_clicks / total_imps
                governor().push_adsterra(adsterra_ctr)
                log.info("ctr_governor: adsterra CTR %.3f (clicks=%d/imps=%d)",
                         adsterra_ctr, total_clicks, total_imps)
        except Exception as e:
            log.debug("ctr_governor adsterra feed failed: %r", e)
    except Exception as e:
        log.exception("cron.guard_sweep failed: %r", e)


async def _ivt_threshold_alert(results) -> None:
    """Scan the metrics guard's per-campaign results for any whose
    IVT percentage crosses chef's warning/critical threshold.

    We only alert on THRESHOLD CROSSING (not every sweep) by caching
    the last fired bucket per campaign in process memory. First warning
    at 3%, escalation at 5%, critical at 8%."""
    import os
    try:
        warn_pct = float(os.environ.get("GT_IVT_WARN_PCT", "3"))
        crit_pct = float(os.environ.get("GT_IVT_CRIT_PCT", "5"))
        kill_pct = float(os.environ.get("GT_IVT_KILL_PCT", "8"))
    except ValueError:
        warn_pct, crit_pct, kill_pct = 3.0, 5.0, 8.0

    for r in results:
        # MetricsGuard result shape: has campaign_id + ivt_rate (0-1) or
        # ivt_pct (0-100). Handle both to be safe across versions.
        cid = getattr(r, "campaign_id", None) or (
            r.get("campaign_id") if isinstance(r, dict) else None)
        ivt = (getattr(r, "ivt_pct", None) or
               (r.get("ivt_pct") if isinstance(r, dict) else None))
        if ivt is None:
            rate = (getattr(r, "ivt_rate", None) or
                    (r.get("ivt_rate") if isinstance(r, dict) else None))
            if rate is not None:
                ivt = rate * 100
        if ivt is None or cid is None:
            continue
        bucket = None
        if ivt >= kill_pct:
            bucket = "CRITICAL"
        elif ivt >= crit_pct:
            bucket = "WARN"
        elif ivt >= warn_pct:
            bucket = "NOTICE"
        if not bucket:
            continue
        last = _last_ivt_bucket.get(cid)
        if last == bucket:
            continue  # already fired this bucket
        _last_ivt_bucket[cid] = bucket
        msg = (f"IVT {bucket} for campaign {cid}: {ivt:.1f}% "
               f"(thresholds: notice={warn_pct}%, "
               f"warn={crit_pct}%, critical={kill_pct}%)")
        try:
            from ghosttraffic.obs.alerts import alert_sink
            await alert_sink.emit("ivt_threshold", "ghosttraffic", msg)
        except Exception as e:
            log.warning("ivt alert emit failed: %r", e)


# Per-process memory of last IVT bucket fired per campaign.
# Reset when the module is reloaded (process restart).
_last_ivt_bucket: dict[str, str] = {}


async def job_db_backup() -> None:
    """Copy the SQLite DB to a timestamped file under GT_HOME/backups/
    and prune older copies beyond retention. No-op on non-sqlite."""
    try:
        from ghosttraffic.db.backup import make_backup
        p = make_backup()
        if p:
            log.info("cron.db_backup: wrote %s", p.name)
    except Exception as e:
        log.exception("cron.db_backup failed: %r", e)


async def job_age_nursery() -> None:
    """Walk every nursery profile older than 24h and seed a synthetic
    browsing history so when they graduate to active, their first session
    cookies/localStorage look lived-in rather than fresh-boot."""
    try:
        from ghosttraffic.db.session import db_session
        from ghosttraffic.db.models import Profile
        from ghosttraffic.profiles.aging import seed_if_needed
        seeded = 0
        with db_session() as s:
            # Hasattr check keeps this safe on older schemas where
            # `seed_history` column may not yet exist.
            if not hasattr(Profile, "seed_history"):
                log.debug("cron.age_nursery: seed_history column not in "
                          "schema; skipping (older DB)")
                return
            for p in s.query(Profile).filter(
                    Profile.state == "nursery").limit(500):
                if seed_if_needed(p):
                    seeded += 1
            s.commit()
        log.info("cron.age_nursery: seeded %d profiles", seeded)
    except Exception as e:
        log.exception("cron.age_nursery failed: %r", e)


async def job_profile_restock() -> None:
    """Keep the active+nursery pool at GT_PROFILE_POOL_TARGET by
    generating new profiles when retirement shrinks the pool. Opt-out
    with GT_PROFILE_AUTO_RESTOCK=0 for anyone who prefers manual
    control. Runs every 6h by default."""
    import os
    if os.environ.get("GT_PROFILE_AUTO_RESTOCK", "1") not in {"1", "true",
                                                                "yes"}:
        log.debug("cron.restock: disabled by env, skipping")
        return

    try:
        target = int(os.environ.get("GT_PROFILE_POOL_TARGET", "1000"))
    except ValueError:
        target = 1000
    if target <= 0:
        return

    # Cap how many we create per run so one restock call never blocks
    # the loop for minutes on a very depleted pool.
    try:
        batch_cap = int(os.environ.get("GT_PROFILE_RESTOCK_BATCH", "200"))
    except ValueError:
        batch_cap = 200
    batch_cap = max(1, min(batch_cap, 1000))

    try:
        from ghosttraffic.db.session import db_session
        from ghosttraffic.db.models import Profile
        from ghosttraffic.profiles.generator import ProfileGenerator
        from ghosttraffic.profiles.vault import ProfileVault
        with db_session() as s:
            live = s.query(Profile).filter(
                Profile.state.in_(["active", "nursery"])).count()
            deficit = target - live
            if deficit <= 0:
                log.debug("cron.restock: pool at %d (target %d), nothing "
                          "to do", live, target)
                return
            to_make = min(deficit, batch_cap)
            gen = ProfileGenerator()
            blueprints = gen.generate_many(to_make)
            created_ids = ProfileVault(s).bulk_create(blueprints)
            s.commit()
            made = len(created_ids)
        log.info("cron.restock: pool=%d/%d deficit=%d, created=%d",
                 live, target, deficit, made)
    except Exception as e:
        log.exception("cron.restock failed: %r", e)


async def job_weekly_report() -> None:
    """Build a weekly summary (sessions, impressions, revenue, errors)
    and send it through any configured alert sink (Telegram/Slack/webhook).
    Silent no-op if no sink is configured."""
    import os
    try:
        from ghosttraffic.db.session import db_session
        from ghosttraffic.db.models import ProfileSession
        from datetime import datetime, timedelta, timezone
        # v0.12.106: ProfileSession.started_at uses DateTime(timezone=True)
        # so the cutoff MUST also be tz-aware — naive utcnow() raises
        # TypeError("can't compare offset-naive and offset-aware datetimes")
        cutoff = datetime.now(timezone.utc) - timedelta(days=7)
        with db_session() as s:
            # Column is `started_at` (session start time), not `created_at`.
            rows = s.query(ProfileSession).filter(
                ProfileSession.started_at >= cutoff).all()
            sessions = len(rows)
            ok = sum(1 for r in rows if r.outcome == "success")
            fail = sessions - ok
            impr = sum(getattr(r, "impressions", 0) or 0 for r in rows)
            clicks = sum(getattr(r, "smartlink_clicks", 0) or 0 for r in rows)
        text = (
            f"GhostTraffic weekly report\n"
            f"  Sessions: {sessions}  (ok: {ok}  fail: {fail})\n"
            f"  Impressions: {impr}\n"
            f"  Smartlink clicks: {clicks}\n"
            f"  Success rate: {(ok/sessions*100):.1f}%"
            if sessions else "No sessions recorded in the last 7 days."
        )
        # Reuse the alerts module's sink router — falls back to log if no
        # sink is configured, which is harmless.
        try:
            from ghosttraffic.obs.alerts import alert_sink
            await alert_sink.emit("weekly_report", "ghosttraffic",
                                   text, force=True)
        except Exception as e:
            log.info("weekly report (sink error, logging only): %s\n%s",
                     e, text)
    except Exception as e:
        log.exception("cron.weekly_report failed: %r", e)


async def job_db_vacuum() -> None:
    """Weekly VACUUM on the SQLite DB. Reclaims pages left behind by
    row deletes and updates so the .db file doesn't grow unbounded
    over months of traffic. No-op on non-sqlite URLs."""
    try:
        from ghosttraffic.config import settings
        if not settings.database_url.startswith("sqlite"):
            return
        from ghosttraffic.db.session import get_engine
        import sqlalchemy as _sa
        engine = get_engine()
        # VACUUM cannot run inside a transaction and cannot run with
        # other writers active. We take a dedicated connection with
        # AUTOCOMMIT isolation and rely on busy_timeout (5s PRAGMA)
        # to resolve any transient lock.
        with engine.connect().execution_options(
            isolation_level="AUTOCOMMIT"
        ) as conn:
            before = conn.exec_driver_sql(
                "PRAGMA page_count").fetchone()[0]
            page_size = conn.exec_driver_sql(
                "PRAGMA page_size").fetchone()[0]
            size_before = before * page_size
            conn.exec_driver_sql("VACUUM")
            after = conn.exec_driver_sql(
                "PRAGMA page_count").fetchone()[0]
            size_after = after * page_size
            saved = max(0, size_before - size_after)
            log.info("cron.db_vacuum: reclaimed %d bytes "
                     "(%d → %d pages)", saved, before, after)
    except Exception as e:
        log.exception("cron.db_vacuum failed: %r", e)


async def job_leak_guard() -> None:
    """Daily full leak-guard scan. Runs every 24h. Logs verdict and
    fires alert if any check failed.

    Chef sees scheduled scan results in Debug tab. Anything FAILED
    also surfaces to the alert queue so chef knows immediately."""
    try:
        from ghosttraffic.audit.full_scan import run_full_scan
        from ghosttraffic.obs.alerts import alert_sink
        report = await run_full_scan()
        v = report.get("verdict", "unknown")
        passed = report.get("passed", 0)
        failed = report.get("failed", 0)
        warned = report.get("warned", 0)
        log.info("cron.leak_guard: verdict=%s passed=%d warn=%d fail=%d",
                 v, passed, warned, failed)
        if failed > 0:
            fails = [c for c in report.get("checks", [])
                     if c.get("status") == "fail"]
            fail_names = ", ".join(c.get("name", "?") for c in fails)
            try:
                await alert_sink.emit(
                    "leak_guard",
                    "ghosttraffic",
                    f"Leak Guard scan FAILED — checks: {fail_names}. "
                    f"Open Flow tab and run Full Leak Guard for detail.",
                )
            except Exception as ae:
                log.warning("alert dispatch failed: %r", ae)
    except Exception as e:
        log.exception("cron.leak_guard failed: %r", e)


async def job_prune_traces() -> None:
    """Delete trace folders older than GT_TRACE_RETENTION_DAYS (default 7).
    At 1000 sessions/day each trace is ~500KB-2MB (step log + screenshots);
    1 week of history = ~5-14GB. Default retention keeps a week; chef can
    tune via env.

    Also respects a soft cap: if traces dir exceeds GT_TRACE_MAX_MB
    (default 2000MB = 2GB), delete the oldest trace folders until under
    cap even if they're inside the retention window."""
    try:
        import os
        import shutil
        import time
        from pathlib import Path
        from ghosttraffic.obs.traces import trace_root
        root = trace_root()
        if not root.exists():
            return
        retention_days = int(os.environ.get("GT_TRACE_RETENTION_DAYS", "7"))
        max_mb = int(os.environ.get("GT_TRACE_MAX_MB", "2000"))
        cutoff = time.time() - retention_days * 86400
        folders = []
        total_bytes = 0
        for p in root.iterdir():
            if not p.is_dir():
                continue
            try:
                stat = p.stat()
            except OSError:
                continue
            size = 0
            for f in p.rglob("*"):
                try:
                    if f.is_file():
                        size += f.stat().st_size
                except OSError:
                    pass
            folders.append((p, stat.st_mtime, size))
            total_bytes += size
        age_pruned = 0
        for p, mtime, size in folders:
            if mtime < cutoff:
                try:
                    shutil.rmtree(p)
                    age_pruned += 1
                    total_bytes -= size
                except OSError as e:
                    log.warning("trace prune %s: %r", p.name, e)
        # Size cap: if still over, oldest first
        max_bytes = max_mb * 1024 * 1024
        size_pruned = 0
        remaining = [(p, m, s) for p, m, s in folders
                     if p.exists() and m >= cutoff]
        remaining.sort(key=lambda t: t[1])
        for p, mtime, size in remaining:
            if total_bytes <= max_bytes:
                break
            try:
                shutil.rmtree(p)
                size_pruned += 1
                total_bytes -= size
            except OSError:
                pass
        log.info("cron.prune_traces: age=%d size=%d remaining=%.1fMB",
                 age_pruned, size_pruned, total_bytes / 1024 / 1024)
    except Exception as e:
        log.exception("cron.prune_traces failed: %r", e)


async def job_session_archive() -> None:
    """Delete profile_sessions rows older than
    GT_SESSION_RETENTION_DAYS (default 30). At 50k sessions/month the
    table would reach millions of rows and slow every query.

    Archived data still lives in weekly_report summaries and the
    ad_impressions table; chef's dashboards use aggregates, not raw
    session rows past 30 days."""
    try:
        import os
        import datetime as dt
        from sqlalchemy import delete
        from ghosttraffic.db.session import db_session
        from ghosttraffic.db.models import ProfileSession
        retention_days = int(os.environ.get("GT_SESSION_RETENTION_DAYS", "30"))
        cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(
            days=retention_days)
        batch_size = int(os.environ.get("GT_SESSION_ARCHIVE_BATCH", "500"))
        total_deleted = 0
        with db_session() as s:
            # v0.12.85: simpler + portable — fetch a batch of ids, then
            # DELETE WHERE id IN (list). Avoids SQLAlchemy 2.x's strict
            # rejection of nested-subquery DELETE constructs. Works on
            # SQLite and Postgres identically.
            while True:
                rows = (
                    s.query(ProfileSession.id)
                     .filter(ProfileSession.started_at < cutoff)
                     .limit(batch_size)
                     .all()
                )
                if not rows:
                    break
                ids = [r[0] for r in rows]
                s.execute(delete(ProfileSession).where(
                    ProfileSession.id.in_(ids)))
                s.commit()
                batch = len(ids)
                total_deleted += batch
                if batch < batch_size:
                    break
        log.info("cron.session_archive: pruned %d rows older than %dd",
                 total_deleted, retention_days)
    except Exception as e:
        log.exception("cron.session_archive failed: %r", e)


async def job_scrub_blocked_sites() -> None:
    """One-time migration: strip blocked hosts from existing profiles'
    preferred_sites JSON. Runs daily for safety; idempotent — no-op
    once all profiles are clean."""
    try:
        from ghosttraffic.journeys.warmup import BLOCKED_HOSTS
        from ghosttraffic.db.session import db_session
        from ghosttraffic.db.models import Profile

        def _host(u: str) -> str:
            u = u.strip().lower()
            if u.startswith("http"):
                try:
                    from urllib.parse import urlparse
                    return urlparse(u).netloc
                except Exception:
                    return u
            return u

        blocked_lower = {h.lower() for h in BLOCKED_HOSTS}
        cleaned = 0
        with db_session() as s:
            profs = s.query(Profile).all()
            for p in profs:
                sites = list(p.preferred_sites or [])
                keep = [u for u in sites if _host(u) not in blocked_lower]
                if len(keep) != len(sites):
                    p.preferred_sites = keep
                    cleaned += 1
            if cleaned:
                s.commit()
        if cleaned:
            log.info("cron.scrub_blocked_sites: cleaned %d profiles", cleaned)
    except Exception as e:
        log.exception("cron.scrub_blocked_sites failed: %r", e)
