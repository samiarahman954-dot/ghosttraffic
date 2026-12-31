"""v0.12.150 — Sec-Fetch-Site patch now fires on any main-frame
doc nav, not strict URL match (broke on Twitter where Chromium
normalized the URL and strict match failed). Regression test
locks the loose match in place.
"""
from __future__ import annotations

import pathlib


BASE_PY = pathlib.Path("src/ghosttraffic/journeys/entries/_base.py")


def test_sec_fetch_patch_no_longer_requires_strict_url_match():
    src = BASE_PY.read_text(encoding="utf-8")
    # Old strict match REMOVED (would fail on URL normalization)
    assert 'req.url.rstrip("/") != url.rstrip("/")' not in src
    # New: patch any main-frame doc nav through handler
    assert "main_frame" in src
    assert 'req.resource_type != "document"' in src


def test_sec_fetch_handled_flag_prevents_re_patching():
    src = BASE_PY.read_text(encoding="utf-8")
    # Still single-shot — only first match patched
    assert 'handled["done"] = True' in src
    assert 'if handled["done"]' in src


def test_sec_fetch_sets_all_four_headers():
    src = BASE_PY.read_text(encoding="utf-8")
    # All 4 Sec-Fetch headers must still be set
    assert 'headers["Sec-Fetch-Site"]' in src
    assert 'headers["Sec-Fetch-Mode"] = "navigate"' in src
    assert 'headers["Sec-Fetch-Dest"] = "document"' in src
    assert 'headers["Sec-Fetch-User"] = "?1"' in src


def test_sec_fetch_skips_subresource_requests():
    src = BASE_PY.read_text(encoding="utf-8")
    # Must NOT patch images/css/scripts — they have own Sec-Fetch
    assert 'req.resource_type != "document"' in src
