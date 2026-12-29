from __future__ import annotations

import datetime as dt
import logging
import random
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ghosttraffic.campaigns.schema import Campaign
from ghosttraffic.scheduler.curve import hourly_weights_utc, jitter_within_hour
from ghosttraffic.scheduler.queue import JobQueue, new_job

log = logging.getLogger(__name__)

GEO_TZ = {
    "US": "America/New_York",
    "GB": "Europe/London",
    "CA": "America/Toronto",
    "AU": "Australia/Sydney",
    "DE": "Europe/Berlin",
    # v0.12.131 — added tier-1 EU/APAC countries chef uses
    "CH": "Europe/Zurich",
    "FI": "Europe/Helsinki",
    "BG": "Europe/Sofia",
    "DJ": "Africa/Djibouti",
    "FR": "Europe/Paris",
    "IT": "Europe/Rome",
    "NL": "Europe/Amsterdam",
    "SE": "Europe/Stockholm",
    "NO": "Europe/Oslo",
    "ES": "Europe/Madrid",
    "JP": "Asia/Tokyo",
    "SG": "Asia/Singapore",
    "NZ": "Pacific/Auckland",
}


def _resolve_offset_hours(tz_name: str, date: dt.date) -> int:
    """Resolve the UTC offset for tz_name at noon on date. Falls back to 0
    when tzdata isn't shipped (e.g. a frozen Windows build without the
    `tzdata` package). Logged once per missing zone so chef can see why
    planning didn't geo-jitter."""
    try:
        tz = ZoneInfo(tz_name)
        return int(tz.utcoffset(
            dt.datetime.combine(date, dt.time(12))
        ).total_seconds() // 3600)
    except ZoneInfoNotFoundError:
        log.warning("timezone %s unavailable (no tzdata); falling back to UTC",
                    tz_name)
        return 0
    except Exception as e:  # pragma: no cover
        log.warning("timezone %s resolution failed: %s", tz_name, e)
        return 0


def plan_day(campaign: Campaign, *, target_sessions: int,
              date: dt.date | None = None,
              rng: random.Random | None = None) -> list[dict]:
    if target_sessions <= 0:
        return []
    # v0.12.83 Scale Fortress — hard cap per campaign per day.
    # Prevents chef from accidentally queuing 50k and OOMing the
    # planner. At 2000/campaign/day, 1 machine can keep up.
    import os
    hard_cap = int(os.environ.get("GT_DAILY_HARD_CAP", "2000"))
    if target_sessions > hard_cap:
        log.warning(
            "plan_day: target_sessions=%d exceeds hard cap=%d — clamping. "
            "Set GT_DAILY_HARD_CAP env to raise, or use multiple machines.",
            target_sessions, hard_cap)
        target_sessions = hard_cap
    rng = rng or random.Random()
    date = date or dt.date.today()

    geos = list(campaign.geo_allowlist) if campaign.geo_allowlist else ["US"]
    devices = list(campaign.device_allowlist) if campaign.device_allowlist \
              else ["mobile", "desktop"]

    # v0.12.89 — weighted country distribution instead of flat split.
    # v0.12.137 — chef's CSV (Dec 28) showed only US/GB/CA/AU traffic
    # out of 9 allowed countries; smaller countries (CH/FI/BG/DJ/DE)
    # never fired because flat weights gave them equal priority to
    # Tier-1 but SmartProxy pool for those is thin → canary fails →
    # fallback → Tier-1 again. Fix: ship DEFAULT weights that lean
    # Tier-1 but allocate meaningful share to each minor country, so
    # the provider actually tries them. These override the flat split.
    #
    # GT_COUNTRY_WEIGHTS env overrides this table if set.
    _TIER1_DEFAULTS: dict[str, float] = {
        "US": 25, "GB": 12, "CA": 10, "AU": 8, "DE": 8,
        "FR": 5, "IT": 4, "ES": 4, "CH": 4, "NL": 3,
        "SE": 3, "NO": 3, "FI": 3, "BG": 2, "DJ": 1,
        "JP": 3, "SG": 2, "NZ": 2, "IE": 3, "BE": 2,
        "AT": 2, "PT": 2, "DK": 2, "PL": 2, "CZ": 2,
        "GR": 1, "RO": 1, "HU": 1, "SK": 1, "SI": 1,
    }
    import os as _os
    weight_env = _os.environ.get("GT_COUNTRY_WEIGHTS", "").strip()
    weights: dict[str, float] = {}
    if weight_env:
        for pair in weight_env.split(","):
            if ":" in pair:
                cc, w = pair.split(":", 1)
                try:
                    weights[cc.strip().upper()] = float(w.strip())
                except ValueError:
                    pass
    # When env is unset, seed weights from the defaults table for every
    # allowlisted country (unknown countries get weight 1 — long-tail).
    if not weights:
        weights = {g: _TIER1_DEFAULTS.get(g, 1.0) for g in geos}
    # Only use weights if ALL geo-allowlist countries have a weight,
    # else fall back to flat (avoid silent drops)
    if weights and all(g in weights for g in geos):
        total_w = sum(weights[g] for g in geos)
        per_geo = {g: int(round(target_sessions * weights[g] / total_w))
                   for g in geos}
        # Adjust for rounding drift
        actual = sum(per_geo.values())
        delta = target_sessions - actual
        if delta != 0:
            # Give/take from the highest-weight country
            heaviest = max(geos, key=lambda g: weights[g])
            per_geo[heaviest] = max(0, per_geo[heaviest] + delta)
    else:
        per_geo = {g: target_sessions // len(geos) for g in geos}
        rem = target_sessions - sum(per_geo.values())
        for g in geos[:rem]:
            per_geo[g] += 1

    jobs: list[dict] = []
    for geo, n in per_geo.items():
        if n <= 0:
            continue
        offset_hours = _resolve_offset_hours(GEO_TZ.get(geo, "UTC"), date)
        # v0.12.58 — weekday vs weekend shape so the daily plan varies
        # per day of the week, breaking any fixed-shape signature a
        # detector might learn.
        from ghosttraffic.scheduler.curve import shape_for_date
        hourly = hourly_weights_utc(n, offset_hours,
                                      shape=shape_for_date(date))
        for utc_hour, count in hourly.items():
            if count <= 0:
                continue
            minutes = jitter_within_hour(count, utc_hour, rng)
            for m in minutes:
                due = dt.datetime.combine(date, dt.time(utc_hour, m),
                                           tzinfo=dt.timezone.utc)
                device = "mobile" if rng.random() < 0.80 else "desktop"
                if device not in devices:
                    device = devices[0]
                jobs.append({"country": geo, "device_type": device,
                             "due_epoch": due.timestamp()})
    return jobs


def commit_plan(campaign: Campaign, *, target_sessions: int,
                 date: dt.date | None = None,
                 queue: JobQueue | None = None,
                 rng: random.Random | None = None) -> int:
    import time as _time

    q = queue or JobQueue()
    rng = rng or random.Random()
    rows = plan_day(campaign, target_sessions=target_sessions,
                     date=date, rng=rng)
    if not rows:
        return 0

    # v0.12.142 — "schedule from now" window. Chef's complaint:
    # Start click at 9 AM BD → all sessions fire back-to-back no wait.
    # Two historical bugs caused this:
    #   1) Small runs (≤20) were COLLAPSED to a 90-second burst so
    #      chef could "see concurrency work" in a test. But chef uses
    #      it for real traffic, so the collapse killed natural spread.
    #   2) Larger runs anchored to calendar midnight — if chef clicked
    #      Start late in the day, half the slots were past-due and
    #      drained immediately.
    #
    # New behavior: regardless of run size, re-anchor the plan so the
    # earliest session fires ~30 s from NOW, and the full plan spans
    # the next 24 hours (preserving the relative spacing jitter).
    # Chef gets natural gaps whatever time they click Start.
    #
    # Env override:
    #   GT_PLAN_BURST=1  — force the old test-burst (90 s) for debugging.
    import os as _os
    now = _time.time()
    burst_test = _os.environ.get("GT_PLAN_BURST", "").strip() in ("1", "true", "yes")
    if burst_test:
        for r in rows:
            r["due_epoch"] = now + rng.uniform(5, 90)
    else:
        # Re-anchor: earliest = now + 30s, span = N × 50 min (clamped
        # to 24 h). Each session spaced evenly in a bucket with ±30%
        # jitter so gaps look natural (65-115 min avg for Daily=10,
        # etc.) instead of mathematical grid.
        rows_sorted = sorted(rows, key=lambda r: r["due_epoch"])
        target_first = now + 30.0
        # Target span: ~85 min × count, clamped between 1 h and 24 h.
        # Daily=10 → ~14 h spread (gap ~85 min each with jitter).
        # Daily=20 → ~24 h (clamped), gap ~72 min.
        # Daily=100+ → 24 h (clamped), gap <15 min.
        target_span = max(3600.0, min(24 * 3600.0, len(rows_sorted) * 85 * 60.0))
        bucket = target_span / len(rows_sorted)
        for i, r in enumerate(rows_sorted):
            base = target_first + i * bucket
            jitter = rng.uniform(-bucket * 0.30, bucket * 0.30)
            r["due_epoch"] = max(target_first, base + jitter)

    job_objs = [
        new_job(campaign.id, r["due_epoch"],
                country=r["country"], device_type=r["device_type"])
        for r in rows
    ]
    q.enqueue_many(job_objs)
    return len(job_objs)
