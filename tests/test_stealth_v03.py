from __future__ import annotations

from types import SimpleNamespace

from ghosttraffic.browser.fingerprint import derive
from ghosttraffic.browser.stealth import (
    _battery_api_expected,
    _build_ua_data,
    client_hints_headers,
    build_init_script,
)


def _p(**kw):
    base = dict(
        id="abc-123",
        browser=SimpleNamespace(value="chrome"),
        browser_version="130.0.0.0",
        device_type=SimpleNamespace(value="desktop"),
        os_family=SimpleNamespace(value="windows"),
        os_version="10.0",
        device_model="Generic",
        canvas_seed=12345, webgl_seed=67890, audio_seed=42,
        client_rects_seed=99, gpu_vendor="Google Inc. (NVIDIA)",
        gpu_renderer="ANGLE (NVIDIA, NVIDIA GeForce RTX 3060, D3D11)",
        device_memory_gb=16, cpu_cores=8,
        screen_width=1920, screen_height=1080,
        languages=["en-US", "en"], timezone="America/New_York",
        touch_points=0, fonts=["Arial", "Segoe UI"],
        geo_country="US", geo_city="New York",
    )
    base.update(kw)
    return SimpleNamespace(**base)


def test_battery_expected_matrix():
    assert _battery_api_expected("chrome", "99.0.0.0") is True
    assert _battery_api_expected("chrome", "103.0.0.0") is False
    assert _battery_api_expected("chrome", "131.0.0.0") is False
    assert _battery_api_expected("safari", "17.0") is False
    assert _battery_api_expected("firefox", "132.0") is False


def test_client_hints_chromium_full():
    p = _p()
    h = client_hints_headers(p)
    assert "Sec-CH-UA" in h
    assert h["Sec-CH-UA-Mobile"] == "?0"
    assert h["Sec-CH-UA-Platform"] == '"Windows"'
    assert "Chromium" in h["Sec-CH-UA"]
    assert "Sec-CH-UA-Full-Version-List" in h


def test_client_hints_safari_empty():
    p = _p(browser=SimpleNamespace(value="safari"))
    assert client_hints_headers(p) == {}


def test_client_hints_mobile_flag_and_model():
    p = _p(
        browser=SimpleNamespace(value="chrome_android"),
        device_type=SimpleNamespace(value="mobile"),
        os_family=SimpleNamespace(value="android"),
        device_model="Pixel 8",
        touch_points=5,
    )
    h = client_hints_headers(p)
    assert h["Sec-CH-UA-Mobile"] == "?1"
    assert h["Sec-CH-UA-Platform"] == '"Android"'
    assert h.get("Sec-CH-UA-Model") == '"Pixel 8"'


def test_ua_data_edge_brand_order():
    p = _p(browser=SimpleNamespace(value="edge"), browser_version="131.0.2903.51")
    data = _build_ua_data(p)
    brands = [b["brand"] for b in data["brands"]]
    assert "Microsoft Edge" in brands
    assert "Chromium" in brands


def test_init_script_has_webrtc_and_ch_blocks(monkeypatch):
    # Legacy full stealth test — force Chromium mode so build_init_script
    # emits the WebRTC + client hint patches (lean mode skips them
    # since real Chrome handles them natively)
    monkeypatch.setenv("GT_USE_CHROME", "0")
    p = _p()
    fp = derive(p)
    js = build_init_script(p, fp)
    assert "RTCPeerConnection" in js
    assert "userAgentData" in js
    assert "navigator.getBattery" in js
    assert "speechSynthesis" in js
    assert "MediaRecorder" in js
    assert "document.fonts" in js
    assert "disable_non_proxied_udp" not in js  # that's a flag, not JS
    # Battery shim conditional should resolve to `true` for Chrome 99
    p99 = _p(browser_version="99.0.0.0")
    js99 = build_init_script(p99, derive(p99))
    assert '"battery_expected": true' in js99
    # And `false` for modern Chrome
    assert '"battery_expected": false' in js
