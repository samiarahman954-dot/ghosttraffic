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
# v0.12.131 — cap at 8. W3C Device Memory spec (and every real
# Chrome/Edge/Firefox) returns the capped buckets 0.25/0.5/1/2/4/8.
# navigator.deviceMemory of 16 or 32 is impossible via spec and an
# instant fingerprint tell; real desktops with 32 GB RAM still return 8.
# Keep diversity across 2/4/8 — all valid spec buckets.
_DESKTOP_MEM = [2, 4, 4, 4, 8, 8, 8, 8, 8, 8]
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
# v0.12.131 — Android deviceMemory spec-caps at 8 too. Galaxy S23 Ultra
# with 12 GB still returns deviceMemory=8 on real Chrome Android.
_ANDROID_MEM = [3, 4, 4, 6, 6, 8, 8, 8]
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
    """JS snippet to override the hardware properties per profile.

    v0.12.130: screen.* overrides REMOVED. Chef's SitePulse CSV caught
    screen 360×780 vs viewport 412×915 mismatch — hw_variance was
    picking screen size from its OWN pool, ignoring profile's actual
    device. Playwright viewport + stealth.py already set screen.* from
    profile.screen_width (the real device size). hw_variance now only
    overrides CPU + memory which have no equivalent in Playwright.
    """
    hw = hardware_variance(profile_id, profile_ua=profile_ua,
                             os_family=os_family)
    # v0.12.159 — use __gt_native_getter so Function.prototype.toString
    # returns "function get X() { [native code] }" (matches real Chrome).
    # Arrow form `get: () => N` leaked "() => %(cores)d" via toString
    # → Traffic Sentinel "Browser properties were tampered with +45".
    return """
  try {
    window.__gt_native_getter(Navigator.prototype, 'hardwareConcurrency',
      function() { return %(cores)d; });
  } catch (e) {}
  try {
    window.__gt_native_getter(Navigator.prototype, 'deviceMemory',
      function() { return %(mem)d; });
  } catch (e) {}
""" % {
        "cores": hw["hardwareConcurrency"],
        "mem": hw["deviceMemory"],
    }
