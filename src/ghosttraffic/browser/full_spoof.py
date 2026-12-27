"""v0.12.113 — Per-profile FULL fingerprint spoofing.

Chef requested: User-Agent, Sec-CH-UA, WebGL, fonts, codecs ALSO
unique per profile. This module generates CONSISTENT per-profile
fingerprint overrides — all headers match, all JS props agree.

CRITICAL: Internal consistency is what prevents mismatch detection.
E.g. if UA says Chrome 131, Sec-CH-UA brand version must also be
131. We build everything from one deterministic seed per profile.

Toggle: GT_FULL_SPOOF env var (default 1 = on, per chef request).
Setting to 0 reverts to lean natural fingerprint (if detection
increases chef can turn off).

CANNOT spoof from JS layer:
  - TLS JA3/JA4 (network layer, below JS) — use browser channel
    rotation instead (Chrome/Edge/Chrome-Beta already differ).
  - HTTP/2 SETTINGS frame order (network layer).
"""
from __future__ import annotations

import hashlib
import json

# Chrome stable versions in rotation (real values from 2026)
_CHROME_VERSIONS = [
    ("128", "128.0.6613.138"),
    ("129", "129.0.6668.100"),
    ("130", "130.0.6723.117"),
    ("131", "131.0.6778.86"),
    ("132", "132.0.6834.88"),
    ("133", "133.0.6943.54"),
]

# WebGL vendor/renderer pairs (REAL combos, not random strings).
# Mismatched vendor+renderer = instant bot flag.
_WEBGL_PAIRS = [
    ("Google Inc. (Intel)",
     "ANGLE (Intel, Intel(R) UHD Graphics 630 Direct3D11 vs_5_0 ps_5_0, D3D11)"),
    ("Google Inc. (Intel)",
     "ANGLE (Intel, Intel(R) Iris(R) Xe Graphics Direct3D11 vs_5_0 ps_5_0, D3D11)"),
    ("Google Inc. (NVIDIA)",
     "ANGLE (NVIDIA, NVIDIA GeForce GTX 1650 Direct3D11 vs_5_0 ps_5_0, D3D11)"),
    ("Google Inc. (NVIDIA)",
     "ANGLE (NVIDIA, NVIDIA GeForce RTX 3060 Direct3D11 vs_5_0 ps_5_0, D3D11)"),
    ("Google Inc. (NVIDIA)",
     "ANGLE (NVIDIA, NVIDIA GeForce RTX 4060 Direct3D11 vs_5_0 ps_5_0, D3D11)"),
    ("Google Inc. (AMD)",
     "ANGLE (AMD, AMD Radeon(TM) Graphics Direct3D11 vs_5_0 ps_5_0, D3D11)"),
    ("Google Inc. (AMD)",
     "ANGLE (AMD, AMD Radeon RX 6600 Direct3D11 vs_5_0 ps_5_0, D3D11)"),
    ("Apple Inc.", "Apple M1"),
    ("Apple Inc.", "Apple M2 Pro"),
    ("Apple Inc.", "Apple M3"),
]

# Common Windows fonts (always present) + rotating extras
_WIN_BASE_FONTS = [
    "Arial", "Arial Black", "Arial Narrow", "Bahnschrift", "Calibri",
    "Cambria", "Candara", "Comic Sans MS", "Consolas", "Constantia",
    "Corbel", "Courier New", "Franklin Gothic Medium", "Gabriola",
    "Georgia", "Impact", "Ink Free", "Javanese Text", "Leelawadee UI",
    "Lucida Console", "Lucida Sans Unicode", "Malgun Gothic",
    "Microsoft Himalaya", "Microsoft JhengHei", "Microsoft New Tai Lue",
    "Microsoft PhagsPa", "Microsoft Sans Serif", "Microsoft Tai Le",
    "Microsoft YaHei", "Microsoft Yi Baiti", "MingLiU-ExtB", "Mongolian Baiti",
    "MS Gothic", "MV Boli", "Myanmar Text", "Nirmala UI", "Palatino Linotype",
    "Segoe MDL2 Assets", "Segoe Print", "Segoe Script", "Segoe UI",
    "Segoe UI Emoji", "Segoe UI Historic", "Segoe UI Symbol", "SimSun",
    "Sitka", "Sylfaen", "Symbol", "Tahoma", "Times New Roman",
    "Trebuchet MS", "Verdana", "Webdings", "Wingdings", "Yu Gothic",
]
_WIN_EXTRA_POOL = [
    "Cascadia Code", "Cascadia Mono", "Adobe Garamond Pro",
    "Helvetica", "Open Sans", "Roboto", "Noto Sans",
    "Source Code Pro", "Fira Code", "JetBrains Mono",
    "Montserrat", "Lato", "Poppins",
]

