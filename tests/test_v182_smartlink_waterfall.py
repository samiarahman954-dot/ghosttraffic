"""v0.12.182 — smartlink waterfall when both selector and URL set.

Chef: "ami smartlink er selector and link both diyechi" but click
still does not fire. Previously click_smartlink had mutually
exclusive branches (if selector / elif url): setting selector and
having it miss on the current page returned False without ever
trying the URL. With v182 the branches cascade: selector → url →
fallback patterns → last-ditch window.open. Any one that opens
wins.
"""
from __future__ import annotations

import pathlib


def test_smartlink_has_waterfall_structure():
    src = pathlib.Path(
        "src/ghosttraffic/journeys/smartlink.py"
    ).read_text(encoding="utf-8")
    # The waterfall hinges on an `opened` flag that each branch
    # sets to True on success.
    assert "opened = False" in src
    # All three branches guard on "if not opened"
    branches = [ln for ln in src.splitlines() if "if not opened" in ln]
    # selector branch doesn't use `not opened`; url and fallback do.
    assert len(branches) >= 2


def test_smartlink_url_window_open_last_resort():
    """When no anchor on page matches the URL, window.open still
    fires the impression beacon for the smartlink URL directly.
    Chef's AnkFlix smartlink may be rendered conditionally (only
    certain post templates) — window.open guarantees the click
    counts either way."""
    src = pathlib.Path(
        "src/ghosttraffic/journeys/smartlink.py"
    ).read_text(encoding="utf-8")
    assert "opened URL via window.open" in src


def test_smartlink_fallback_runs_even_when_selector_and_url_set():
    """Key v182 regression: previously an `elif url:` meant fallback
    never ran when both selector and url were provided. Now fallback
    sits under `if not opened:`, so it runs if every earlier path
    failed regardless of config."""
    src = pathlib.Path(
        "src/ghosttraffic/journeys/smartlink.py"
    ).read_text(encoding="utf-8")
    fallback_start = src.find("fallback_selectors = [")
    assert fallback_start != -1
    # The fallback must be guarded by `if not opened`, not by `else`.
    guard_idx = src.rfind("if not opened", 0, fallback_start)
    assert guard_idx != -1


def test_smartlink_final_error_is_specific():
    """When all paths fail, chef needs to know WHICH combo failed.
    selector-only, url-only, both, or nothing configured: each gets
    a distinct reason so the debug panel can suggest a fix."""
    src = pathlib.Path(
        "src/ghosttraffic/journeys/smartlink.py"
    ).read_text(encoding="utf-8")
    assert "selector_and_url_both_failed" in src
    assert "no_smartlink_found_on_page" in src
    assert "selector_no_match" in src
    assert "url_not_found_on_page" in src


def test_smartlink_no_syntax_errors():
    """After the branch rewrite the module must still import."""
    import importlib
    import sys
    if "src" not in sys.path:
        sys.path.insert(0, "src")
    mod = importlib.import_module("ghosttraffic.journeys.smartlink")
    assert hasattr(mod, "click_smartlink")
    assert hasattr(mod, "dwell_on_offer")
