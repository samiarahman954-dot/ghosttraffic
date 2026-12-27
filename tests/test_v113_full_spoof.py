"""v0.12.113 — Per-profile FULL fingerprint spoofing (UA + Sec-CH-UA +
WebGL + fonts + codecs)."""
import sys
sys.path.insert(0, "src")


def test_full_spoof_module_exists():
    from ghosttraffic.browser.full_spoof import (
        chrome_version_for, webgl_pair_for, fonts_for,
        build_full_spoof_js, is_full_spoof_enabled,
    )


def test_chrome_version_deterministic():
    from ghosttraffic.browser.full_spoof import chrome_version_for
    assert chrome_version_for("abc") == chrome_version_for("abc")


def test_chrome_version_diverse():
    from ghosttraffic.browser.full_spoof import chrome_version_for
    versions = {chrome_version_for(f"p{i}")[0] for i in range(100)}
    assert len(versions) >= 3  # Multiple Chrome majors


def test_webgl_pair_realistic():
    from ghosttraffic.browser.full_spoof import webgl_pair_for
    for i in range(50):
        vendor, renderer = webgl_pair_for(f"p{i}")
        # Vendor hint should be in renderer (NVIDIA, Intel, AMD, Apple)
        found = False
        for marker in ("NVIDIA", "Intel", "AMD", "Apple"):
            if marker in vendor and marker in renderer:
                found = True
                break
            # Apple is special — vendor is "Apple Inc." not "Apple ..."
            if vendor == "Apple Inc." and "Apple" in renderer:
                found = True
                break
        assert found, f"Vendor/renderer mismatch: {vendor} / {renderer}"


def test_fonts_for_returns_list():
    from ghosttraffic.browser.full_spoof import fonts_for
    fonts = fonts_for("test-profile")
    assert len(fonts) > 40  # Base + extras
    assert "Arial" in fonts
    assert "Segoe UI" in fonts


def test_fonts_deterministic():
    from ghosttraffic.browser.full_spoof import fonts_for
    assert fonts_for("abc") == fonts_for("abc")


def test_fonts_varies_per_profile():
    from ghosttraffic.browser.full_spoof import fonts_for
    pid1 = fonts_for("profile-1")
    pid2 = fonts_for("profile-2")
    pid3 = fonts_for("profile-3")
    # At least one should differ (extras vary)
    assert pid1 != pid2 or pid2 != pid3


def test_full_spoof_js_valid():
    from ghosttraffic.browser.full_spoof import build_full_spoof_js
    js = build_full_spoof_js("test-profile")
    assert "_spoof_ua" in js
    assert "_spoof_brands" in js
    assert "_spoof_webgl_vendor" in js
    assert "_spoof_fonts" in js
    assert "MediaCapabilities" in js
    # Must be valid JS (balanced braces)
    assert js.count("{") == js.count("}")


def test_ua_sec_ch_ua_version_consistent():
    """UA Chrome version must match Sec-CH-UA brands version."""
    from ghosttraffic.browser.full_spoof import build_full_spoof_js, chrome_version_for
    import re
    pid = "chef-profile-123"
    js = build_full_spoof_js(pid)
    # Extract UA Chrome version from JS (JSON-encoded, bare Chrome/<N>)
    m = re.search(r'Chrome/(\d+)\.\d+', js)
    assert m
    ua_major = m.group(1)
    # Extract first brand version in Sec-CH-UA
    m2 = re.search(r'"brand":\s*"Google Chrome",\s*"version":\s*"(\d+)"', js)
    assert m2
    brand_major = m2.group(1)
    assert ua_major == brand_major, (
        f"UA/Sec-CH-UA version mismatch: UA={ua_major}, brand={brand_major}")


def test_full_spoof_toggle_default_on():
    import os
    os.environ.pop("GT_FULL_SPOOF", None)
    from ghosttraffic.browser.full_spoof import is_full_spoof_enabled
    assert is_full_spoof_enabled()


def test_full_spoof_toggle_respected(monkeypatch):
    monkeypatch.setenv("GT_FULL_SPOOF", "0")
    from ghosttraffic.browser.full_spoof import is_full_spoof_enabled
    assert not is_full_spoof_enabled()
    monkeypatch.setenv("GT_FULL_SPOOF", "false")
    assert not is_full_spoof_enabled()
    monkeypatch.setenv("GT_FULL_SPOOF", "1")
    assert is_full_spoof_enabled()


def test_lean_script_includes_full_spoof_when_on(monkeypatch):
    monkeypatch.setenv("GT_USE_CHROME", "1")
    monkeypatch.setenv("GT_FULL_SPOOF", "1")
    from types import SimpleNamespace
    from enum import Enum

    class DT(Enum):
        desktop = "desktop"

    profile = SimpleNamespace(
        id="chef-test-123",
        timezone="America/New_York",
        device_type=DT.desktop,
        languages=["en-US"],
        os_family=SimpleNamespace(value="windows"),
    )
    fp = SimpleNamespace(
        canvas_noise_r=1, canvas_noise_g=1,
        canvas_noise_b=1, canvas_noise_a=1,
    )
    from ghosttraffic.browser.stealth import _build_lean_init_script
    js = _build_lean_init_script(profile, fp)
    assert "_spoof_ua" in js
    assert "_spoof_webgl_vendor" in js


def test_lean_script_skips_full_spoof_when_off(monkeypatch):
    monkeypatch.setenv("GT_USE_CHROME", "1")
    monkeypatch.setenv("GT_FULL_SPOOF", "0")
    from types import SimpleNamespace
    from enum import Enum

    class DT(Enum):
        desktop = "desktop"

    profile = SimpleNamespace(
        id="chef-test-123",
        timezone="America/New_York",
        device_type=DT.desktop,
        languages=["en-US"],
        os_family=SimpleNamespace(value="windows"),
    )
    fp = SimpleNamespace(
        canvas_noise_r=1, canvas_noise_g=1,
        canvas_noise_b=1, canvas_noise_a=1,
    )
    from ghosttraffic.browser.stealth import _build_lean_init_script
    js = _build_lean_init_script(profile, fp)
    assert "_spoof_ua" not in js


def test_settings_includes_full_spoof():
    from ghosttraffic.api.settings_routes import _KNOWN_KEYS
    assert "GT_FULL_SPOOF" in _KNOWN_KEYS