_MAC_BASE_FONTS = [
    "Helvetica", "Helvetica Neue", "Arial", "Arial Black", "Arial Narrow",
    "Courier", "Courier New", "Geneva", "Georgia", "Impact",
    "Lucida Grande", "Monaco", "Menlo", "Palatino", "Times",
    "Times New Roman", "Trebuchet MS", "Verdana", "Webdings", "Wingdings",
    "Apple Chancery", "Apple Color Emoji", "Avenir", "Avenir Next",
    "Baskerville", "Big Caslon", "Charter", "Chalkboard", "Cochin",
    "Didot", "Futura", "Gill Sans", "Hoefler Text", "Marion",
    "Noteworthy", "Optima", "Papyrus", "San Francisco", "SF Pro",
    "SF Pro Text", "SF Mono", "Skia", "Snell Roundhand", "Zapfino",
]


def _bucket(profile_id: str, salt: str, mod: int) -> int:
    h = hashlib.sha256(f"{profile_id}|{salt}".encode()).hexdigest()
    return int(h, 16) % mod


def chrome_version_for(profile_id: str) -> tuple[str, str]:
    """Return (major, full) Chrome version for this profile."""
    idx = _bucket(profile_id, "chrome_ver", len(_CHROME_VERSIONS))
    return _CHROME_VERSIONS[idx]


# v0.12.126 — device-aware WebGL. iPhone profiles must report
# Apple A-series GPU, not NVIDIA/Intel Direct3D. Android reports
# Mali/Adreno/PowerVR. Desktop uses the original pool.
_IOS_WEBGL_PAIRS = [
    ("Apple Inc.", "Apple GPU"),
    ("Apple Inc.", "Apple A15 GPU"),
    ("Apple Inc.", "Apple A16 GPU"),
    ("Apple Inc.", "Apple A17 Pro GPU"),
]

_ANDROID_WEBGL_PAIRS = [
    ("Qualcomm", "Adreno (TM) 740"),
    ("Qualcomm", "Adreno (TM) 730"),
    ("Qualcomm", "Adreno (TM) 660"),
    ("ARM", "Mali-G78 MP14"),
    ("ARM", "Mali-G77 MP11"),
    ("ARM", "Mali-G710 MC10"),
    ("Imagination Technologies", "PowerVR Rogue GE8320"),
]


def webgl_pair_for(profile_id: str,
                     profile_ua: str | None = None) -> tuple[str, str]:
    """Return (vendor, renderer) for this profile, device-aware."""
    if profile_ua:
        if "iPhone" in profile_ua or "iPad" in profile_ua:
            idx = _bucket(profile_id, "webgl_ios",
                          len(_IOS_WEBGL_PAIRS))
            return _IOS_WEBGL_PAIRS[idx]
        if "Android" in profile_ua:
            idx = _bucket(profile_id, "webgl_and",
                          len(_ANDROID_WEBGL_PAIRS))
            return _ANDROID_WEBGL_PAIRS[idx]
    idx = _bucket(profile_id, "webgl", len(_WEBGL_PAIRS))
    return _WEBGL_PAIRS[idx]


def fonts_for(profile_id: str, os_family: str = "windows") -> list[str]:
    """Return font list this profile reports."""
    base = _MAC_BASE_FONTS if os_family.lower() in ("mac", "macos", "darwin") \
        else _WIN_BASE_FONTS
    # Pick 2-4 extras deterministically
    extras_count = 2 + _bucket(profile_id, "extra_count", 3)
    pool = _WIN_EXTRA_POOL
    extras_start = _bucket(profile_id, "extra_start", max(1, len(pool) - 4))
    extras = pool[extras_start:extras_start + extras_count]
    return sorted(base + extras)


