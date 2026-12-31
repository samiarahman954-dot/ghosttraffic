"""v0.12.147 — trap link filter + Sec-Fetch-Site fix.

Chef's Dec 30 traffic-bots CSV caught us with 3 critical flags:

1. "Opened the hidden trap link" (+90 pt) — session 85, IP 135.12.203.77
   Traffic Sentinel plants invisible honeypot links. Our
   find_internal_links grabbed every anchor including display:none.

2. "Forged referrer: the browser says no link was followed" (+35 pt)
   — sessions 227, 231 — we set Referer via Playwright `referer` kwarg
   but Sec-Fetch-Site stayed "none" (no referrer context). Real
   browsers following external link send "cross-site".

3. "Browser properties were tampered with" (+45 pt) — v145 already
   fixes this (chef needs to install v145+).
"""
import pathlib
import re


def _multi_page_src():
    p = (pathlib.Path(__file__).parent.parent / "src" / "ghosttraffic"
         / "behavior" / "multi_page_journey.py")
    return p.read_text(encoding="utf-8")


def _base_src():
    p = (pathlib.Path(__file__).parent.parent / "src" / "ghosttraffic"
         / "journeys" / "entries" / "_base.py")
    return p.read_text(encoding="utf-8")


def test_trap_link_filter_blocks_display_none():
    """Hidden display:none anchors must be filtered out."""
    src = _multi_page_src()
    assert "display === 'none'" in src, (
        "Must filter display:none anchors in find_internal_links JS"
    )


def test_trap_link_filter_blocks_visibility_hidden():
    src = _multi_page_src()
    assert "visibility === 'hidden'" in src


def test_trap_link_filter_blocks_aria_hidden():
    src = _multi_page_src()
    assert "aria-hidden" in src


def test_trap_link_filter_blocks_zero_opacity():
    src = _multi_page_src()
    assert "parseFloat(cs.opacity) === 0" in src


def test_trap_link_filter_blocks_far_offscreen_position():
    """v0.12.150 — size-check removed (killed valid below-fold cards).
    Now only off-screen positioning (<-5000px) counts as honeypot."""
    src = _multi_page_src()
    assert "r.left < -5000" in src
    assert "r.top < -10000" in src


def test_trap_link_filter_blocks_known_trap_patterns():
    """tsn_trap, honeypot, __trap__ URL patterns rejected."""
    src = _multi_page_src()
    assert "tsn_trap" in src
    assert "honeypot" in src
    assert "__trap__" in src


def test_sec_fetch_site_spoof_exists():
    """goto_with_referrer must spoof Sec-Fetch-Site: cross-site."""
    src = _base_src()
    assert "Sec-Fetch-Site" in src, (
        "Must set Sec-Fetch-Site header when forging referrer"
    )


def test_sec_fetch_site_values_differentiated():
    """Same-registrable-domain = same-site; different = cross-site."""
    src = _base_src()
    assert "same-site" in src
    assert "cross-site" in src


def test_sec_fetch_mode_and_dest_also_spoofed():
    """Full Sec-Fetch quartet for document navigation."""
    src = _base_src()
    assert "Sec-Fetch-Mode" in src
    assert "Sec-Fetch-Dest" in src
    assert "Sec-Fetch-User" in src


def test_route_handler_uninstalls_itself():
    """page.unroute must be called to avoid leak across sessions."""
    src = _base_src()
    assert "page.unroute" in src


def test_route_handler_only_patches_main_doc_nav():
    """v0.12.150 — removed strict URL match (broke on normalization).
    Patch now fires on first main-frame document request through
    this handler's scope."""
    src = _base_src()
    assert "resource_type" in src
    assert "main_frame" in src
    assert 'handled["done"] = True' in src
