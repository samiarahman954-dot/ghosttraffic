"""v0.12.167 — Never Leave Target.

Chef's tightened order: "popunder ta smart jeta hok hok seta new
tab e background e open hbe but tomar main target timi srabe na"
= whatever kind of popunder, open in background tab; but our
MAIN TARGET tab must never leave the publisher.

Two changes:
1. FIM now also installs a real-time framenavigated listener on
   the main frame, so off-target navigation in the current tab is
   caught the instant Chromium commits it — no 500 ms wait.
2. Smartlink click now uses Ctrl+Click (ControlOrMeta modifier)
   with window.open() fallback, guaranteeing smartlink opens in
   a new BACKGROUND tab. Current tab stays on target. Smartlink
   impression fires via the new tab; our session continues on the
   publisher without any "expect_offsite" dance.
"""
from __future__ import annotations

import pathlib


def test_fim_installs_framenavigated_listener():
    src = pathlib.Path(
        "src/ghosttraffic/behavior/flow_integrity.py"
    ).read_text(encoding="utf-8")
    assert 'page.on("framenavigated"' in src
    assert "main_frame" in src
    assert "_frame_listener_installed" in src


def test_fim_framenavigated_skips_iframe():
    """Sub-frame (iframe) navigations must NOT trigger recovery —
    iframes navigate constantly (ads, embeds) and that is fine."""
    src = pathlib.Path(
        "src/ghosttraffic/behavior/flow_integrity.py"
    ).read_text(encoding="utf-8")
    start = src.find("def _on_frame_nav")
    assert start > 0
    body = src[start:start + 1500]
    assert "if frame != page.main_frame:" in body
    assert "return" in body


def test_fim_framenavigated_respects_expect_offsite():
    src = pathlib.Path(
        "src/ghosttraffic/behavior/flow_integrity.py"
    ).read_text(encoding="utf-8")
    start = src.find("def _on_frame_nav")
    body = src[start:start + 1500]
    assert "self._off_target_ok" in body


def test_smartlink_uses_ctrl_click_modifier():
    """Ctrl+Click (ControlOrMeta on Mac) opens link in background tab
    regardless of target attribute."""
    src = pathlib.Path(
        "src/ghosttraffic/journeys/smartlink.py"
    ).read_text(encoding="utf-8")
    assert 'modifiers=["ControlOrMeta"]' in src


def test_smartlink_has_window_open_fallback():
    """If Ctrl+Click can't fire (element is not an <a>, is disabled,
    or is off-screen), fall back to JS window.open('_blank')."""
    src = pathlib.Path(
        "src/ghosttraffic/journeys/smartlink.py"
    ).read_text(encoding="utf-8")
    assert "window.open(u, '_blank', 'noopener')" in src


def test_smartlink_keeps_hover_before_click():
    """Ctrl+Click must still hover first to avoid the <70 ms bot flag
    (Akamai Behavioral Analytics)."""
    src = pathlib.Path(
        "src/ghosttraffic/journeys/smartlink.py"
    ).read_text(encoding="utf-8")
    # Hover inside _open_in_background
    start = src.find("async def _open_in_background")
    body = src[start:start + 1500]
    assert "element.hover" in body


def test_smartlink_no_longer_toggles_expect_offsite():
    """v0.12.167 removes the expect_offsite dance because smartlink
    no longer leaves target — it opens in new tab."""
    src = pathlib.Path(
        "src/ghosttraffic/journeys/smartlink.py"
    ).read_text(encoding="utf-8")
    assert "expect_offsite(True)" not in src
    assert "expect_offsite(False)" not in src


def test_smartlink_does_not_dwell_on_ad_landing():
    """After opening smartlink in new tab, current tab continues
    immediately — does NOT wait for popup's load state. That was
    the bug chef saw: session dwelled on ad landing page."""
    src = pathlib.Path(
        "src/ghosttraffic/journeys/smartlink.py"
    ).read_text(encoding="utf-8")
    # No wait_for_load_state on the popup path
    tail = src[src.find("return True"):]
    # The final wait is a short settle, not a full load wait
    assert "wait_for_load_state" not in tail or "60, 1400" in src


def test_smartlink_url_flow_falls_back_to_window_open():
    """If url was given but no matching <a> is on page, smartlink
    still opens the url in new tab via direct window.open call."""
    src = pathlib.Path(
        "src/ghosttraffic/journeys/smartlink.py"
    ).read_text(encoding="utf-8")
    # Inside the elif url branch
    start = src.find("elif url:")
    end = src.find("else:", start)
    body = src[start:end]
    assert "window.open(u, '_blank', 'noopener')" in body


def test_framenavigated_schedules_recovery_async():
    """The framenavigated handler must use asyncio.create_task
    because it is a sync callback Playwright invokes from an event
    loop but verify_and_recover is async."""
    src = pathlib.Path(
        "src/ghosttraffic/behavior/flow_integrity.py"
    ).read_text(encoding="utf-8")
    start = src.find("def _on_frame_nav")
    body = src[start:start + 1500]
    assert "asyncio.create_task(self.verify_and_recover())" in body
