"""v0.12.154 — fix touchscreen typo + delay popunder for impressions.

Chef reported "only 2 impressions per session" and his Dec 31 TS
visit JSON showed:
  touch: 0 on iPhone mobile profile (should be high)
  visible_seconds: 6 on blog post (should be 90+)
  scroll: 0 (should scroll depth > 50%)

Root causes:
1. actor.py used `page.touch_screen.tap(...)` — Playwright's
   attribute is `page.touchscreen` (no underscore). AttributeError
   was caught silently → zero touch events on mobile profiles.
2. Popunder fired at 25-70% of session → stole focus → main tab
   became hidden → Monetag/Adsterra impression counting respects
   document.visibilityState → impressions dropped for rest of
   session. Now popunder fires at 70-90% so impressions happen
   first while tab is still focused.
"""
from __future__ import annotations

import pathlib


ACTOR_PY = pathlib.Path("src/ghosttraffic/behavior/actor.py")
TARGET_PY = pathlib.Path("src/ghosttraffic/journeys/target.py")


def test_touchscreen_attribute_no_underscore():
    """Fatal typo fixed: touch_screen → touchscreen."""
    src = ACTOR_PY.read_text(encoding="utf-8")
    # Must NOT reference the wrong attribute anywhere
    assert "page.touch_screen" not in src
    # Must use correct Playwright attribute
    assert "page.touchscreen.tap" in src


def test_touchscreen_tap_in_swipe():
    """Swipe warmup tap uses correct attribute."""
    src = ACTOR_PY.read_text(encoding="utf-8")
    assert "self.page.touchscreen.tap(start_x, start_y)" in src


def test_touchscreen_tap_in_click():
    """Mobile click uses correct attribute."""
    src = ACTOR_PY.read_text(encoding="utf-8")
    assert "self.page.touchscreen.tap(self.cursor.x, self.cursor.y)" in src


def test_popunder_trigger_shifted_to_late_session():
    """v154: popunder now at 70-90% of session (was 25-70%).
    v184 update: 3-tier split — late majority still present (0.70,
    0.90) but mid and early also appear; the old 0.25-0.70 block
    must still be gone."""
    src = TARGET_PY.read_text(encoding="utf-8")
    assert "0.70, 0.90" in src
    # Old pre-v154 range must be gone
    assert "duration_s * rng.uniform(0.25, 0.70)" not in src


def test_ad_viewability_waits_for_lazy_load():
    """v154: dwell_on_ads waits 1.5s before DOM scan for lazy slots."""
    src = pathlib.Path(
        "src/ghosttraffic/behavior/ad_viewability.py").read_text(
        encoding="utf-8")
    assert "wait_for_timeout(1500)" in src
    # Second pass for lazy-loaded slots after scroll
    assert "second pass" in src


def test_ad_viewability_logs_at_info_level():
    """v154: upgraded debug→info so chef sees ad activity in logs."""
    src = pathlib.Path(
        "src/ghosttraffic/behavior/ad_viewability.py").read_text(
        encoding="utf-8")
    assert 'log.info("dwell_on_ads: initial scan found' in src
    assert 'log.info("dwell_on_ads: total slots dwelled' in src
