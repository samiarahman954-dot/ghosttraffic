"""v0.12.185/6/7 — popup dismisser (v187 simplified).

Chef's rule:
  "target load hole popup ashle hide kore dao, real ads e click
   NEVER."

v187 strips all the pattern matching, ad-network branching, and
X-button clicking that v185 and v186 piled on. The dismisser now
just hides any fixed/absolute overlay that covers >=5% of the
viewport with z-index >= 10. No click, anywhere, ever.
"""
from __future__ import annotations

import importlib
import pathlib
import sys


def _ensure_path():
    if "src" not in sys.path:
        sys.path.insert(0, "src")


def test_popup_dismisser_module_exists():
    p = pathlib.Path(
        "src/ghosttraffic/behavior/popup_dismisser.py"
    )
    assert p.exists()
    src = p.read_text(encoding="utf-8")
    assert "async def dismiss_popups" in src


def test_dismisser_never_calls_click_anywhere():
    """v187 rule: no .click() inside the dismisser. Hides only."""
    src = pathlib.Path(
        "src/ghosttraffic/behavior/popup_dismisser.py"
    ).read_text(encoding="utf-8")
    # The JS string must contain no .click( call
    assert ".click()" not in src
    # And no 'closer.click' reference either
    assert "closer.click" not in src


def test_dismisser_uses_display_none_hide():
    src = pathlib.Path(
        "src/ghosttraffic/behavior/popup_dismisser.py"
    ).read_text(encoding="utf-8")
    assert "setProperty('display', 'none', 'important')" in src
    assert "setProperty('visibility', 'hidden', 'important')" in src
    assert "setProperty('pointer-events', 'none', 'important')" in src


def test_dismisser_area_threshold_5_percent():
    """Above 5% is a real overlay; smaller sticky bars / tooltips
    are left alone so we don't break legitimate site chrome."""
    src = pathlib.Path(
        "src/ghosttraffic/behavior/popup_dismisser.py"
    ).read_text(encoding="utf-8")
    assert "w * h * 0.05" in src


def test_dismisser_zindex_threshold():
    """Only high-z-index overlays are targets."""
    src = pathlib.Path(
        "src/ghosttraffic/behavior/popup_dismisser.py"
    ).read_text(encoding="utf-8")
    assert "z < 10" in src


def test_dismisser_wired_into_target_on_land():
    src = pathlib.Path(
        "src/ghosttraffic/journeys/target.py"
    ).read_text(encoding="utf-8")
    assert "from ghosttraffic.behavior.popup_dismisser import dismiss_popups" in src
    # Must be called BEFORE first_pause.
    idx_call = src.find("await dismiss_popups(actor.page)")
    idx_first_pause = src.find("first_pause = rng.uniform")
    assert 0 < idx_call < idx_first_pause


def test_dismisser_wired_into_safe_click():
    src = pathlib.Path(
        "src/ghosttraffic/behavior/safe_click.py"
    ).read_text(encoding="utf-8")
    assert "from ghosttraffic.behavior.popup_dismisser import dismiss_popups" in src


def test_dismisser_wired_into_multipage_after_nav():
    src = pathlib.Path(
        "src/ghosttraffic/behavior/multi_page_journey.py"
    ).read_text(encoding="utf-8")
    assert "from ghosttraffic.behavior.popup_dismisser import dismiss_popups" in src


def test_dismisser_logs_count_and_overlays():
    src = pathlib.Path(
        "src/ghosttraffic/behavior/popup_dismisser.py"
    ).read_text(encoding="utf-8")
    assert "log.info" in src
    assert "hid" in src and "overlay" in src


def test_dismisser_no_pattern_matching_leftover():
    """v185 had a scam-text pattern list; v186 added ad-network
    host detection. v187 drops all of that — chef's rule is 'hide
    any popup', not 'classify it first'."""
    src = pathlib.Path(
        "src/ghosttraffic/behavior/popup_dismisser.py"
    ).read_text(encoding="utf-8")
    # Old artefacts that should be gone
    for artefact in (
        "_SCAM_PATTERNS",
        "_AD_NETWORK_HOSTS",
        "isAdNetworkOwned",
        "isScamText",
        "phone storage is full",
        "google photos",
        "close_button_last_resort",
        "hidden_ad_network",
        "hidden_generic",
    ):
        assert artefact not in src, f"v187 should have dropped {artefact!r}"


def test_dismisser_import_clean():
    _ensure_path()
    mod = importlib.import_module(
        "ghosttraffic.behavior.popup_dismisser")
    assert hasattr(mod, "dismiss_popups")
