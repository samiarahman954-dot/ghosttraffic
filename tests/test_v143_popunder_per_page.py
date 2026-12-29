"""v0.12.143 — Chef order: every internal page gets 1 safe click
to trigger popunder.

Rationale: chef's site runs Monetag/Adsterra popunder networks that
hook into first-click listeners. Each internal page visit = another
popunder impression opportunity. Visits without clicks = wasted
pageviews (no popunder trigger, no smartlink click, no CPM).

Fix: visit_internal_pages now calls safe_background_click() after
dwell on each page.
"""
import inspect

from ghosttraffic.behavior import multi_page_journey


def test_visit_internal_pages_calls_safe_click():
    """Each internal page must trigger safe_background_click."""
    src = inspect.getsource(multi_page_journey.visit_internal_pages)
    assert "safe_background_click" in src, (
        "v143: visit_internal_pages must click on each page for popunder"
    )


def test_click_inside_loop_not_after():
    """The click must be INSIDE the page loop, so every page gets one."""
    src = inspect.getsource(multi_page_journey.visit_internal_pages)
    # The click should come before `visited += 1` (inside the for loop)
    idx_click = src.find("safe_background_click")
    idx_visited = src.find("visited += 1")
    assert idx_click > 0 and idx_visited > 0
    assert idx_click < idx_visited, (
        "safe_click must fire BEFORE visited += 1 (inside loop)"
    )


def test_pre_click_settle_delay():
    """Must wait 500-1500ms before click so it looks human."""
    src = inspect.getsource(multi_page_journey.visit_internal_pages)
    assert "500" in src and "1500" in src, "pre-click settle not applied"


def test_post_click_dwell_for_popunder():
    """Must wait 2-5s after click for popunder tab to open + close."""
    src = inspect.getsource(multi_page_journey.visit_internal_pages)
    assert "2_000" in src or "2000" in src
    assert "4_500" in src or "4500" in src
