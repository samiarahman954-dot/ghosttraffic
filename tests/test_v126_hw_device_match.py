"""v0.12.126 — Hardware + WebGL now device-aware.

Chef's CSV showed every mobile profile reporting 1920x1080 screen
and 8-16 cores. Real iPhone = 390x844, 6 cores, Apple GPU.

Fix:
- hw_variance.hardware_variance() accepts profile_ua + os_family
  and returns iPhone/Android/Desktop pools accordingly
- webgl_pair_for() accepts profile_ua and returns Apple GPU for iOS,
  Mali/Adreno for Android, Direct3D11 for Desktop
- stealth.py passes profile.user_agent + os_family through
"""
import sys
sys.path.insert(0, "src")


def test_hw_variance_ios_profile():
    from ghosttraffic.browser.hw_variance import hardware_variance
    iphone_ua = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) "
                 "Safari/604.1")
    hw = hardware_variance("test-pid-1", profile_ua=iphone_ua)
    assert hw["device_family"] == "ios"
    # iPhone screen widths: 375-430
    assert 370 <= hw["screen_width"] <= 820
    assert hw["screen_height"] <= 1200
    # iPhone cores: 6
    assert hw["hardwareConcurrency"] == 6
    # iPhone memory: 4-8 GB
    assert hw["deviceMemory"] in (4, 8)


def test_hw_variance_android_profile():
    from ghosttraffic.browser.hw_variance import hardware_variance
    android_ua = ("Mozilla/5.0 (Linux; Android 14) Chrome/128 "
                  "Mobile Safari/537.36")
    hw = hardware_variance("test-pid-2", profile_ua=android_ua)
    assert hw["device_family"] == "android"
    # Android screens: 360-412 width
    assert 350 <= hw["screen_width"] <= 500
    # Android cores: 4-8
    assert hw["hardwareConcurrency"] in (4, 6, 8)
    # Android memory: 3-12 GB
    assert hw["deviceMemory"] in (3, 4, 6, 8, 12)


def test_hw_variance_desktop_profile():
    from ghosttraffic.browser.hw_variance import hardware_variance
    windows_ua = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                  "Chrome/128.0.6613.138 Safari/537.36")
    hw = hardware_variance("test-pid-3", profile_ua=windows_ua)
    assert hw["device_family"] == "desktop"
    # Desktop screens
    assert hw["screen_width"] >= 1280
    assert hw["hardwareConcurrency"] in (2, 4, 8, 16)


def test_hw_variance_backward_compat():
    """Old callers without profile_ua get desktop values (safe default)."""
    from ghosttraffic.browser.hw_variance import hardware_variance
    hw = hardware_variance("test-pid-4")
    assert hw["device_family"] == "desktop"


def test_webgl_ios_returns_apple_gpu():
    from ghosttraffic.browser.full_spoof import webgl_pair_for
    iphone_ua = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5) Safari/604.1"
    vendor, renderer = webgl_pair_for("pid-i", profile_ua=iphone_ua)
    assert vendor == "Apple Inc."
    assert "Apple" in renderer


def test_webgl_android_returns_mobile_gpu():
    from ghosttraffic.browser.full_spoof import webgl_pair_for
    android_ua = "Mozilla/5.0 (Linux; Android 14) Chrome/128 Mobile Safari/537.36"
    vendor, renderer = webgl_pair_for("pid-a", profile_ua=android_ua)
    assert vendor in ("Qualcomm", "ARM", "Imagination Technologies")
    assert any(g in renderer for g in ("Adreno", "Mali", "PowerVR"))


def test_webgl_desktop_returns_direct3d():
    from ghosttraffic.browser.full_spoof import webgl_pair_for
    windows_ua = "Mozilla/5.0 (Windows NT 10.0) Chrome/128 Safari/537.36"
    vendor, renderer = webgl_pair_for("pid-w", profile_ua=windows_ua)
    # Desktop pool includes Google Inc. (Intel/NVIDIA/AMD) or Apple
    assert "Apple" in vendor or "Google Inc" in vendor


def test_build_hw_override_js_accepts_profile_ua():
    import inspect
    from ghosttraffic.browser.hw_variance import build_hw_override_js
    sig = inspect.signature(build_hw_override_js)
    assert "profile_ua" in sig.parameters
    assert "os_family" in sig.parameters


def test_stealth_passes_profile_ua_to_hw():
    body = open("src/ghosttraffic/browser/stealth.py",
                encoding="utf-8").read()
    # v0.12.126 wiring
    assert "profile_ua=getattr(profile, \"user_agent\", None)" in body or \
        'profile_ua=getattr(profile, "user_agent"' in body
    # Called at hw site specifically
    assert "build_hw_override_js(" in body


def test_ios_screen_matches_sitepulse_values():
    """iOS profiles should report screen widths that match SitePulse CSV
    expectations: 390, 393, 430 (not 1920/1366)."""
    from ghosttraffic.browser.hw_variance import hardware_variance
    iphone_ua = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5) Safari/604.1"
    widths = set()
    for i in range(100):
        hw = hardware_variance(f"profile-{i}", profile_ua=iphone_ua)
        widths.add(hw["screen_width"])
    # Should see mobile-typical widths, no 1920 or 1366
    assert all(w < 1200 for w in widths)
    assert 1920 not in widths
    assert 1366 not in widths
