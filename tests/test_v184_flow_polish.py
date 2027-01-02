"""v0.12.184 — end-to-end flow polish.

Two subtle patterns ML can learn from the v183 flow:

1. Popunder trigger fired at a FIXED 70-90% of session duration
   every single session. Anti-fraud behavioural models cluster on
   "every visitor clicks an ad at the same session-fraction". Now a
   3-tier session split (50% late, 30% mid, 20% early) keeps the
   impression-revenue-safe late bias as the majority but adds real
   variance.

2. Tab close fired 300-1200ms after the last step completed. Real
   users idle 5-15s between finishing reading and pressing Ctrl+W
   (looking at URL bar, drifting mouse, reaching for keyboard).
   Previous signature was "bot clicks last link, tab closes in
   under a second" which is a bot tell on its own.
"""
from __future__ import annotations

import pathlib


def test_popunder_trigger_has_three_tiers():
    src = pathlib.Path(
        "src/ghosttraffic/journeys/target.py"
    ).read_text(encoding="utf-8")
    # Must have tier selection
    assert "_tier = rng.random()" in src
    # Must define three distinct fractions
    assert "0.70, 0.90" in src  # late
    assert "0.50, 0.70" in src  # mid
    assert "0.30, 0.50" in src  # early


def test_popunder_tier_weights_favor_late():
    """Impression revenue depends on visible tab time. Early click
    steals focus → later impressions lost. Weighting has to keep
    late (0.70-0.90) as the majority tier."""
    src = pathlib.Path(
        "src/ghosttraffic/journeys/target.py"
    ).read_text(encoding="utf-8")
    # 0.50 threshold = 50% of sessions go late
    assert "_tier < 0.50" in src
    # 0.80 threshold = next 30% go mid, remaining 20% go early
    assert "_tier < 0.80" in src


def test_close_tab_has_pre_close_idle():
    src = pathlib.Path(
        "src/ghosttraffic/behavior/actor.py"
    ).read_text(encoding="utf-8")
    # Function must no longer use the old 300-1200 pause
    assert "rng.uniform(300, 1200)" not in src
    # And must have both reading-tail and hand-to-keyboard phases
    assert "rng.uniform(3_000, 8_000)" in src
    assert "rng.uniform(1_000, 5_000)" in src


def test_close_tab_has_cursor_drift():
    """Static cursor during the pre-close idle is its own bot tell
    for long idle periods. Must wiggle before closing."""
    src = pathlib.Path(
        "src/ghosttraffic/behavior/actor.py"
    ).read_text(encoding="utf-8")
    close_idx = src.find("async def close_tab_like_human")
    block = src[close_idx:close_idx + 1500]
    assert "page.mouse.move" in block


def test_close_tab_calls_page_close():
    """Regression: don't let the idle-pause rewrite break the actual
    close call."""
    src = pathlib.Path(
        "src/ghosttraffic/behavior/actor.py"
    ).read_text(encoding="utf-8")
    close_idx = src.find("async def close_tab_like_human")
    block = src[close_idx:close_idx + 2000]
    assert "page.close(run_before_unload=True)" in block
