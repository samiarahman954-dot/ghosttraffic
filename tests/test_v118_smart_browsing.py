"""v0.12.118 — Smart human-paced browsing.

Chef watching the browser reported scroll looked bot-fast + jerky.
Complete tempo rebuild from tab-open to navigation:

- scroll_chunks: impulse 420→200, tick pause 32→80ms (slower bursts)
- target.on_target: first_pause 2-6s → 3.5-8s + cursor drift;
  per-scroll amount 35-90% → 20-55% of viewport + pre-scroll pause
- multi_page_journey home-first: big window.scrollBy jumps → 3-5
  smooth smaller bites + cursor drift + pre-click hover
- google.enter_via_google: added 1.5-4s arrival pause before typing,
  2-5s SERP-scanning pause + 400-900ms hover before clicking result
"""
import sys
sys.path.insert(0, "src")


def test_scroll_default_slower():
    import inspect
    from ghosttraffic.behavior.scroll import scroll_chunks_inertial
    src = inspect.getsource(scroll_chunks_inertial)
    # Default impulse_mu now 200 (was 420)
    assert "impulse_mu: float = 200" in src


def test_scroll_tick_pause_slower():
    body = open("src/ghosttraffic/behavior/scroll.py", encoding="utf-8").read()
    # First tick pause now 110ms baseline (was 32ms)
    assert "gauss(110" in body or "max(60.0, rng.gauss(110" in body


def test_target_first_pause_longer():
    body = open("src/ghosttraffic/journeys/target.py", encoding="utf-8").read()
    # v118: 2.0,6.0 → 3.5,8.0. v134 (chef's 10s min): 3.5,8.0 → 10.5,16.0
    assert "rng.uniform(10.5, 16.0)" in body


def test_target_scroll_amount_reduced():
    body = open("src/ghosttraffic/journeys/target.py", encoding="utf-8").read()
    # Was 0.35, 0.90 of viewport — now 0.20, 0.55
    assert 'vp["height"] * 0.20' in body
    assert 'vp["height"] * 0.55' in body


def test_target_pre_scroll_pause():
    body = open("src/ghosttraffic/journeys/target.py", encoding="utf-8").read()
    # New pre-scroll micro pause 200-550ms
    assert "rng.uniform(200, 550)" in body


def test_target_cursor_drift_on_arrival():
    body = open("src/ghosttraffic/journeys/target.py", encoding="utf-8").read()
    assert "mouse.move" in body
    # Movement right after first_pause setup
    assert "steps=rng.randint(6, 14)" in body


def test_home_first_uses_smooth_scrolls():
    body = open("src/ghosttraffic/behavior/multi_page_journey.py", encoding="utf-8").read()
    # No more giant 0.3 + 0.4 viewport jumps
    assert "innerHeight * 0.3" not in body
    assert "innerHeight * 0.4" not in body
    # Now uses 3-5 small bites + smooth behavior
    assert "rng.randint(3, 5)" in body
    assert "behavior: 'smooth'" in body


def test_home_first_pre_click_hover():
    body = open("src/ghosttraffic/behavior/multi_page_journey.py", encoding="utf-8").read()
    assert "scroll_into_view_if_needed" in body
    assert "rng.uniform(400, 900)" in body
    # Cursor move to button before click
    assert "bounding_box" in body


def test_google_arrival_pause():
    body = open("src/ghosttraffic/journeys/entries/google.py", encoding="utf-8").read()
    # Human arrival: 1.5-4s pause before typing
    assert "rng.uniform(1500, 4000)" in body


def test_google_serp_scan_pause():
    body = open("src/ghosttraffic/journeys/entries/google.py", encoding="utf-8").read()
    # 2-5s eye scan + 400-900ms click hover
    assert "rng.uniform(2000, 5000)" in body
    assert "rng.uniform(400, 900)" in body


def test_scroll_chunks_api_unchanged():
    """Public signature preserved so nothing breaks."""
    from ghosttraffic.behavior.scroll import scroll_chunks
    import random
    chunks = scroll_chunks(500, random.Random(42))
    assert len(chunks) > 0
    # Each chunk is (delta, pause_ms)
    for delta, pause in chunks:
        assert isinstance(delta, (int, float))
        assert isinstance(pause, (int, float))
        # Pauses now in 55-200ms range (not 14-50 like before)
        assert pause >= 50, f"tick pause too fast: {pause}ms"


def test_scroll_direction_preserved():
    from ghosttraffic.behavior.scroll import scroll_chunks
    import random
    down = scroll_chunks(500, random.Random(7))
    up = scroll_chunks(-500, random.Random(7))
    assert all(d > 0 for d, _ in down)
    assert all(d < 0 for d, _ in up)
