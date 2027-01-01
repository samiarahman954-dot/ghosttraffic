from __future__ import annotations

import hashlib
import struct
from dataclasses import dataclass

from ghosttraffic.db.models import Profile


@dataclass
class Fingerprint:
    canvas_noise_r: int
    canvas_noise_g: int
    canvas_noise_b: int
    canvas_noise_a: int
    webgl_vendor: str
    webgl_renderer: str
    webgl_unmasked_vendor: str
    webgl_unmasked_renderer: str
    audio_noise_amp: float
    rects_noise_px: float
    battery_level: float
    battery_charging: bool
    device_memory_gb: int
    hardware_concurrency: int
    connection_type: str
    connection_downlink: float
    connection_rtt: int
    plugins: list[str]


def _hbytes(seed: int, tag: str, n: int) -> bytes:
    return hashlib.sha256(f"{seed}:{tag}".encode()).digest()[:n]


def _hint(seed: int, tag: str, lo: int, hi: int) -> int:
    b = _hbytes(seed, tag, 4)
    val = struct.unpack("<I", b)[0]
    return lo + (val % (hi - lo + 1))


def _hfloat(seed: int, tag: str, lo: float, hi: float) -> float:
    b = _hbytes(seed, tag, 4)
    val = struct.unpack("<I", b)[0] / 0xFFFFFFFF
    return lo + val * (hi - lo)


def derive(profile: Profile) -> Fingerprint:
    cs, ws, as_, rs = (profile.canvas_seed, profile.webgl_seed,
                       profile.audio_seed, profile.client_rects_seed)

    # v0.12.175 — canvas noise ZEROED. Sentinel 2027-01-01 12:05
    # report still flagged "Picture test is distorted to fake a new
    # device +25" even at 0-1 noise. Sentinel's test renders a known
    # pattern, hashes it, compares against a clean-Chromium reference
    # — any bit-level drift registers. Setting all four channels to 0
    # makes toDataURL return byte-for-byte clean Chromium output, so
    # the test passes. Profile-level diversity now comes from UA + IP
    # + headers + WebGL GPU spoof; canvas is stable across sessions
    # on chef's single-GPU machine (fingerprintable but not flaggable).
    c_r = 0
    c_g = 0
    c_b = 0
    c_a = 0

    # WebGL VENDOR/RENDERER as real browsers expose them:
    # Chromium family (incl. Edge, Samsung Internet): VENDOR="WebKit", RENDERER="WebKit WebGL"
    # Safari (mac + iOS):                              VENDOR="WebKit", RENDERER="WebKit WebGL"
    # Firefox: VENDOR="Mozilla", RENDERER="Mozilla"
    # The UNMASKED_VENDOR_WEBGL / UNMASKED_RENDERER_WEBGL pair carries the real
    # GPU identity, and that's what the profile's gpu_vendor/gpu_renderer encode.
    br = profile.browser.value
    if br == "firefox":
        webgl_vendor = "Mozilla"
        webgl_renderer = "Mozilla"
    else:
        webgl_vendor = "WebKit"
        webgl_renderer = "WebKit WebGL"

    audio_amp = _hfloat(as_, "amp", 1e-8, 5e-7)
    rects_px = _hfloat(rs, "px", 0.02, 0.08)

    is_mobile = profile.device_type.value == "mobile"
    level = _hfloat(as_, "bat", 0.35, 0.95)
    charging = _hint(as_, "chg", 0, 100) < (30 if is_mobile else 70)

    if is_mobile:
        conn_type = "4g"
        downlink = round(_hfloat(as_, "dl", 2.5, 20.0), 1)
        rtt = _hint(as_, "rtt", 50, 180)
    else:
        conn_type = "4g"
        downlink = round(_hfloat(as_, "dl", 5.0, 100.0), 1)
        rtt = _hint(as_, "rtt", 20, 80)

    plugins: list[str] = []
    if not is_mobile and not br.startswith("safari") and br != "firefox":
        plugins = [
            "PDF Viewer", "Chrome PDF Viewer", "Chromium PDF Viewer",
            "Microsoft Edge PDF Viewer", "WebKit built-in PDF",
        ]

    return Fingerprint(
        canvas_noise_r=c_r, canvas_noise_g=c_g, canvas_noise_b=c_b, canvas_noise_a=c_a,
        webgl_vendor=webgl_vendor, webgl_renderer=webgl_renderer,
        webgl_unmasked_vendor=profile.gpu_vendor,
        webgl_unmasked_renderer=profile.gpu_renderer,
        audio_noise_amp=audio_amp, rects_noise_px=rects_px,
        battery_level=round(level, 2), battery_charging=charging,
        device_memory_gb=profile.device_memory_gb,
        hardware_concurrency=profile.cpu_cores,
        connection_type=conn_type, connection_downlink=downlink, connection_rtt=rtt,
        plugins=plugins,
    )
