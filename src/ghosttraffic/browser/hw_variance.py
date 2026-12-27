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
# Desktop pools
_DESKTOP_CPU = [2, 2, 4, 4, 4, 4, 8, 8, 8, 16]
_DESKTOP_MEM = [2, 4, 4, 8, 8, 8, 8, 16, 16, 32]
_DESKTOP_SCREENS = [
    (1366, 768), (1920, 1080), (1536, 864), (1440, 900),
    (1280, 720), (2560, 1440), (1600, 900),
]

# v0.12.126 — iOS pools (iPhone/iPad realistic values)
#   hardwareConcurrency: 6 on iPhone 13-15 (A15/A16/A17)
#   deviceMemory: Safari caps at 8GB, iPhones report 4 or 8
#   screen sizes: iPhone 12-15 Pro Max point sizes
_IOS_CPU = [6, 6, 6, 6, 6]            # Apple caps thread count
_IOS_MEM = [4, 4, 8, 8, 8]            # 4-8 GB
_IOS_SCREENS = [
    (390, 844),   # iPhone 12/13/14 Pro
    (393, 852),   # iPhone 14/15 Pro
    (430, 932),   # iPhone 14 Pro Max
    (414, 896),   # iPhone 11/XR
    (375, 812),   # iPhone X/11 Pro/12 mini
    (820, 1180),  # iPad Air
]

# Android pools
_ANDROID_CPU = [4, 6, 8, 8, 8, 8]      # Flagships 8, mid-range 4-6
_ANDROID_MEM = [3, 4, 6, 6, 8, 8, 12]  # 4-8 GB typical
_ANDROID_SCREENS = [
    (360, 780), (360, 800), (412, 915), (393, 852),
    (384, 854), (411, 823), (360, 760),
]


def _hash_bucket(profile_id: str, salt: str, mod: int) -> int:
    h = hashlib.sha256(f"{profile_id}|{salt}".encode()).hexdigest()
    return int(h, 16) % mod


def _detect_device(profile_ua: str | None,
                    os_family: str | None) -> str:
    """Return 'ios', 'android', or 'desktop'."""
    if profile_ua:
        if "iPhone" in profile_ua or "iPad" in profile_ua:
            return "ios"
        if "Android" in profile_ua:
            return "android"
    if os_family:
        osf = os_family.lower()
        if osf in ("ios", "iphone", "ipad"):
            return "ios"
        if osf == "android":
            return "android"
    return "desktop"


def hardware_variance(profile_id: str | None,
                        profile_ua: str | None = None,
                        os_family: str | None = None) -> dict:
    """Return per-profile hardware override values matching device family.

    v0.12.126 — now device-aware. iOS profiles get iPhone values,
    Android profiles get Android values, desktop profiles get the
    original Windows/Mac pools. Fixes major mismatch where every
    profile claimed 1920x1080 + 8 cores regardless of real device.
    """
    pid = profile_id or "default"
    device = _detect_device(profile_ua, os_family)

    if device == "ios":
        cores = _IOS_CPU[_hash_bucket(pid, "cpu", len(_IOS_CPU))]
        memory = _IOS_MEM[_hash_bucket(pid, "mem", len(_IOS_MEM))]
        scr_w, scr_h = _IOS_SCREENS[_hash_bucket(pid, "screen",
                                                    len(_IOS_SCREENS))]
        return {
            "hardwareConcurrency": cores,
            "deviceMemory": memory,
            "screen_width": scr_w,
            "screen_height": scr_h,
            "screen_avail_height": scr_h,  # iOS has no taskbar
            "color_depth": 24,
            "device_family": "ios",
        }

    if device == "android":
        cores = _ANDROID_CPU[_hash_bucket(pid, "cpu", len(_ANDROID_CPU))]
        memory = _ANDROID_MEM[_hash_bucket(pid, "mem",
                                              len(_ANDROID_MEM))]
        scr_w, scr_h = _ANDROID_SCREENS[_hash_bucket(pid, "screen",
                                                        len(_ANDROID_SCREENS))]
        return {
            "hardwareConcurrency": cores,
            "deviceMemory": memory,
            "screen_width": scr_w,
            "screen_height": scr_h,
            "screen_avail_height": scr_h - 24,  # status bar
            "color_depth": 24,
            "device_family": "android",
        }

    # Desktop
    cores = _DESKTOP_CPU[_hash_bucket(pid, "cpu", len(_DESKTOP_CPU))]
    memory = _DESKTOP_MEM[_hash_bucket(pid, "mem", len(_DESKTOP_MEM))]
    scr_w, scr_h = _DESKTOP_SCREENS[_hash_bucket(pid, "screen",
                                                    len(_DESKTOP_SCREENS))]
    return {
        "hardwareConcurrency": cores,
        "deviceMemory": memory,
        "screen_width": scr_w,
        "screen_height": scr_h,
        "screen_avail_height": scr_h - 40,  # Windows taskbar
        "color_depth": 24,
        "device_family": "desktop",
    }


def build_hw_override_js(profile_id: str | None,
                           profile_ua: str | None = None,
                           os_family: str | None = None) -> str:
    """JS snippet to override the hardware properties per profile."""
    hw = hardware_variance(profile_id, profile_ua=profile_ua,
                             os_family=os_family)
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
