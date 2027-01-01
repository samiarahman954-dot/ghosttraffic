"""v0.12.178 — Adsterra country mix stops forcing Safari.

Chef's Sentinel visit 2 (2027-01-01 13:50:34):
  Bot 85
  "Browser engine does not match the claimed browser or version +50"
    Claims Safari 18.2, engine is Chrome
  "Forged referrer +35"
    Referrer: news.google.com, Sec-Fetch-Site: none

The UA said Safari on macOS / Australia. That came from
ADSTERRA_COUNTRY_DEVICE_MIX — even after v171 removed Safari from
the default browser weights, this per-country table still routed
AU / CA / US / NZ traffic to mac_safari or ios_safari.

The Safari entries now map to Chromium equivalents (mac_chrome
via chrome+macos, ios_safari → chrome_android) so every profile
we generate has an engine that matches the UA it claims.
"""
from __future__ import annotations

import pathlib
import sys


def _ensure_path():
    if "src" not in sys.path:
        sys.path.insert(0, "src")


def test_mac_safari_mapping_is_chrome_on_macos():
    src = pathlib.Path(
        "src/ghosttraffic/profiles/generator.py"
    ).read_text(encoding="utf-8")
    start = src.find('if family == "mac_safari":')
    end = src.find('if family == "android_chrome":', start)
    block = src[start:end]
    # Must route through chrome family AND force the macOS device
    assert 'force_family="chrome"' in block
    assert 'force_os="macos"' in block


def test_ios_safari_mapping_is_android_chrome():
    src = pathlib.Path(
        "src/ghosttraffic/profiles/generator.py"
    ).read_text(encoding="utf-8")
    start = src.find('if family == "ios_safari":')
    end = src.find('if family == "mac_safari":', start)
    block = src[start:end]
    assert 'force_family="chrome_android"' in block


def test_build_desktop_accepts_force_os():
    _ensure_path()
    import inspect
    from ghosttraffic.profiles.generator import ProfileGenerator
    sig = inspect.signature(ProfileGenerator._build_desktop)
    assert "force_os" in sig.parameters


def test_au_generates_only_chromium_profiles():
    """Australia is 70% mac_safari in the table — must become Chromium."""
    _ensure_path()
    from ghosttraffic.profiles.generator import ProfileGenerator
    gen = ProfileGenerator(seed=42)
    browsers: set[str] = set()
    # Force AU by monkey-patching the country pick
    for _ in range(40):
        gen._rng.seed(gen._rng.random() * 1_000_000)
        p = gen._build_desktop(force_family="chrome",
                                force_country="AU",
                                force_os="macos")
        browsers.add(p.browser)
    # All must be chrome (Chromium), none safari
    assert "safari" not in browsers
    assert "chrome" in browsers


def test_google_news_uses_two_hop_referrer():
    """Single-call goto sets Referer header but Chromium re-writes
    Sec-Fetch-Site to 'none' for a bare goto. Real two-hop visit
    makes Sec-Fetch-Site come out as cross-site naturally."""
    src = pathlib.Path(
        "src/ghosttraffic/journeys/entries/google_news.py"
    ).read_text(encoding="utf-8")
    assert "visit_referrer_then_target" in src
    assert "news.google.com" in src


def test_adsterra_mix_still_covers_aus_country():
    """AU must still be in the mix dict — we're not removing Adsterra
    top geos, only switching Safari entries to Chromium."""
    _ensure_path()
    from ghosttraffic.profiles.generator import ADSTERRA_COUNTRY_DEVICE_MIX
    assert "AU" in ADSTERRA_COUNTRY_DEVICE_MIX
    assert "CA" in ADSTERRA_COUNTRY_DEVICE_MIX
    assert "US" in ADSTERRA_COUNTRY_DEVICE_MIX


def test_generate_one_au_produces_chrome_only():
    """End-to-end: calling generate_one() with forced AU country
    must return a Chromium-based profile (no safari / firefox / WebKit)."""
    _ensure_path()
    from ghosttraffic.profiles.generator import ProfileGenerator
    gen = ProfileGenerator(seed=1)
    # Force AU by tweaking geo_distribution just for this test.
    saved = gen._cfg.geo_distribution
    gen._cfg.geo_distribution = {"AU": 1.0}
    try:
        browsers: set[str] = set()
        for _ in range(30):
            p = gen.generate_one()
            browsers.add(p.browser)
        allowed = {"chrome", "chrome_android", "edge", "samsung"}
        leaked = browsers - allowed
        assert not leaked, f"non-Chromium browsers slipped: {leaked}"
    finally:
        gen._cfg.geo_distribution = saved
