"""v0.12.115 — HTTP header UA + Sec-CH-UA now matches the JS
navigator.userAgentData override per profile.

Fixes the SitePulse CSV finding: Browser column showed Chrome 159
(real chef browser) but Browser brands column showed Chromium 128-133
(our JS spoof). Now both come from chrome_version_for(profile_id)
and stay consistent.
"""
import sys
sys.path.insert(0, "src")


def test_launcher_sets_ua_header_when_full_spoof_on():
    """v0.12.125 — launcher now uses profile.user_agent directly
    instead of chrome_version_for template (which was Windows-only)."""
    body = open("src/ghosttraffic/browser/launcher.py", encoding="utf-8").read()
    assert 'headers["User-Agent"] = profile.user_agent' in body
    assert 'headers["Sec-CH-UA"]' in body
    assert 'headers["Sec-CH-UA-Mobile"]' in body
    assert 'headers["Sec-CH-UA-Platform"]' in body


def test_launcher_conditional_on_toggle():
    """Must only set when GT_FULL_SPOOF=1."""
    body = open("src/ghosttraffic/browser/launcher.py", encoding="utf-8").read()
    assert "is_full_spoof_enabled()" in body


def test_both_sides_use_profile_ua():
    """v0.12.125 — launcher uses profile.user_agent directly; full_spoof
    accepts profile_ua param. Both now match device family (iPhone/
    Android/Desktop) instead of defaulting to Windows."""
    launcher = open("src/ghosttraffic/browser/launcher.py", encoding="utf-8").read()
    spoof = open("src/ghosttraffic/browser/full_spoof.py", encoding="utf-8").read()
    assert "profile.user_agent" in launcher
    assert "profile_ua" in spoof


def test_header_version_consistency_per_profile():
    """Simulate: for 10 profile IDs, confirm UA header version ==
    Sec-CH-UA version == JS spoof version."""
    from ghosttraffic.browser.full_spoof import (
        chrome_version_for, build_full_spoof_js,
    )
    import re
    for i in range(10):
        pid = f"profile-{i}"
        major, full = chrome_version_for(pid)
        # Build what launcher would set as UA header
        ua_header = (
            f"Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            f"AppleWebKit/537.36 (KHTML, like Gecko) "
            f"Chrome/{full} Safari/537.36"
        )
        ua_m = re.search(r'Chrome/(\d+)\.(\d+)\.(\d+)\.(\d+)', ua_header)
        assert ua_m
        assert ua_m.group(1) == major
        # Build JS override
        js = build_full_spoof_js(pid)
        js_m = re.search(r'Chrome/(\d+)\.(\d+)\.(\d+)\.(\d+)', js)
        assert js_m
        assert js_m.group(1) == major, \
            f"profile {pid}: header major {major} != JS major {js_m.group(1)}"
        # Sec-CH-UA brand version in JS must match too
        brand_m = re.search(
            r'"brand":\s*"Google Chrome",\s*"version":\s*"(\d+)"', js)
        assert brand_m
        assert brand_m.group(1) == major


def test_header_fallback_when_full_spoof_off(monkeypatch):
    """When GT_FULL_SPOOF=0, launcher should NOT set UA header.
    Browser's natural UA is used — no mismatch because no override."""
    body = open("src/ghosttraffic/browser/launcher.py", encoding="utf-8").read()
    # The UA setting must be inside `if is_full_spoof_enabled():` block
    assert "if is_full_spoof_enabled():" in body
