"""v0.12.185 — fake-popup dismisser.

Chef's Jan 3 screenshot showed a fake Google-Photos-styled
"Phone Storage is Full" popup on cyberanowar.xyz. The popup had
Confirm / Cancel buttons and a small X in the corner. safe_click
mis-identified the popup body as content (the overlay's class name
had no 'ad' or 'popup' string — it masqueraded as a system
notification modal) and clicked Confirm, navigating us to the scam
ad landing.

The dismisser runs BEFORE the first click of every session and
before every safe_background_click. It:

  - Scans fixed/absolute overlays covering >=4% of viewport.
  - Matches scam patterns in the visible text.
  - Clicks the CLOSE control (X) if present, or hides the element
    with inline styles as fallback.
  - NEVER clicks Confirm / Cancel / Allow / OK.
"""
from __future__ import annotations

import pathlib


def test_popup_dismisser_module_exists():
    p = pathlib.Path(
        "src/ghosttraffic/behavior/popup_dismisser.py"
    )
    assert p.exists()
    src = p.read_text(encoding="utf-8")
    assert "async def dismiss_popups" in src


def test_scam_patterns_include_chef_screenshot_text():
    src = pathlib.Path(
        "src/ghosttraffic/behavior/popup_dismisser.py"
    ).read_text(encoding="utf-8")
    # Chef's Jan 3 screenshot patterns
    assert "phone storage is full" in src
    assert "google photos" in src
    # Common adjacent scam patterns that should be blocked
    assert "allow notifications" in src
    assert "virus detected" in src


def test_dismisser_never_clicks_confirm_or_allow():
    """The JS inside the dismisser must click ONLY close-style
    controls, never the primary confirm/cancel/allow buttons."""
    src = pathlib.Path(
        "src/ghosttraffic/behavior/popup_dismisser.py"
    ).read_text(encoding="utf-8")
    # The close-selector list must target close-ish controls
    assert "aria-label*=\"close\"" in src
    assert ".close" in src
    # The fallback must only match SHORT X-text controls
    # (NOT Confirm, Cancel, Allow which are multiple chars)
    assert "/^[x×⨯✕✖╳✗]$/i" in src
    # Must NEVER have a selector for Confirm/Allow/OK anywhere
    low = src.lower()
    assert 'querySelector("button:has-text(\\"confirm\\")"' not in low
    assert 'aria-label*="allow"' not in low
    assert 'aria-label*="confirm"' not in low


def test_dismisser_wired_into_target_on_land():
    src = pathlib.Path(
        "src/ghosttraffic/journeys/target.py"
    ).read_text(encoding="utf-8")
    assert "from ghosttraffic.behavior.popup_dismisser import dismiss_popups" in src
    # Must be called BEFORE first_pause (so popups can't intercept
    # the initial mouse drift).
    idx_call = src.find("await dismiss_popups(actor.page)")
    idx_first_pause = src.find("first_pause = rng.uniform")
    assert 0 < idx_call < idx_first_pause


def test_dismisser_wired_into_safe_click():
    src = pathlib.Path(
        "src/ghosttraffic/behavior/safe_click.py"
    ).read_text(encoding="utf-8")
    assert "from ghosttraffic.behavior.popup_dismisser import dismiss_popups" in src
    # Must run BEFORE the random point loop, so a popup that just
    # appeared is gone before the probe picks a click coord.
    idx_call = src.find("await dismiss_popups(page)")
    idx_loop = src.find("for _ in range(attempts):")
    assert 0 < idx_call < idx_loop


def test_dismisser_wired_into_multipage_after_nav():
    src = pathlib.Path(
        "src/ghosttraffic/behavior/multi_page_journey.py"
    ).read_text(encoding="utf-8")
    assert "from ghosttraffic.behavior.popup_dismisser import dismiss_popups" in src


def test_dismisser_logs_which_strategy_used():
    """Chef's debug panel needs to see WHICH popup got dismissed
    and how (hide vs last-resort click) so repeat offenders can be
    traced to a specific ad zone. v186 renamed strategies."""
    src = pathlib.Path(
        "src/ghosttraffic/behavior/popup_dismisser.py"
    ).read_text(encoding="utf-8")
    assert "log.info" in src
    assert "dismissed" in src
    # v186 strategies
    assert "hidden_ad_network" in src
    assert "hidden_generic" in src
    assert "close_button_last_resort" in src


def test_dismisser_area_threshold_sensible():
    """Below 4% the probe rejects candidates — avoids treating a
    tiny tooltip as an overlay. Above a half-viewport no real
    legitimate modal fills that much, so the match stays reliable."""
    src = pathlib.Path(
        "src/ghosttraffic/behavior/popup_dismisser.py"
    ).read_text(encoding="utf-8")
    assert "w * h * 0.04" in src


def test_dismisser_import_clean():
    """Regression: module must import without side effects."""
    import importlib
    import sys
    if "src" not in sys.path:
        sys.path.insert(0, "src")
    mod = importlib.import_module(
        "ghosttraffic.behavior.popup_dismisser")
    assert hasattr(mod, "dismiss_popups")
