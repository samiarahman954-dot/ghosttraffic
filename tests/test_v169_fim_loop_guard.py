"""v0.12.169 — FIM loop-guard emergency fix.

Chef installed v168 and reported: "target link e jetei dei na sob
ulata palata" = "doesn't even go to the target link, everything
inverted". Root cause: when entry had already failed to an error
page (chromewebdata) before target_dwell started, FIM's
target_url snapshot captured the error page URL. Then the
framenavigated listener kept firing recovery → goto(error_url) →
framenavigated fires again → infinite loop.

Fixes:

1. FIM.start() REFUSES to start if target_url is not a real
   http(s) URL. Session runs without FIM rather than spin.

2. verify_and_recover has a reentrancy guard (_in_recovery).
   Its own page.goto() triggers framenavigated which schedules
   another recovery — the guard blocks the recursion.

3. Both recovery branches that call page.goto(target_url) first
   check target_url.startswith(("http://", "https://")).
"""
from __future__ import annotations

import pathlib


def test_fim_start_refuses_invalid_target_url():
    src = pathlib.Path(
        "src/ghosttraffic/behavior/flow_integrity.py"
    ).read_text(encoding="utf-8")
    assert "FIM NOT STARTED" in src
    assert 'self.target_url.startswith("about:")' in src
    assert 'self.target_url.startswith("chrome-error:")' in src


def test_fim_reentrancy_guard_present():
    src = pathlib.Path(
        "src/ghosttraffic/behavior/flow_integrity.py"
    ).read_text(encoding="utf-8")
    assert "_in_recovery" in src
    # verify_and_recover checks the guard and delegates to _do_recover
    assert "self._in_recovery = True" in src
    assert "self._in_recovery = False" in src
    assert "async def _do_recover" in src


def test_fim_browser_internal_only_gotos_http_url():
    """The browser-internal recovery branch must not goto about:blank
    or chrome-error: or data: — that would loop."""
    src = pathlib.Path(
        "src/ghosttraffic/behavior/flow_integrity.py"
    ).read_text(encoding="utf-8")
    start = src.find("if is_browser_internal:")
    body = src[start:start + 2000]
    assert 'tu.startswith(("http://", "https://"))' in body


def test_fim_strategy3_goto_only_http_url():
    """Strategy 3 also gated — no goto to non-http target_url."""
    src = pathlib.Path(
        "src/ghosttraffic/behavior/flow_integrity.py"
    ).read_text(encoding="utf-8")
    start = src.find("# Strategy 3:")
    body = src[start:start + 1000]
    assert 'self.target_url.startswith(("http://", "https://"))' in body


def test_fim_start_does_not_spawn_loop_on_bad_target():
    """When the invalid-target branch returns early, _bg_task is
    never spawned (so the monitor loop doesn't run), and we return
    BEFORE self._started = True."""
    src = pathlib.Path(
        "src/ghosttraffic/behavior/flow_integrity.py"
    ).read_text(encoding="utf-8")
    # Locate the validation block
    bad_idx = src.find("bad = (")
    started_idx = src.find("self._started = True", bad_idx)
    bg_task_idx = src.find("self._bg_task = asyncio.create_task", bad_idx)
    warn_idx = src.find("FIM NOT STARTED", bad_idx)
    return_idx = src.find("return\n", warn_idx)

    # The early "return" must come BEFORE _started=True and bg_task spawn
    assert warn_idx < return_idx < started_idx
    assert warn_idx < return_idx < bg_task_idx


def test_verify_and_recover_short_circuits_when_in_recovery():
    """If _in_recovery is True, verify_and_recover must return False
    without running a second recovery cycle."""
    src = pathlib.Path(
        "src/ghosttraffic/behavior/flow_integrity.py"
    ).read_text(encoding="utf-8")
    start = src.find("if getattr(self, \"_in_recovery\", False):")
    body = src[start:start + 400]
    assert "return False" in body
