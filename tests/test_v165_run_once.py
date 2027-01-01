"""v0.12.165 — Run 1 Test Session Now button.

Chef wants a fast-iteration way to test Sentinel verification:
click once = 1 session fires immediately, independent of the day
plan curve. Previously chef had to raise Max sessions/day + wait
for spread-out scheduler to fire one.

Changes:
- new endpoint POST /scheduler/run-once — inserts one job with
  due_epoch=now+1s and auto-starts pool (concurrency=1) if not
  already running
- Dashboard.tsx: "Run 1 Test Now" button next to Start/Stop
- api.ts: schedRunOnce(campaign_id?) method
"""
from __future__ import annotations

import pathlib


def test_run_once_endpoint_registered():
    src = pathlib.Path(
        "src/ghosttraffic/api/routes.py"
    ).read_text(encoding="utf-8")
    assert "/scheduler/run-once" in src
    assert "scheduler_run_once" in src


def test_run_once_enqueues_single_job():
    """Function logic present: picks geo+device, calls enqueue() not enqueue_many()."""
    src = pathlib.Path(
        "src/ghosttraffic/api/routes.py"
    ).read_text(encoding="utf-8")
    # Find the run_once function body
    start = src.find("async def scheduler_run_once")
    assert start > 0
    end = src.find("\n@router", start + 1)
    body = src[start:end]
    # Picks from allowlists
    assert "geo_allowlist" in body
    assert "device_allowlist" in body
    # Enqueues ONE job
    assert "JobQueue().enqueue(job)" in body
    # Due time is now+1 (not part of day plan)
    assert "_time.time() + 1.0" in body or "time.time() + 1.0" in body


def test_run_once_auto_starts_pool_if_needed():
    src = pathlib.Path(
        "src/ghosttraffic/api/routes.py"
    ).read_text(encoding="utf-8")
    start = src.find("async def scheduler_run_once")
    end = src.find("\n@router", start + 1)
    body = src[start:end]
    assert "_pool_task" in body
    assert "WorkerPool" in body
    assert "pool_auto_started" in body


def test_ui_api_has_run_once_method():
    src = pathlib.Path("ui/renderer/api.ts").read_text(encoding="utf-8")
    assert "schedRunOnce" in src
    assert "/scheduler/run-once" in src


def test_dashboard_has_run_once_button():
    src = pathlib.Path(
        "ui/renderer/components/Dashboard.tsx"
    ).read_text(encoding="utf-8")
    assert "Run 1 Test Now" in src
    assert "api.schedRunOnce()" in src
    assert "'run_once'" in src


def test_run_once_returns_job_id():
    src = pathlib.Path(
        "src/ghosttraffic/api/routes.py"
    ).read_text(encoding="utf-8")
    start = src.find("async def scheduler_run_once")
    end = src.find("\n@router", start + 1)
    body = src[start:end]
    assert '"job_id"' in body
    assert '"country"' in body
    assert '"device"' in body


def test_run_once_handles_no_campaign():
    src = pathlib.Path(
        "src/ghosttraffic/api/routes.py"
    ).read_text(encoding="utf-8")
    start = src.find("async def scheduler_run_once")
    end = src.find("\n@router", start + 1)
    body = src[start:end]
    assert "no_campaign" in body


def test_run_once_rate_limited():
    """Prevent chef spamming 1000 clicks accidentally."""
    src = pathlib.Path(
        "src/ghosttraffic/api/routes.py"
    ).read_text(encoding="utf-8")
    start = src.find("async def scheduler_run_once")
    end = src.find("\n@router", start + 1)
    # rate_limit decorator is ABOVE the function — check the 20 lines
    # preceding start
    pre = src[max(0, start - 500):start]
    assert "rate_limit" in pre and "scheduler.run_once" in pre
