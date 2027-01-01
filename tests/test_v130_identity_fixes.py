"""v0.12.130 — identity mismatch fixes from chef's SitePulse CSV.

Chef's 2026-12-27 CSV caught three real bot-tell mismatches:

1. iOS Safari profiles reported navigator.userAgentData with
   Chromium 133 brands. Real iOS Safari has userAgentData=undefined.
2. iPhone UA said "iOS 18.1" with "Safari 17.0" — iOS 18 ships
   Safari 18, mismatch is an instant tell.
3. Android profile had screen 360×780 but viewport 412×915 — physically
   impossible (screen can't be smaller than viewport). hw_variance was
   overriding screen from its own pool, ignoring profile's real device.

All three fixed in v0.12.130.
"""
import pathlib
import subprocess
import tempfile


def test_ios_safari_profile_userAgentData_undefined():
    """build_full_spoof_js must mark iOS profiles as is_safari=true so
    the JS branch deletes userAgentData instead of setting Chromium brands."""
    import sys
    sys.path.insert(0, "src")
    from ghosttraffic.browser.full_spoof import build_full_spoof_js

    ios_ua = ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) "
              "AppleWebKit/605.1.15 (KHTML, like Gecko) "
              "Version/18.1 Mobile/15E148 Safari/605.1.15")
    js = build_full_spoof_js("test-ios", "ios", profile_ua=ios_ua)

    # Must branch to the Safari deletion code
    assert "if (true)" in js, (
        "iOS profile must set is_safari=true in emitted JS"
    )
    assert "delete navigator.userAgentData" in js, (
        "iOS branch must delete navigator.userAgentData"
    )


def test_android_chrome_profile_userAgentData_present():
    """Android Chrome must still set userAgentData (it DOES have it)."""
    import sys
    sys.path.insert(0, "src")
    from ghosttraffic.browser.full_spoof import build_full_spoof_js

    android_ua = ("Mozilla/5.0 (Linux; Android 13; Pixel 7) "
                  "AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/130.0.6723.102 Mobile Safari/537.36")
    js = build_full_spoof_js("test-android", "android", profile_ua=android_ua)

    assert "if (false)" in js, (
        "Android profile must set is_safari=false"
    )
    # Non-Safari branch sets userAgentData (v159 uses __gt_native_getter)
    assert "__gt_native_getter(Navigator.prototype, 'userAgentData'" in js


def test_ios_version_matches_safari_version():
    """iOS version and Safari version must match per real-world mapping.

    iOS 17.0 → Safari 17.0, iOS 17.4 → Safari 17.4, iOS 18.1 → Safari 18.1.
    No cross-version pairs.
    """
    import sys
    sys.path.insert(0, "src")
    from ghosttraffic.profiles.generator import ProfileGenerator
    from ghosttraffic.profiles.datasets.user_agents import SAFARI_IOS_VERSIONS

    gen = ProfileGenerator()
    sample = gen.generate_many(300)

    valid_pairs = {v for v, _ in SAFARI_IOS_VERSIONS}

    for bp in sample:
        osf = (bp.os_family.value if hasattr(bp.os_family, "value")
               else bp.os_family)
        if osf != "ios":
            continue
        ua = bp.user_agent
        if "iPhone" not in ua:
            continue
        # Extract iOS version from UA (e.g., "iPhone OS 17_4" or "18_1")
        import re
        ios_m = re.search(r"iPhone OS (\d+_\d+)", ua)
        safari_m = re.search(r"Version/(\d+\.\d+)", ua)
        if not ios_m or not safari_m:
            continue
        ios_v = ios_m.group(1).replace("_", ".")
        safari_v = safari_m.group(1)

        if ios_v in valid_pairs:
            # If iOS version is in our mapping, Safari must match it
            assert safari_v == ios_v, (
                f"iOS {ios_v} paired with Safari {safari_v} — "
                f"must match"
            )


def test_hw_variance_no_longer_overrides_screen():
    """hw_variance must not override screen.width/height — those come
    from Playwright viewport + stealth.py using profile.screen_width.

    If hw_variance sets screen to its own pool values, chef gets
    screen 360 vs viewport 412 mismatch (caught 2026-12-27).
    """
    import sys
    sys.path.insert(0, "src")
    from ghosttraffic.browser.hw_variance import build_hw_override_js

    js = build_hw_override_js(
        "test-id",
        profile_ua="Mozilla/5.0 (Linux; Android 13; GB17L) Chrome/130",
        os_family="android",
    )
    # Must NOT override screen
    assert "Screen.prototype, 'width'" not in js, (
        "hw_variance must not set screen.width — causes viewport mismatch"
    )
    assert "Screen.prototype, 'height'" not in js
    # Must still override hardwareConcurrency + deviceMemory
    assert "hardwareConcurrency" in js
    assert "deviceMemory" in js


def test_hw_override_js_parses_with_node():
    """Sanity check — emitted JS must still be valid."""
    import sys
    sys.path.insert(0, "src")
    from ghosttraffic.browser.hw_variance import build_hw_override_js

    try:
        subprocess.run(["node", "--version"], capture_output=True, timeout=5)
    except Exception:
        return  # node unavailable — skip

    js = build_hw_override_js("test", os_family="ios")
    with tempfile.NamedTemporaryFile(mode="w", suffix=".js",
                                       delete=False) as f:
        f.write("(function(){\n" + js + "\n})();")
        result = subprocess.run(
            ["node", "--check", f.name],
            capture_output=True, timeout=10,
        )
    assert result.returncode == 0, (
        f"hw_variance JS syntax error: {result.stderr.decode()[:200]}"
    )
