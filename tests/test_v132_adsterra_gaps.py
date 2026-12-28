"""v0.12.132 — 5 Adsterra red flag gaps closed.

Deep research round 32 identified these:
  1. WebGL MAX_TEXTURE_SIZE / MAX_VIEWPORT_DIMS / MAX_COLOR_ATTACHMENTS
     — SwiftShader (headless fallback) returns 8192, real GPUs 16384+
  2. TouchEvent constructor on mobile — missing = instant tell
  3. PointerEvent.pointerType default — bot sends 'mouse' on mobile UA
  4. navigator.usb on desktop Chrome — missing = tell
  5. navigator.share on mobile Chrome 89+ — missing = tell
"""
import re
import sys
sys.path.insert(0, "src")


def test_webgl_caps_present_desktop():
    from ghosttraffic.browser.full_spoof import build_full_spoof_js
    js = build_full_spoof_js("p1", "windows",
                               profile_ua="Mozilla/5.0 (Windows NT 10.0) "
                                           "AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36")
    # Desktop should spoof large values
    assert "MAX_TEXTURE_SIZE" in js
    assert "32768" in js, "Desktop MAX_TEXTURE_SIZE should be 32768"


def test_webgl_caps_present_ios():
    from ghosttraffic.browser.full_spoof import build_full_spoof_js
    js = build_full_spoof_js("p1", "ios",
                               profile_ua="Mozilla/5.0 (iPhone; CPU iPhone OS 17_4) "
                                           "AppleWebKit/605.1.15 Version/17.4 "
                                           "Mobile/15E148 Safari/604.1")
    # iOS should spoof medium values (16384)
    assert "16384" in js
    # Should still have cube map etc
    assert "MAX_CUBE_MAP_TEXTURE_SIZE" in js


def test_touchevent_on_mobile():
    from ghosttraffic.browser.full_spoof import build_full_spoof_js
    js = build_full_spoof_js("p1", "android",
                               profile_ua="Mozilla/5.0 (Linux; Android 13; Pixel 7) "
                                           "AppleWebKit/537.36 Chrome/131.0.0.0 "
                                           "Mobile Safari/537.36")
    assert "TouchEvent" in js
    assert "ontouchstart" in js


def test_no_touchevent_spoof_on_desktop():
    """Desktop block should not inject TouchEvent — real desktop
    Chrome on non-touch screens doesn't have ontouchstart."""
    from ghosttraffic.browser.full_spoof import build_full_spoof_js
    js = build_full_spoof_js("p1", "windows",
                               profile_ua="Mozilla/5.0 (Windows NT 10.0) "
                                           "AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36")
    # The TouchEvent block exists but is guarded by is_mobile check
    # so it won't execute. Verify the guard is present.
    m = re.search(r"if \(([^)]+)\)[\s\S]*?window\.TouchEvent", js)
    assert m, "TouchEvent block must be guarded"


def test_pointerevent_on_mobile():
    from ghosttraffic.browser.full_spoof import build_full_spoof_js
    js = build_full_spoof_js("p1", "android",
                               profile_ua="Mozilla/5.0 (Linux; Android 13) "
                                           "AppleWebKit/537.36 Chrome/131.0.0.0 "
                                           "Mobile Safari/537.36")
    assert "PointerEvent" in js
    assert "pointerType" in js
    assert "'touch'" in js


def test_navigator_usb_desktop():
    from ghosttraffic.browser.full_spoof import build_full_spoof_js
    js = build_full_spoof_js("p1", "windows",
                               profile_ua="Mozilla/5.0 (Windows NT 10.0) "
                                           "AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36")
    assert "navigator.usb" in js or "'usb'" in js


def test_navigator_share_mobile():
    from ghosttraffic.browser.full_spoof import build_full_spoof_js
    js = build_full_spoof_js("p1", "android",
                               profile_ua="Mozilla/5.0 (Linux; Android 13) "
                                           "AppleWebKit/537.36 Chrome/131.0.0.0 "
                                           "Mobile Safari/537.36")
    assert "navigator.share" in js or "'share'" in js
    assert "canShare" in js


def test_js_still_parses_node():
    """Every platform must produce valid JS."""
    import subprocess, tempfile, os
    from ghosttraffic.browser.full_spoof import build_full_spoof_js

    for family, ua in [
        ("ios", "Mozilla/5.0 (iPhone; CPU iPhone OS 17_4 like Mac OS X) "
                 "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4 "
                 "Mobile/15E148 Safari/604.1"),
        ("android", "Mozilla/5.0 (Linux; Android 13; Pixel 7) "
                     "AppleWebKit/537.36 (KHTML, like Gecko) "
                     "Chrome/131.0.0.0 Mobile Safari/537.36"),
        ("windows", "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                     "AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36"),
        ("macos", "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                   "AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36"),
    ]:
        js = build_full_spoof_js(f"t-{family}", family, profile_ua=ua)
        with tempfile.NamedTemporaryFile(
                mode="w", suffix=".js", delete=False
        ) as f:
            f.write("(function(){\n" + js + "\n})();")
            tmp_path = f.name
        try:
            r = subprocess.run(
                ["node", "--check", tmp_path],
                capture_output=True, timeout=10,
            )
            assert r.returncode == 0, (
                f"{family} JS invalid: {r.stderr.decode()[:300]}"
            )
        finally:
            os.unlink(tmp_path)
