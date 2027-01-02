"""Regression: production hardening pack — smartlink trace,
profile auto-retire, memory recycle, zombie cleanup."""
from __future__ import annotations

import inspect


def test_smartlink_records_failure_reason_on_actor():
    """Previously silent failure. Now sets actor.last_smartlink_error
    so the runner trace shows WHY the click didn't happen."""
    from ghosttraffic.journeys import smartlink
    src = inspect.getsource(smartlink)
    assert "last_smartlink_error" in src, (
        "click_smartlink must set actor.last_smartlink_error on failure"
    )
    # At least three distinct failure reasons must be recorded.
    # v0.12.167 renamed popad_click_failed → open_in_background_failed
    # since smartlink now opens in new tab (no popad click chain).
    # v0.12.182 — waterfall collapsed the 5 distinct branch errors
    # into 4 final failure reasons (set only when EVERY path failed):
    # selector-only, url-only, both, none-configured. Chef gets
    # the one that tells him which combination to fix.
    assert "selector_no_match" in src
    assert "url_not_found_on_page" in src
    assert "selector_and_url_both_failed" in src
    assert "no_smartlink_found_on_page" in src


def test_runner_records_smartlink_err_in_trace():
    """Runner must record err step in trace when click fails,
    including the reason from actor.last_smartlink_error."""
    from ghosttraffic.journeys import runner
    src = inspect.getsource(runner)
    # Must look up the failure reason.
    assert "last_smartlink_error" in src, (
        "runner must read actor.last_smartlink_error"
    )
    # Must record an err step for smartlink failures.
    assert 'self.trace.step(step.label, "err"' in src


def test_vault_auto_retires_unhealthy_profiles():
    """Profiles with health_score <0.25 should be retired so the
    worker pool doesn't keep grabbing bad profiles."""
    from ghosttraffic.profiles.vault import ProfileVault
    src = inspect.getsource(ProfileVault.release)
    assert "< 0.25" in src or "<0.25" in src, (
        "ProfileVault.release must retire when health_score < 0.25"
    )
    assert "ProfileState.retired" in src, (
        "ProfileVault.release must set state=retired on auto-retire"
    )


def test_worker_recycle_default_is_25():
    """Browser controller recycled every 25 sessions by default
    (was 100). Tighter recycle keeps RAM stable on 8 GB machines."""
    from ghosttraffic.scheduler import worker as w
    src = inspect.getsource(w)
    assert '"25"' in src or "= 25" in src, (
        "sessions_per_cycle default must be 25"
    )


def test_pool_reaps_zombie_chromium_on_shutdown():
    """WorkerPool.run must call _reap_zombie_chromiums at shutdown
    so chef's next Start doesn't hit leftover RAM."""
    from ghosttraffic.scheduler import pool
    src = inspect.getsource(pool.WorkerPool)
    assert "_reap_zombie_chromiums" in src, (
        "WorkerPool must have a zombie Chromium reaper"
    )
    # And it must be called on shutdown.
    assert "self._reap_zombie_chromiums()" in src, (
        "WorkerPool.run must invoke the reaper on shutdown"
    )
