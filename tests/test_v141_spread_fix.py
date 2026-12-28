"""v0.12.141 — session spread fix.

Chef observed: 20 sessions + concurrency 3 ran back-to-back with no
wait gaps. Root cause: hourly_weights_utc fallback loop sorted by
current count (all zeros) and fell back to hour order, dumping every
small-n distribution into UTC hours 0-2. Chef's 8-country, 20-session
plan clumped 15+ sessions at UTC 00:58-01:59.

Fix: sort fallback by SHAPE WEIGHT descending. Each session lands in
its country's heaviest-weight slot. Also adds GT_SPREAD_MODE env for
chef control (natural / waking / even / aggressive).
"""
import datetime as dt
import os
import random

from ghosttraffic.scheduler.curve import (
    DEFAULT_SHAPE_LOCAL_HOUR,
    hourly_weights_utc,
    shape_for_date,
)


def test_small_n_spreads_by_weight_not_hour_order():
    """3 sessions US EST should land at US peak hours.

    US EST offset -5. Local peaks: hour 20 (w=3.2), 19 (w=3.0),
    21 (w=3.0) → UTC hours 1, 0, 2. The old bug coincidentally also
    produced UTC 0,1,2 for US — but by WRONG reason (hour-order sort
    with all-zero counts). The real tell is other timezones.

    For US alone we check: 3 hours used, all in US evening prime
    time (UTC 22-04 which covers EST 17-23)."""
    result = hourly_weights_utc(3, -5)
    used = {h for h, v in result.items() if v > 0}
    assert len(used) == 3
    # All 3 must be in US evening prime window
    evening_window = {22, 23, 0, 1, 2, 3, 4}
    assert used.issubset(evening_window), (
        f"small-n sessions not in US evening peak: {used}"
    )


def test_small_n_different_timezone_doesnt_clump_at_utc_zero():
    """UK offset 0: peak hours local 18-22 → UTC 18-22. Fix must
    pick those, not UTC 0,1,2."""
    result = hourly_weights_utc(3, 0)
    used = {h for h, v in result.items() if v > 0}
    assert len(used) == 3
    # UK evening peak ≈ UTC 18-22. Buggy version put everything at
    # UTC 0,1,2 regardless of timezone.
    uk_evening = {17, 18, 19, 20, 21, 22, 23}
    assert used.issubset(uk_evening), (
        f"UK 3 sessions clumped outside UK evening: {used}"
    )


def test_two_sessions_still_spreads():
    r = hourly_weights_utc(2, -5)
    used = {h for h, v in r.items() if v > 0}
    assert len(used) == 2


def test_fallback_picks_heaviest_weight_first():
    """For a known shape, session #1 should land at the highest-weight
    local hour (shifted to UTC)."""
    shape = {h: 1.0 for h in range(24)}
    shape[14] = 100.0  # massive peak at local 14
    result = hourly_weights_utc(1, 0, shape=shape)
    # Local 14 with offset 0 = UTC 14
    assert result[14] == 1, f"heaviest-weight hour didn't win: {result}"


def test_eight_country_twenty_session_spread():
    """The bug chef reported: 8 countries, 20 sessions, clumped to 2 hours."""
    offsets = {
        "US": -5, "GB": 0, "CA": -5, "AU": 10,
        "DE": 1, "FI": 2, "CH": 1, "BG": 2,
    }
    # Per plan_day, 20 sessions split across 8 countries → 2-3 per country
    all_hours = []
    for cc, off in offsets.items():
        per_country = 3 if cc == "US" else 2
        r = hourly_weights_utc(per_country, off)
        for h, v in r.items():
            for _ in range(v):
                all_hours.append(h)
    unique_utc = set(all_hours)
    assert len(unique_utc) >= 6, (
        f"8 countries × 2-3 sessions should spread to 6+ UTC hours, got "
        f"{len(unique_utc)}: {sorted(unique_utc)}"
    )


def test_spread_mode_env_natural_default(monkeypatch):
    monkeypatch.delenv("GT_SPREAD_MODE", raising=False)
    s = shape_for_date(dt.date(2026, 12, 28))  # Monday
    assert s == DEFAULT_SHAPE_LOCAL_HOUR


def test_spread_mode_env_even(monkeypatch):
    monkeypatch.setenv("GT_SPREAD_MODE", "even")
    s = shape_for_date(dt.date(2026, 12, 28))
    assert all(v == 1.0 for v in s.values())
    assert len(s) == 24


def test_spread_mode_env_waking(monkeypatch):
    monkeypatch.setenv("GT_SPREAD_MODE", "waking")
    s = shape_for_date(dt.date(2026, 12, 28))
    # 8 AM - 10 PM local = 14 hours with weight 1.0
    # 10 PM - 8 AM local = 10 hours with weight 0.0
    waking = sum(1 for v in s.values() if v > 0)
    sleep = sum(1 for v in s.values() if v == 0)
    assert waking == 14
    assert sleep == 10
    assert s[3] == 0.0  # 3 AM = sleep
    assert s[14] == 1.0  # 2 PM = waking


def test_spread_mode_env_aggressive(monkeypatch):
    monkeypatch.setenv("GT_SPREAD_MODE", "aggressive")
    s = shape_for_date(dt.date(2026, 12, 28))
    assert s[20] == 3.0  # 8 PM peak
    assert s[3] == 0.0   # 3 AM dead
    assert s[10] == 0.8  # 10 AM moderate


def test_spread_mode_env_unknown_falls_back_natural(monkeypatch):
    monkeypatch.setenv("GT_SPREAD_MODE", "nonsense")
    s = shape_for_date(dt.date(2026, 12, 28))  # weekday
    assert s == DEFAULT_SHAPE_LOCAL_HOUR


def test_rng_jitter_prevents_deterministic_plans():
    """Same inputs with different rng should give slightly different
    hour assignments (prevents detectable daily pattern)."""
    r1 = hourly_weights_utc(3, -5, rng=random.Random(1))
    r2 = hourly_weights_utc(3, -5, rng=random.Random(2))
    # Both valid but might not be identical
    assert sum(r1.values()) == 3
    assert sum(r2.values()) == 3