def build_full_spoof_js(profile_id: str, os_family: str = "windows",
                          profile_ua: str | None = None) -> str:
    """Build JS that overrides UA, Sec-CH-UA, WebGL, fonts consistently.

    v0.12.125 — when profile_ua is provided, use it as the authoritative
    UA string and derive brand version + platform from it. This matches
    the HTTP header set by launcher. Fixes major device-mismatch bug:
    iPhone profiles were getting Windows UA in JS.

    Returns a <script> body (no wrapper) to be concatenated into
    the lean init script.
    """
    vendor, renderer = webgl_pair_for(profile_id, profile_ua=profile_ua)
    fonts = fonts_for(profile_id, os_family)
    fonts_json = json.dumps(fonts)

    # Use profile's own UA when provided, else fall back to
    # deterministic Chrome version (desktop template).
    if profile_ua:
        chrome_ua = profile_ua
        import re
        _m = re.search(r"Chrome/(\d+)\.", profile_ua)
        major = _m.group(1) if _m else chrome_version_for(profile_id)[0]
        # Detect platform + mobile flag from UA
        if "iPhone" in profile_ua or "iPad" in profile_ua:
            platform_s = "iOS"
            mobile_b = True
        elif "Android" in profile_ua:
            platform_s = "Android"
            mobile_b = True
        elif "Macintosh" in profile_ua:
            platform_s = "macOS"
            mobile_b = False
        elif "Linux" in profile_ua and "Android" not in profile_ua:
            platform_s = "Linux"
            mobile_b = False
        else:
            platform_s = "Windows"
            mobile_b = False
    else:
        major, full = chrome_version_for(profile_id)
        chrome_ua = (
            f"Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            f"AppleWebKit/537.36 (KHTML, like Gecko) "
            f"Chrome/{full} Safari/537.36"
        )
        platform_s = "Windows"
        mobile_b = False

    # Sec-CH-UA brands (must match UA Chrome version)
    # v0.12.130 — iOS/Safari profiles must NOT expose navigator.userAgentData.
    # Real iOS Safari/macOS Safari have `navigator.userAgentData === undefined`.
    # Chef's SitePulse CSV (2026-12-27) caught this: iOS profiles reporting
    # "Chromium 133, Google Chrome 133" brands = instant bot flag.
    # Detect Safari from UA (no Chrome/ token) and emit a deletion block
    # instead of the override.
    is_safari = platform_s in ("iOS",) or (
        "Safari" in chrome_ua and "Chrome/" not in chrome_ua
    )
    brands = [
        {"brand": "Chromium", "version": major},
        {"brand": "Google Chrome", "version": major},
        {"brand": "Not=A?Brand", "version": "24"},
    ]
    brands_json = json.dumps(brands)
    ua_data = {
        "brands": brands,
        "mobile": mobile_b,
        "platform": platform_s,
    }
    ua_data_json = json.dumps(ua_data)

    return """
  // ---- v0.12.113 FULL SPOOF: UA + Sec-CH-UA + WebGL + fonts -----------
  // All values derived from profile.id so they're consistent across
  // sessions AND internally consistent (UA version matches Sec-CH-UA).
  const _spoof_ua = %(ua)s;
  const _spoof_brands = %(brands)s;
  const _spoof_ua_data = %(ua_data)s;
  const _spoof_fonts = %(fonts)s;
  const _spoof_webgl_vendor = %(vendor)s;
  const _spoof_webgl_renderer = %(renderer)s;

  // User-Agent spoof
  try {
    Object.defineProperty(Navigator.prototype, 'userAgent', {
      get: () => _spoof_ua, configurable: true,
    });
  } catch (e) {}
  try {
    Object.defineProperty(Navigator.prototype, 'appVersion', {
      get: () => _spoof_ua.replace('Mozilla/', ''), configurable: true,
    });
  } catch (e) {}

  // Sec-CH-UA via navigator.userAgentData
  // v0.12.130: iOS/Safari profiles must report userAgentData === undefined
  // (real Safari never exposes this API). _is_safari flag decides whether
  // we set or delete the property.
  try {
    if (%(is_safari)s) {
      Object.defineProperty(Navigator.prototype, 'userAgentData', {
        get: () => undefined, configurable: true,
      });
      try { delete Navigator.prototype.userAgentData; } catch(e){}
      try { delete navigator.userAgentData; } catch(e){}
    } else {
      Object.defineProperty(Navigator.prototype, 'userAgentData', {
        get: () => ({
          brands: _spoof_brands,
          mobile: _spoof_ua_data.mobile,
          platform: _spoof_ua_data.platform,
          getHighEntropyValues: (hints) => Promise.resolve({
            brands: _spoof_brands,
            mobile: _spoof_ua_data.mobile,
            platform: _spoof_ua_data.platform,
            platformVersion: '15.0.0',
            architecture: 'x86',
            bitness: '64',
            model: '',
            uaFullVersion: (_spoof_ua.match(/Chrome\\/([\\d.]+)/)||[,''])[1],
            fullVersionList: _spoof_brands.map(b => ({
              brand: b.brand,
              version: (_spoof_ua.match(/Chrome\\/([\\d.]+)/)||[,''])[1]
            })),
          }),
          toJSON: () => ({
            brands: _spoof_brands,
            mobile: _spoof_ua_data.mobile,
            platform: _spoof_ua_data.platform,
          }),
        }),
        configurable: true,
      });
    }
  } catch (e) {}

  // WebGL vendor/renderer (requires UNMASKED hooks)
  try {
    const UNMASKED_VENDOR = 0x9245;
    const UNMASKED_RENDERER = 0x9246;
    const origGetParameter = WebGLRenderingContext.prototype.getParameter;
    WebGLRenderingContext.prototype.getParameter = function (p) {
      if (p === UNMASKED_VENDOR) return _spoof_webgl_vendor;
      if (p === UNMASKED_RENDERER) return _spoof_webgl_renderer;
      if (p === 0x1F00) return _spoof_webgl_vendor;  // VENDOR
      if (p === 0x1F01) return _spoof_webgl_renderer; // RENDERER
      return origGetParameter.apply(this, arguments);
    };
    if (window.WebGL2RenderingContext) {
      const origGetParameter2 = WebGL2RenderingContext.prototype.getParameter;
      WebGL2RenderingContext.prototype.getParameter = function (p) {
        if (p === UNMASKED_VENDOR) return _spoof_webgl_vendor;
        if (p === UNMASKED_RENDERER) return _spoof_webgl_renderer;
        if (p === 0x1F00) return _spoof_webgl_vendor;
        if (p === 0x1F01) return _spoof_webgl_renderer;
        return origGetParameter2.apply(this, arguments);
      };
    }
  } catch (e) {}

  // Font enumeration override via document.fonts.check
  try {
    const origCheck = document.fonts.check.bind(document.fonts);
    document.fonts.check = function (font, text) {
      // Extract the font-family name from the shorthand
      const m = font && font.match(/['"]?([^'",]+)['"]?$/);
      const name = m ? m[1].trim() : '';
      if (name && _spoof_fonts.indexOf(name) !== -1) return true;
      if (name && _spoof_fonts.indexOf(name) === -1) {
        // Only allow fonts in our pool for CSS detection
        return false;
      }
      return origCheck(font, text);
    };
  } catch (e) {}

  // MediaCapabilities codec hook — Chrome supports H.264, HEVC,
  // Widevine; Chromium lacks these. Report full Chrome codec support.
  try {
    const origDecoding = MediaCapabilities.prototype.decodingInfo;
    MediaCapabilities.prototype.decodingInfo = function (cfg) {
      // Report H.264, HEVC, VP9, AV1 as supported + smooth + power-efficient
      const supported_codecs = [
        'avc1', 'hev1', 'hvc1', 'vp9', 'av01', 'mp4a.40.2',
      ];
      const contentType = (cfg && cfg.video && cfg.video.contentType) ||
                          (cfg && cfg.audio && cfg.audio.contentType) || '';
      if (supported_codecs.some(c => contentType.indexOf(c) !== -1)) {
        return Promise.resolve({
          supported: true, smooth: true, powerEfficient: true,
        });
      }
      return origDecoding.call(this, cfg);
    };
  } catch (e) {}
""" % {
        "ua": json.dumps(chrome_ua),
        "brands": brands_json,
        "ua_data": ua_data_json,
        "fonts": fonts_json,
        "vendor": json.dumps(vendor),
        "renderer": json.dumps(renderer),
        "is_safari": "true" if is_safari else "false",
    }


def is_full_spoof_enabled() -> bool:
    """Toggle via GT_FULL_SPOOF env var (default 1 = on)."""
    import os
    raw = os.environ.get("GT_FULL_SPOOF", "1").strip().lower()
    return raw not in ("0", "false", "no", "off")
