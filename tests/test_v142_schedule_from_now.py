"""v0.12.142 — schedule from Start click, not calendar midnight.

Chef complaint: Start click at 9 AM BD → all 10 sessions fire
back-to-back in <2 min. Two root causes:
  1) commit_plan collapsed ≤20 session runs to a 90-second burst
     (the "test mode" that leaked into production use).
  2) Larger runs anchored to calendar midnight — past-due slots
     all fired immediately when chef started mid-day.

Fix: regardless of run size, re-anchor plan so first session fires
30s from NOW, spread evenly (±30% jitter) across N × 85 min window
(clamped 1h-24h).
"""
import datetime as dt
import os
import random
import time

import pytest

from ghosttraffic.campaigns.schema import Campaign
from ghosttraffic.scheduler.planner import commit_plan, plan_day


def _campaign():
    return Campaign(
        id="t", name="t", target_url="https://example.com/",
        target_hostname="example.com", target_keywords=["blog"],
        geo_allowlist=["US", "GB", "CA", "AU", "DE", "FI", "CH", "BG"],
        device_allowlist=["mobile", "desktop"], enabled=True,
    )


class _FakeQueue:
    def __init__(self):
        self.jobs = []
    def enqueue_many(self, jobs):
        self.jobs.extend(jobs)
        return len(jobs)


def test_small_run_no_longer_collapses_to_burst(monkeypatch):
    """10 sessions should span hours, not 90 seconds."""
    monkeypatch.delenv("GT_PLAN_BURST", raising=False)
    q = _FakeQueue()
    commit_plan(_campaign(), target_sessions=10, queue=q, rng=random.Random(1))
    assert len(q.jobs) == 10
    dues = sorted(j.due_epoch for j in q.jobs)
    span_hr = (dues[-1] - dues[0]) / 3600.0
    assert span_hr > 6.0, f"small run collapsed to {span_hr:.1f}h — bug regressed"


def test_first_session_fires_soon_after_start():
    """First session must be ≤2 min from now."""
    q = _FakeQueue()
    now = time.time()
    commit_plan(_campaign(), target_sessions=10, queue=q, rng=random.Random(2))
    dues = sorted(j.due_epoch for j in q.jobs)
    first_delay = dues[0] - now
    assert 25 < first_delay < 120, (
        f"first session delay {first_delay:.1f}s out of range (25-120)"
    )


def test_last_session_within_24_hours():
    q = _FakeQueue()
    now = time.time()
    commit_plan(_campaign(), target_sessions=10, queue=q, rng=random.Random(3))
    dues = sorted(j.due_epoch for j in q.jobs)
    last_delay_hr = (dues[-1] - now) / 3600.0
    assert last_delay_hr < 25, (
        f"last session {last_delay_hr:.1f}h out — beyond 24h window"
    )


def test_daily_10_spans_about_14_hours():
    """With 10 sessions × 85 min = 850 min = 14.2 h target span."""
    q = _FakeQueue()
    commit_plan(_campaign(), target_sessions=10, queue=q, rng=random.Random(4))
    dues = sorted(j.due_epoch for j in q.jobs)
    span_hr = (dues[-1] - dues[0]) / 3600.0
    assert 10 < span_hr < 16, f"span {span_hr:.1f}h not ~14h"


def test_daily_20_spans_about_24_hours_clamped():
    """20 × 85 = 1700 min = 28h, clamped to 24h."""
    q = _FakeQueue()
    commit_plan(_campaign(), target_sessions=20, queue=q, rng=random.Random(5))
    dues = sorted(j.due_epoch for j in q.jobs)
    span_hr = (dues[-1] - dues[0]) / 3600.0
    assert 18 < span_hr < 25, f"span {span_hr:.1f}h — should be ~24h clamped"


def test_daily_100_also_spans_24h_clamped():
    q = _FakeQueue()
    commit_plan(_campaign(), target_sessions=100, queue=q, rng=random.Random(6))
    dues = sorted(j.due_epoch for j in q.jobs)
    span_hr = (dues[-1] - dues[0]) / 3600.0
    assert 20 < span_hr < 25
    # 100 sessions in 24h = avg gap 14.4 min
    gaps = [(dues[i+1] - dues[i]) / 60 for i in range(len(dues)-1)]
    avg_gap = sum(gaps) / len(gaps)
    assert 10 < avg_gap < 20


def test_gaps_vary_not_fixed_pattern():
    """Gaps should vary (jitter ±30%) — not identical."""
    q = _FakeQueue()
    commit_plan(_campaign(), target_sessions=10, queue=q, rng=random.Random(7))
    dues = sorted(j.due_epoch for j in q.jobs)
    gaps = [dues[i+1] - dues[i] for i in range(len(dues)-1)]
    assert len(set(round(g, 1) for g in gaps)) >= 7, (
        "gaps too uniform — jitter not applied"
    )


def test_no_duplicate_timestamps():
    """No two sessions at exact same epoch."""
    q = _FakeQueue()
    commit_plan(_campaign(), target_sessions=10, queue=q, rng=random.Random(8))
    dues = [j.due_epoch for j in q.jobs]
    assert len(dues) == len(set(dues)), "duplicate due_epoch"


def test_burst_env_still_works(monkeypatch):
    """GT_PLAN_BURST=1 restores old 90s burst for debugging."""
    monkeypatch.setenv("GT_PLAN_BURST", "1")
    q = _FakeQueue()
    now = time.time()
    commit_plan(_campaign(), target_sessions=10, queue=q, rng=random.Random(9))
    dues = sorted(j.due_epoch for j in q.jobs)
    span_s = dues[-1] - dues[0]
    assert span_s < 100, f"burst mode span {span_s:.1f}s — should be <100s"


def test_sessions_span_forward_in_time():
    """Average of first third must be < average of last third."""
    q = _FakeQueue()
    commit_plan(_campaign(), target_sessions=15, queue=q, rng=random.Random(10))
    dues = sorted(j.due_epoch for j in q.jobs)
    first_third_avg = sum(dues[:5]) / 5
    last_third_avg = sum(dues[-5:]) / 5
    assert last_third_avg > first_third_avg, "plan goes backward"


def test_late_afternoon_start_still_spreads():
    """Bug scenario: chef clicks Start at 4 PM BD, used to see burst."""
    q = _FakeQueue()
    now = time.time()
    commit_plan(_campaign(), target_sessions=20, queue=q, rng=random.Random(11))
    dues = sorted(j.due_epoch for j in q.jobs)
    # No session should be past-due
    past_due = sum(1 for d in dues if d < now)
    assert past_due == 0, f"{past_due} sessions past-due at Start — bug regressed"
