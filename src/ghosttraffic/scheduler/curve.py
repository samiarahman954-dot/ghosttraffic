from __future__ import annotations

import datetime as _dt
import random

DEFAULT_SHAPE_LOCAL_HOUR = {
    0: 0.5, 1: 0.3, 2: 0.2, 3: 0.15, 4: 0.1, 5: 0.15,
    6: 0.4, 7: 0.9, 8: 1.3, 9: 1.5, 10: 1.6, 11: 1.6,
    12: 2.0, 13: 2.1, 14: 1.7, 15: 1.7, 16: 1.9, 17: 2.4,
    18: 2.8, 19: 3.0, 20: 3.2, 21: 3.0, 22: 2.2, 23: 1.2,
}


# v0.12.58 — weekday audience factor. Real blog traffic peaks Mon-Thu,
# dips Friday PM, drops hard on weekends. The planner multiplies
# hourly_weights_utc's result by this so chef's daily plan matches real
# audience rhythm (more sessions Monday 10am, fewer Saturday 3am).
WEEKDAY_FACTOR = [1.00, 1.05, 1.08, 1.02, 0.90, 0.70, 0.65]  # Mon..Sun


def shape_for_date(date: _dt.date) -> dict[int, float]:
    """Return the hour-weight shape for a given date. Weekdays use the
    default blog-traffic curve; weekends shift later (people wake up
    later, no 10am office-break peak) and flatten out through afternoon.

    v0.12.58 — different weekday vs weekend SHAPE means the planner's
    output varies per day, so a detector cannot learn one fixed
    distribution from amader daily plans.

    v0.12.141 — chef control via GT_SPREAD_MODE env:
      "natural" (default): diurnal peak-weighted (above)
      "even": flat across all hours (24-hour uniform)
      "waking": flat across 8am-10pm local, zero elsewhere (14 hours)
      "aggressive": concentrated at peak hours only (18-22 local)
    """
    import os
    mode = os.environ.get("GT_SPREAD_MODE", "natural").lower().strip()

    if mode == "even":
        return {h: 1.0 for h in range(24)}

    if mode == "waking":
        # Flat spread across 8 AM - 10 PM local (14 hours), zero
        # elsewhere so visitors look like real humans (no 3 AM traffic).
        return {h: (1.0 if 8 <= h < 22 else 0.0) for h in range(24)}

    if mode == "aggressive":
        # Concentrated peak-only (18-22 local = evening entertainment)
        return {
            h: (3.0 if 18 <= h < 22 else
                1.5 if 12 <= h < 18 else
                0.8 if 9 <= h < 12 else
                0.0)
            for h in range(24)
        }

    # Default: natural diurnal curve (weekday/weekend variation)
    dow = date.weekday()  # 0=Mon .. 6=Sun
    if dow < 5:  # weekdays
        return DEFAULT_SHAPE_LOCAL_HOUR
    # Weekend: shift morning peak later, dampen office-hours spike,
    # strengthen evening entertainment window.
    return {
        0: 0.6, 1: 0.5, 2: 0.4, 3: 0.3, 4: 0.2, 5: 0.2,
        6: 0.3, 7: 0.5, 8: 0.7, 9: 1.0, 10: 1.3, 11: 1.6,
        12: 1.8, 13: 1.9, 14: 2.0, 15: 2.1, 16: 2.2, 17: 2.4,
        18: 2.6, 19: 2.8, 20: 3.0, 21: 2.8, 22: 2.4, 23: 1.6,
    }


def hourly_weights_utc(total_sessions: int, tz_offset_hours: int,
                        shape: dict[int, float] | None = None,
                        rng: random.Random | None = None) -> dict[int, int]:
    """Distribute sessions across UTC hours following the local-time
    shape. v0.12.141 — fixes a small-n clumping bug where the fallback
    loop sorted by current count (all zeros) and fell back to hour
    number, dumping every session into UTC hours 0-2 regardless of
    geography. Now the fallback picks hours by WEIGHT descending, so
    each session lands in its country's heaviest-weight slot. For small
    n (2-5) this gives real spread: session 1 at the heaviest hour,
    session 2 at the second-heaviest, etc.
    """
    shape = shape or DEFAULT_SHAPE_LOCAL_HOUR
    rng = rng or random.Random()
    total_weight = sum(shape.values())
    per_hour: dict[int, int] = {h: 0 for h in range(24)}

    # Initial allocation by rounding (works well for large n)
    for local_h, w in shape.items():
        n = int(round(total_sessions * (w / total_weight)))
        utc_h = (local_h - tz_offset_hours) % 24
        per_hour[utc_h] += n

    diff = total_sessions - sum(per_hour.values())
    if diff != 0:
        # v0.12.141 — SORT BY WEIGHT, not by current count. Each local
        # hour gets its UTC-mapped index, and we pick heaviest-first.
        # Add small jitter to the sort key so chef's plans aren't
        # deterministic per date.
        local_hours_sorted = sorted(
            shape.keys(),
            key=lambda h: -shape[h] - rng.random() * 0.01,
        )
        for local_h in local_hours_sorted:
            if diff == 0:
                break
            utc_h = (local_h - tz_offset_hours) % 24
            per_hour[utc_h] += (1 if diff > 0 else -1)
            diff += -1 if diff > 0 else 1
    return per_hour


def jitter_within_hour(count: int, hour: int,
                        rng: random.Random | None = None) -> list[int]:
    rng = rng or random.Random()
    if count <= 0:
        return []
    gaps = [rng.expovariate(1.0) for _ in range(count)]
    total = sum(gaps) or 1.0
    scale = 60.0 / total
    cur = 0.0
    out: list[int] = []
    for g in gaps:
        cur += g * scale
        out.append(min(59, int(cur)))
    return out
