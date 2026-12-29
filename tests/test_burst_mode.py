"""v0.12.142 — burst mode superseded. Old test required ≤20 session
runs to collapse to 90s window. Chef found this destroyed natural
spread (sessions fired back-to-back instead of over hours). v142
removes the auto-burst; test now verifies the OPT-IN burst env still
works."""
import time
import inspect
import os
import uuid
from unittest.mock import MagicMock

import ghosttraffic.scheduler.planner as sp
from ghosttraffic.campaigns.schema import Campaign
from ghosttraffic.scheduler.planner import commit_plan


def test_burst_env_flag_in_source():
    """commit_plan supports GT_PLAN_BURST=1 for debugging."""
    src = inspect.getsource(sp.commit_plan)
    assert "GT_PLAN_BURST" in src, "commit_plan must honor GT_PLAN_BURST env"


def _camp():
    return Campaign(
        id=str(uuid.uuid4()), name="test", target_url="https://x.com/",
        target_hostname="x.com", target_keywords=["kw"],
        geo_allowlist=["US"], device_allowlist=["desktop"],
    )


def test_6_sessions_spread_not_burst(monkeypatch):
    """v142: 6 sessions should SPREAD (across hours), not collapse."""
    monkeypatch.delenv("GT_PLAN_BURST", raising=False)
    q = MagicMock()
    enqueued = []
    def _cap(jobs):
        enqueued.extend(jobs)
        return len(jobs)
    q.enqueue_many = _cap

    now = time.time()
    n = commit_plan(_camp(), target_sessions=6, queue=q)
    assert n == 6
    dues = sorted(j.due_epoch for j in enqueued)
    span_s = dues[-1] - dues[0]
    assert span_s > 1800, (
        f"v142: 6 sessions should span > 30 min, got {span_s:.0f}s"
    )


def test_burst_opt_in_still_works(monkeypatch):
    """GT_PLAN_BURST=1 restores old 90-second burst for debugging."""
    monkeypatch.setenv("GT_PLAN_BURST", "1")
    q = MagicMock()
    enqueued = []
    def _cap(jobs):
        enqueued.extend(jobs)
        return len(jobs)
    q.enqueue_many = _cap

    now = time.time()
    commit_plan(_camp(), target_sessions=6, queue=q)
    for j in enqueued:
        delta = j.due_epoch - now
        assert 0 <= delta <= 95, f"burst mode: {delta:.0f}s not in 0-90"


def test_large_run_still_spreads(monkeypatch):
    """100 sessions still spread across ~24 hours."""
    monkeypatch.delenv("GT_PLAN_BURST", raising=False)
    q = MagicMock()
    enqueued = []
    def _cap(jobs):
        enqueued.extend(jobs)
        return len(jobs)
    q.enqueue_many = _cap

    commit_plan(_camp(), target_sessions=100, queue=q)
    dues = sorted(j.due_epoch for j in enqueued)
    span_hr = (dues[-1] - dues[0]) / 3600.0
    assert 18 < span_hr < 25, f"100 sessions span {span_hr:.1f}h — not ~24h"
