"""Regression: broad fingerprint leak surfaces (v0.12.30).

End-to-end audit uncovered 4 categories of leaks that would betray
non-Chromium profiles to any fingerprint detector:

1. navigator.vendor hardcoded to "Google Inc." for all browsers
2. navigator.platform tied to Chromium's host OS, not profile OS
3. navigator.productSub wrong for Firefox profiles ("20030107")
4. window.chrome + navigator.connection present on Safari/Firefox

Each of these is a trivial check for bot detection JavaScript:
if (/Safari/.test(ua) && 'chrome' in window) flag();
"""
from __future__ import annotations

from ghosttraffic.browser.stealth import _STEALTH_TEMPLATE


def test_vendor_override_covers_safari_firefox():
    src = _STEALTH_TEMPLATE
    assert "'Apple Computer, Inc.'" in src, "Safari vendor missing"
    assert "if (br === 'firefox')" in src, "Firefox vendor missing"
    assert "productSub = '20100101'" in src, "Firefox productSub missing"


def test_platform_override_per_os():
    src = _STEALTH_TEMPLATE
    assert "'iPhone'" in src, "iOS platform missing"
    assert "'Linux armv8l'" in src, "Android platform missing"
    assert "'MacIntel'" in src, "macOS platform missing"
    assert "'Win32'" in src, "Windows platform missing"


def test_window_chrome_deleted_for_non_chromium():
    src = _STEALTH_TEMPLATE
    # The guard clause + removal pattern.
    assert ("if (br0 === 'safari' || br0 === 'safari_ios' || br0 === 'firefox')"
            in src)
    assert "delete window.chrome" in src
    assert "delete Navigator.prototype.connection" in src


def test_profile_json_exposes_os_and_device(monkeypatch):
    # Legacy full stealth test — force Chromium mode so build_init_script
    # returns the full script with os_family in the profile JSON block
    monkeypatch.setenv("GT_USE_CHROME", "0")
    """The JS guards need PROFILE.os_family + PROFILE.device_type."""
    import json
    from types import SimpleNamespace
    from ghosttraffic.browser.stealth import build_init_script
    from ghosttraffic.browser.fingerprint import Fingerprint

    # Build a minimal Profile stand-in that build_init_script walks.
    prof = SimpleNamespace(
        languages=["en-US"], timezone="America/New_York",
        touch_points=0,
        browser=SimpleNamespace(value="safari_ios"),
        os_family=SimpleNamespace(value="ios"),
        device_type=SimpleNamespace(value="mobile"),
        screen_width=390, screen_height=844,
        fonts=[],
        browser_version="17.0",
    )
    fp = Fingerprint(
        canvas_noise_r=0, canvas_noise_g=0, canvas_noise_b=0, canvas_noise_a=0,
        webgl_vendor="Apple Inc.", webgl_renderer="Apple GPU",
        webgl_unmasked_vendor="Apple Inc.", webgl_unmasked_renderer="Apple GPU",
        audio_noise_amp=0.0, rects_noise_px=0.0,
        battery_level=0.9, battery_charging=True,
        device_memory_gb=4, hardware_concurrency=6,
        connection_type="4g", connection_downlink=10.0, connection_rtt=50,
        plugins=[],
    )
    out = build_init_script(prof, fp)
    assert '"os_family": "ios"' in out
    assert '"device_type": "mobile"' in out
    assert '"browser": "safari_ios"' in out
