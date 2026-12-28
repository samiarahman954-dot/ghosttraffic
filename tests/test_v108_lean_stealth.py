"""v0.12.108 — LEAN stealth when using real Chrome binary.

Patchright maintainers specifically recommend: when channel="chrome"
is on, drop custom UA/plugin/viewport/headers overrides. Real Chrome
sends consistent natural fingerprint; our overrides create mismatches
that ad networks catch.
"""
import os
import pathlib
import sys
sys.path.insert(0, "src")


def test_context_options_chrome_mode_sets_ua_v127(monkeypatch):
    """v0.12.127 — Chrome mode now DOES override UA so JS + HTTP agree.

    Previous strategy (v108) said "let Chrome be itself" which only
    works for a single-identity farm. Chef rotates iPhone/Android/
    Desktop profiles on a Windows PC, so Chrome's natural UA
    (Chrome Windows) mismatches every mobile profile. Fix: match
    all surfaces per profile."""
    monkeypatch.setenv("GT_USE_CHROME", "1")
    monkeypatch.setenv("GT_FULL_SPOOF", "1")
    from ghosttraffic.browser.launcher import context_options
    from types import SimpleNamespace
    from enum import Enum

    class DT(Enum):
        desktop = "desktop"
        mobile = "mobile"

    profile = SimpleNamespace(
        device_type=DT.desktop,
        user_agent="Mozilla/5.0 CUSTOM",
        accept_language="en-US",
        languages=["en-US"],
        timezone="America/New_York",
        device_pixel_ratio=1,
        screen_width=1920, screen_height=1080,
        geo_lat=40.7, geo_lng=-74.0,
    )
    opts = context_options(profile, lease=None)
    # v127: UA now set so navigator.userAgent matches HTTP UA
    assert opts.get("user_agent") == "Mozilla/5.0 CUSTOM"
    # v0.12.137: LEAN mode now sets desktop viewport = screen - chrome
    # because CSV showed viewport == screen = instant bot tell.
    assert "viewport" in opts, (
        "v0.12.137: Chrome mode must set desktop viewport minus chrome")
    assert opts["viewport"]["height"] < 1080  # minus chrome bar
    assert opts["viewport"]["height"] >= 400
    assert opts["viewport"]["width"] == 1920
    # Timezone + locale MUST still be set (coherence with proxy)
    assert opts.get("timezone_id") == "America/New_York"
    assert opts.get("locale") == "en-US"


def test_context_options_chromium_mode_full():
    """When GT_USE_CHROME=0, keep full legacy override path.
    Static check only — exercising needs a full Profile mock."""
    body = pathlib.Path(
        "src/ghosttraffic/browser/launcher.py").read_text()
    assert 'raw_uc = _os.environ.get("GT_USE_CHROME"' in body
    assert "chrome_mode = raw_uc not in" in body
    # Legacy path still exists for chromium mode
    assert "FULL mode (Chromium bundled)" in body
    assert '"user_agent": profile.user_agent' in body


def test_lean_init_script_exists():
    body = pathlib.Path(
        "src/ghosttraffic/browser/stealth.py").read_text()
    assert "_build_lean_init_script" in body
    assert "LEAN stealth for real Chrome" in body


def test_lean_init_only_critical_patches(monkeypatch):
    """Lean script generates JS that patches only critical signals.
    When GT_FULL_SPOOF=0, lean mode keeps browser natural fingerprint."""
    monkeypatch.setenv("GT_FULL_SPOOF", "0")  # disable v113 full spoof
    # Build a minimal profile that passes
    from types import SimpleNamespace
    from enum import Enum

    class DT(Enum):
        desktop = "desktop"
        mobile = "mobile"

    class Browser(Enum):
        chrome = "chrome"

    profile = SimpleNamespace(
        timezone="America/New_York",
        device_type=DT.desktop,
        browser=Browser.chrome,
        languages=["en-US"],
        id="test",
        os_family=SimpleNamespace(value="windows"),
    )
    fp = SimpleNamespace(
        canvas_noise_r=1, canvas_noise_g=2, canvas_noise_b=3, canvas_noise_a=4,
        webgl_vendor="Google Inc. (Intel)",
        webgl_renderer="ANGLE (Intel, Intel(R) UHD Graphics)",
    )
    from ghosttraffic.browser.stealth import _build_lean_init_script
    js = _build_lean_init_script(profile, fp)
    # Must touch webdriver
    assert "'webdriver'" in js
    # Must touch markers
    assert "__playwright__" in js
    # Must touch timezone
    assert "Intl.DateTimeFormat" in js
    # Must touch canvas
    assert "getImageData" in js
    # With GT_FULL_SPOOF=0, lean mode skips UA/Sec-CH-UA override
    assert "navigator.plugins" not in js
    assert "chrome.app = " not in js
    assert "navigator.userAgentData" not in js


def test_build_init_script_routes_to_lean_when_chrome():
    body = pathlib.Path(
        "src/ghosttraffic/browser/stealth.py").read_text()
    assert "chrome_mode = raw_uc not in" in body
    assert "return _build_lean_init_script(profile, fp)" in body
