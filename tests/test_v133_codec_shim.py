"""v0.12.133 — HTMLVideoElement.canPlayType + MediaSource.isTypeSupported.

Adsterra codec probe uses BOTH:
  - MediaCapabilities.decodingInfo (modern, already hooked)
  - HTMLVideoElement.canPlayType (legacy, used by older fingerprinters)
  - MediaSource.isTypeSupported (streaming, used by HLS/DASH detection)

Chromium headless returns '' or false for HEVC + certain H.264 profiles;
real Chrome returns 'probably' / true. Mismatch = codec-stack bot tell.
"""
import subprocess
import sys
import tempfile
import os

sys.path.insert(0, "src")


def _parse_js(js: str) -> bool:
    with tempfile.NamedTemporaryFile(mode="w", suffix=".js",
                                       delete=False) as f:
        f.write("(function(){\n" + js + "\n})();")
        path = f.name
    try:
        r = subprocess.run(["node", "--check", path],
                             capture_output=True, timeout=10)
        return r.returncode == 0
    finally:
        os.unlink(path)


def test_canplaytype_block_present():
    from ghosttraffic.browser.full_spoof import build_full_spoof_js
    js = build_full_spoof_js("p1", "windows",
                               profile_ua="Mozilla/5.0 (Windows NT 10.0) "
                                           "AppleWebKit/537.36 Chrome/131.0.0.0 "
                                           "Safari/537.36")
    assert "HTMLVideoElement.prototype.canPlayType" in js
    assert "HTMLAudioElement.prototype.canPlayType" in js
    # H.264 and HEVC both covered
    assert "avc1" in js
    assert "hev1" in js or "hvc1" in js


def test_mediasource_block_present():
    from ghosttraffic.browser.full_spoof import build_full_spoof_js
    js = build_full_spoof_js("p1", "windows",
                               profile_ua="Mozilla/5.0 (Windows NT 10.0) "
                                           "AppleWebKit/537.36 Chrome/131.0.0.0 "
                                           "Safari/537.36")
    assert "MediaSource.isTypeSupported" in js


def test_codec_shim_returns_probably_for_h264():
    """Verify the shim's response table has correct Chrome values."""
    from ghosttraffic.browser.full_spoof import build_full_spoof_js
    js = build_full_spoof_js("p1", "android",
                               profile_ua="Mozilla/5.0 (Linux; Android 13) "
                                           "AppleWebKit/537.36 Chrome/131.0.0.0 "
                                           "Mobile Safari/537.36")
    # H.264 baseline should get 'probably'
    assert "'probably'" in js
    # Containers should get 'maybe'
    assert "'maybe'" in js


def test_codec_shim_js_parses_all_platforms():
    """Every platform must produce valid JS with the codec additions."""
    from ghosttraffic.browser.full_spoof import build_full_spoof_js

    for family, ua in [
        ("ios", "Mozilla/5.0 (iPhone; CPU iPhone OS 17_4 like Mac OS X) "
                 "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4 "
                 "Mobile/15E148 Safari/604.1"),
        ("android", "Mozilla/5.0 (Linux; Android 13; Pixel 7) "
                     "AppleWebKit/537.36 Chrome/131.0.0.0 "
                     "Mobile Safari/537.36"),
        ("windows", "Mozilla/5.0 (Windows NT 10.0) "
                     "AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36"),
        ("macos", "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                   "AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36"),
    ]:
        js = build_full_spoof_js(f"t-{family}", family, profile_ua=ua)
        assert _parse_js(js), f"{family} JS invalid"
