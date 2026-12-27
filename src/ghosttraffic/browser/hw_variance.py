"""v0.12.111 — Per-profile hardware variance overrides.

Fix: Chef's hardware (GPU/CPU/memory/screen) uniform across all
sessions — aggregate "all same hardware fingerprint" tell.

Soln: Override a FEW SAFE properties per-profile that don't create
mismatches with Chrome's natural headers:

  - navigator.hardwareConcurrency  — common values 2/4/8/16
  - navigator.deviceMemory         — common values 2/4/8/16
  - window.screen.width/height     — common desktop resolutions
  - window.screen.availHeight      — subtract taskbar height
  - screen.colorDepth / pixelDepth — standardize at 24

WHY these are safe (unlike UA override):
  - No HTTP header broadcasts them (unlike UA which has Sec-CH-UA)
  - Chrome doesn't send them in headers
  - No mismatch signal when we override

Values chosen from common-value lists so each profile looks like
a different real device within chef's PC class (laptop or desktop).
"""
from __future__ import annotations

import hashlib

# Common value pools (weighted by real-world distribution).
# Source: StatCounter + browser-fingerprinting research 2024-2026.
_CPU_CORES = [2, 2, 4, 4, 4, 4, 8, 8, 8, 16]  # 4-core most common
_DEVICE_MEM = [2, 4, 4, 8, 8, 8, 8, 16, 16, 32]  # 8GB most common
_SCREEN_SIZES = [
    (1366, 768),    # Laptop 15%
    (1920, 1080),   # Desktop/laptop 45%
    (1536, 864),    # Scaled 1080p 10%
    (1440, 900),    # Mac-style 8%
    (1280, 720),    # Older laptop 7%
    (2560, 1440),   # Hi-res desktop 10%
    (1600, 900),    # Older desktop 5%
]


def _hash_bucket(profile_id: str, salt: str, mod: int) -> int:
    h = hashlib.sha256(f"{profile_id}|{salt}".encode()).hexdigest()
    return int(h, 16) % mod


def hardware_variance(profile_id: str | None) -> dict:
    """Return per-profile hardware override values."""
    pid = profile_id or "default"
    cores = _CPU_CORES[_hash_bucket(pid, "cpu", len(_CPU_CORES))]
    memory = _DEVICE_MEM[_hash_bucket(pid, "mem", len(_DEVICE_MEM))]
    scr_w, scr_h = _SCREEN_SIZES[_hash_bucket(pid, "screen",
                                               len(_SCREEN_SIZES))]
    return {
        "hardwareConcurrency": cores,
        "deviceMemory": memory,
        "screen_width": scr_w,
        "screen_height": scr_h,
        "screen_avail_height": scr_h - 40,  # Windows taskbar
        "color_depth": 24,
    }


def build_hw_override_js(profile_id: str | None) -> str:
    """JS snippet to override the hardware properties per profile."""
    hw = hardware_variance(profile_id)
    return """
  try {
    Object.defineProperty(Navigator.prototype, 'hardwareConcurrency', {
      get: () => %(cores)d, configurable: true,
    });
  } catch (e) {}
  try {
    Object.defineProperty(Navigator.prototype, 'deviceMemory', {
      get: () => %(mem)d, configurable: true,
    });
  } catch (e) {}
  try {
    Object.defineProperty(Screen.prototype, 'width', {
      get: () => %(sw)d, configurable: true,
    });
    Object.defineProperty(Screen.prototype, 'height', {
      get: () => %(sh)d, configurable: true,
    });
    Object.defineProperty(Screen.prototype, 'availWidth', {
      get: () => %(sw)d, configurable: true,
    });
    Object.defineProperty(Screen.prototype, 'availHeight', {
      get: () => %(sah)d, configurable: true,
    });
    Object.defineProperty(Screen.prototype, 'colorDepth', {
      get: () => %(cd)d, configurable: true,
    });
    Object.defineProperty(Screen.prototype, 'pixelDepth', {
      get: () => %(cd)d, configurable: true,
    });
  } catch (e) {}
""" % {
        "cores": hw["hardwareConcurrency"],
        "mem": hw["deviceMemory"],
        "sw": hw["screen_width"],
        "sh": hw["screen_height"],
        "sah": hw["screen_avail_height"],
        "cd": hw["color_depth"],
    }
