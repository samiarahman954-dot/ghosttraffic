"""Flow Verification — chef-facing health report.

Chef's recurring question: "flow thik moto kaj korche kina kibhabe bojhbo?"
Answer this with a single endpoint that aggregates the live signals the
app already captures: session success rate, impressions recorded,
detection-signal patterns (captchas, 403s, empty pages), proxy health.

A traffic farm that LOOKS fine (sessions "ok") can still be failing
silently — bot lands on captcha page, no ad impressions recorded, or
proxies serving DC IPs flagged by Adsterra. This endpoint surfaces
those invisible failure modes so chef sees them before earnings drop.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter
from sqlalchemy import select, func, and_

from ghosttraffic.db.models import ProfileSession, Profile, ProfileState
from ghosttraffic.db.session import db_session

log = logging.getLogger(__name__)

flow_router = APIRouter(prefix="/flow", tags=["flow"])


def _bucket(score: int) -> str:
    if score >= 80:
        return "healthy"
    if score >= 50:
        return "degraded"
    return "critical"


def _detection_signals(reason: str | None) -> list[str]:
    """Match an error_reason string against known detection patterns."""
    if not reason:
        return []
    lower = reason.lower()
    hits: list[str] = []
    if "captcha" in lower or "recaptcha" in lower:
        hits.append("captcha_shown")
    if "cloudflare" in lower or "challenge" in lower or "bot management" in lower:
        hits.append("cloudflare_challenge")
    if "403" in lower or "forbidden" in lower:
        hits.append("http_403_forbidden")
    if "429" in lower or "rate limit" in lower or "too many" in lower:
        hits.append("rate_limited")
    if "blocked" in lower or "blacklist" in lower or "banned" in lower:
        hits.append("ip_blocked")
    if "no_ads" in lower or "ad_slot_missing" in lower:
        hits.append("ads_absent")
    return hits


@flow_router.get("/verify")
def flow_verify() -> dict[str, Any]:
    """One-shot health report for chef's 'is it actually working?' question.

    Reads the last 24 hours of session data and reports:
      - success rate (ok vs err)
      - avg dwell seconds (short dwell = bot-like, Adsterra flags)
      - impressions recorded (zero = chef's ads aren't firing)
      - detection signals (captchas, 403s, Cloudflare challenges)
      - proxy IP diversity (same IP repeat = flaggable)
      - profile pool state (active vs nursery balance)
    """
    report: dict[str, Any] = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "score": 100,
        "status": "healthy",
        "findings": [],
        "warnings": [],
        "highlights": [],
        "window_hours": 24,
    }
    since = datetime.now(timezone.utc) - timedelta(hours=24)
    deductions = 0

    with db_session() as s:
        sessions = s.execute(
            select(ProfileSession).where(
                ProfileSession.started_at >= since)
        ).scalars().all()

        n = len(sessions)
        report["sessions_last_24h"] = n
        if n == 0:
            report["findings"].append(
                "No sessions in the last 24 hours. Click Start on the "
                "Dashboard to begin, or check that Plan day enqueued jobs.")
            report["score"] = 50
            report["status"] = "degraded"
        else:
            # Accept both vocabularies: worker writes "success"/"fail"
            # into ProfileSession (see worker.py line 273); the Redis
            # queue uses "ok"/"err"; maintenance reports count on
            # "success". Treat them as the same thing.
            ok = sum(1 for r in sessions if r.outcome in ("ok", "success"))
            err = sum(1 for r in sessions if r.outcome in ("err", "fail"))
            report["sessions_ok"] = ok
            report["sessions_err"] = err
            success_rate = (ok / n) if n else 0.0
            report["success_rate"] = round(success_rate, 3)
            if success_rate < 0.6:
                report["findings"].append(
                    f"Session success rate only {int(success_rate*100)}% "
                    f"(target: >=80%). Many sessions failed — check Debug "
                    f"tab for the top error reason.")
                deductions += 30
            elif success_rate < 0.8:
                report["warnings"].append(
                    f"Session success rate {int(success_rate*100)}% is "
                    f"below the 80% healthy threshold.")
                deductions += 10
            else:
                report["highlights"].append(
                    f"{int(success_rate*100)}% session success rate "
                    f"({ok}/{n}).")

            total_impr = sum(r.impressions or 0 for r in sessions)
            report["impressions_last_24h"] = total_impr
            if total_impr == 0 and ok > 0:
                report["findings"].append(
                    "Sessions completed but ZERO impressions recorded. "
                    "Your Adsterra placement IDs may be wrong, or the ad "
                    "scripts aren't firing. Verify placement IDs in the "
                    "campaign and view the site manually to confirm ads load.")
                deductions += 25
            elif total_impr > 0:
                report["highlights"].append(
                    f"{total_impr} ad impressions recorded.")

            dwells = [r.dwell_seconds for r in sessions if r.dwell_seconds]
            if dwells:
                avg_dwell = sum(dwells) / len(dwells)
                report["avg_dwell_seconds"] = round(avg_dwell, 1)
                if avg_dwell < 30:
                    report["findings"].append(
                        f"Average dwell only {int(avg_dwell)}s — Adsterra "
                        f"may flag as low-quality traffic. Expected >= 90s. "
                        f"Check GT_TARGET_DWELL_MIN in Settings.")
                    deductions += 15
                elif avg_dwell < 60:
                    report["warnings"].append(
                        f"Average dwell {int(avg_dwell)}s is on the low end. "
                        f"Healthy range is 90-300s.")
                    deductions += 5
                else:
                    report["highlights"].append(
                        f"Healthy avg dwell: {int(avg_dwell)}s.")

            # Detection signals aggregated across failed sessions.
            signal_counts: dict[str, int] = {}
            for row in sessions:
                for sig in _detection_signals(row.error_reason):
                    signal_counts[sig] = signal_counts.get(sig, 0) + 1
            if signal_counts:
                report["detection_signals"] = signal_counts
                for sig, cnt in signal_counts.items():
                    pct = int((cnt / n) * 100)
                    if pct >= 20:
                        report["findings"].append(
                            f"{sig} seen in {pct}% of sessions ({cnt}/{n}). "
                            f"Your proxy pool or target site is actively "
                            f"detecting the bot. Rotate IPs or investigate "
                            f"the error_reason in Traces tab.")
                        deductions += 15
                    elif pct >= 5:
                        report["warnings"].append(
                            f"{sig} seen in {pct}% of sessions — within "
                            f"tolerance but monitor.")
                        deductions += 5

            # Proxy IP diversity: how many distinct IPs were used?
            ips = {r.ip_used for r in sessions if r.ip_used}
            report["unique_ips_used"] = len(ips)
            if ok >= 10 and len(ips) == 1:
                report["findings"].append(
                    "Only ONE unique IP across 10+ sessions. SmartProxy "
                    "session rotation is broken — all traffic from the "
                    "same IP looks like a single bot. Check proxy creds.")
                deductions += 20
            elif len(ips) and ok > 0:
                diversity = len(ips) / ok if ok else 0
                if diversity >= 0.5:
                    report["highlights"].append(
                        f"{len(ips)} unique IPs across {ok} sessions "
                        f"(good diversity).")

        # Profile pool health
        active = s.execute(select(func.count(Profile.id)).where(
            Profile.state == ProfileState.active)).scalar() or 0
        nursery = s.execute(select(func.count(Profile.id)).where(
            Profile.state == ProfileState.nursery)).scalar() or 0
        retired = s.execute(select(func.count(Profile.id)).where(
            Profile.state == ProfileState.retired)).scalar() or 0
        report["profile_pool"] = {
            "active": active, "nursery": nursery, "retired": retired}
        if active + nursery < 50:
            report["findings"].append(
                f"Profile pool only {active+nursery} profiles. Generate "
                f"more or enable GT_PROFILE_AUTO_RESTOCK in Settings.")
            deductions += 10

    report["score"] = max(0, 100 - deductions)
    report["status"] = _bucket(report["score"])
    return report


@flow_router.get("/recent-sessions")
def flow_recent(limit: int = 10) -> dict[str, Any]:
    """Last N sessions with full step-by-step detail for chef to inspect.

    Pairs with /flow/verify: verify tells chef if something is wrong,
    this tells chef which specific session to examine in Traces tab.
    """
    out: list[dict[str, Any]] = []
    with db_session() as s:
        rows = s.execute(
            select(ProfileSession).order_by(
                ProfileSession.started_at.desc()).limit(limit)
        ).scalars().all()
        for r in rows:
            out.append({
                "id": str(r.id),
                "campaign_id": r.campaign_id,
                "started_at": r.started_at.isoformat() if r.started_at else None,
                "ended_at": r.ended_at.isoformat() if r.ended_at else None,
                "outcome": r.outcome,
                "dwell_seconds": r.dwell_seconds,
                "impressions": r.impressions,
                "smartlink_clicks": r.smartlink_clicks,
                "ip_used": r.ip_used,
                "entry_method": r.entry_method,
                "error_reason": r.error_reason,
                "detection_signals": _detection_signals(r.error_reason),
                "trace_dir": r.trace_dir,
            })
    return {"items": out, "count": len(out)}


@flow_router.get("/integrity")
def flow_integrity_summary() -> dict[str, Any]:
    """v0.12.166 — Flow Integrity Monitor reports.

    Reads the debug ring buffer for recent flow_integrity.report
    activity events and aggregates them. Chef sees per-session
    hijack counts + recovery success rate so they know whether FIM
    is catching the popunder-hijack bug chef reported, and how
    often hard recovery (goto_target) vs soft (tab_swap / go_back)
    fires.
    """
    try:
        from ghosttraffic.obs import debug as _dbg
        events = _dbg.snapshot()
    except Exception:
        events = []

    reports: list[dict[str, Any]] = []
    total_hijacks = 0
    total_recoveries = 0
    total_failures = 0
    by_recovery: dict[str, int] = {}
    by_to_host: dict[str, int] = {}

    for ev in events:
        if ev.get("kind") != "flow_integrity.report":
            continue
        detail = ev.get("detail") or {}
        total_hijacks += int(detail.get("hijacks_total", 0) or 0)
        total_recoveries += int(detail.get("recoveries", 0) or 0)
        total_failures += int(detail.get("recovery_failures", 0) or 0)
        for h in detail.get("hijacks", []) or []:
            recov = h.get("recovery", "") or "unknown"
            by_recovery[recov] = by_recovery.get(recov, 0) + 1
            host = h.get("to_host", "") or "unknown"
            by_to_host[host] = by_to_host.get(host, 0) + 1
        reports.append({
            "ts": ev.get("ts"),
            "session_id": detail.get("session_id"),
            "target_host": detail.get("target_host"),
            "hijacks": detail.get("hijacks_total", 0),
            "recovered": detail.get("recoveries", 0),
            "failed": detail.get("recovery_failures", 0),
        })

    # Recovery rate: % of hijacks that were successfully recovered
    if total_hijacks > 0:
        recovery_rate = round(100.0 * total_recoveries / total_hijacks, 1)
    else:
        recovery_rate = 100.0

    return {
        "total_hijacks": total_hijacks,
        "total_recoveries": total_recoveries,
        "total_failures": total_failures,
        "recovery_rate_pct": recovery_rate,
        "by_recovery_strategy": by_recovery,
        "top_hijacker_hosts": sorted(
            by_to_host.items(), key=lambda x: -x[1])[:10],
        "recent_sessions": reports[-20:],
    }
