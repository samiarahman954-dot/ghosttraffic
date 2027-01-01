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
  // v0.12.159 — arrow getter leaked "() => _spoof_ua" via toString.
  // Use __gt_native_getter so toString returns "function get userAgent()
  // { [native code] }" matching real Chrome.
  try {
    window.__gt_native_getter(Navigator.prototype, 'userAgent',
      function() { return _spoof_ua; });
  } catch (e) {}
  try {
    window.__gt_native_getter(Navigator.prototype, 'appVersion',
      function() { return _spoof_ua.replace('Mozilla/', ''); });
  } catch (e) {}

  // Sec-CH-UA via navigator.userAgentData
  // v0.12.130: iOS/Safari profiles must report userAgentData === undefined
  // (real Safari never exposes this API). _is_safari flag decides whether
  // we set or delete the property.
  try {
    if (%(is_safari)s) {
      window.__gt_native_getter(Navigator.prototype, 'userAgentData',
        function() { return undefined; });
      try { delete Navigator.prototype.userAgentData; } catch(e){}
      try { delete navigator.userAgentData; } catch(e){}
    } else {
      window.__gt_native_getter(Navigator.prototype, 'userAgentData',
        function() { return ({
          brands: _spoof_brands,
          mobile: _spoof_ua_data.mobile,
          platform: _spoof_ua_data.platform,
          getHighEntropyValues: window.__gt_mark_native(function getHighEntropyValues(hints) { return Promise.resolve({
            brands: _spoof_brands,
            mobile: _spoof_ua_data.mobile,
            platform: _spoof_ua_data.platform,
            platformVersion: %(platform_version)s,
            architecture: %(architecture)s,
            bitness: %(bitness)s,
            model: '',
            uaFullVersion: (_spoof_ua.match(/Chrome\\/([\\d.]+)/)||[,''])[1],
            fullVersionList: _spoof_brands.map(b => ({
              brand: b.brand,
              version: (_spoof_ua.match(/Chrome\\/([\\d.]+)/)||[,''])[1]
            })),
          }); }, 'getHighEntropyValues'),
          toJSON: window.__gt_mark_native(function toJSON() { return ({
            brands: _spoof_brands,
            mobile: _spoof_ua_data.mobile,
            platform: _spoof_ua_data.platform,
          }); }, 'toJSON'),
        }); });
    }
  } catch (e) {}

  // WebGL vendor/renderer (requires UNMASKED hooks)
  // v0.12.164 — Sentinel caught "Built-in browser functions were
  // replaced +35: Replaced: getParameter". Fix: wrap getParameter
  // replacement with __gt_mark_native so Function.prototype.toString
  // inspection returns "function getParameter() { [native code] }".
  try {
    const UNMASKED_VENDOR = 0x9245;
    const UNMASKED_RENDERER = 0x9246;
    const origGetParameter = WebGLRenderingContext.prototype.getParameter;
    const _gpWGL1 = function getParameter(p) {
      if (p === UNMASKED_VENDOR) return _spoof_webgl_vendor;
      if (p === UNMASKED_RENDERER) return _spoof_webgl_renderer;
      if (p === 0x1F00) return _spoof_webgl_vendor;  // VENDOR
      if (p === 0x1F01) return _spoof_webgl_renderer; // RENDERER
      return origGetParameter.apply(this, arguments);
    };
    WebGLRenderingContext.prototype.getParameter =
      (window.__gt_mark_native
        ? window.__gt_mark_native(_gpWGL1, 'getParameter') : _gpWGL1);
    if (window.WebGL2RenderingContext) {
      const origGetParameter2 = WebGL2RenderingContext.prototype.getParameter;
      const _gpWGL2 = function getParameter(p) {
        if (p === UNMASKED_VENDOR) return _spoof_webgl_vendor;
        if (p === UNMASKED_RENDERER) return _spoof_webgl_renderer;
        if (p === 0x1F00) return _spoof_webgl_vendor;
        if (p === 0x1F01) return _spoof_webgl_renderer;
        return origGetParameter2.apply(this, arguments);
      };
      WebGL2RenderingContext.prototype.getParameter =
        (window.__gt_mark_native
          ? window.__gt_mark_native(_gpWGL2, 'getParameter') : _gpWGL2);
    }
  } catch (e) {}

  // v0.12.132 — WebGL device-capability parameters.
  // Adsterra's fingerprint JS reads MAX_TEXTURE_SIZE, MAX_VIEWPORT_DIMS,
  // MAX_COLOR_ATTACHMENTS, MAX_RENDERBUFFER_SIZE. SwiftShader (headless
  // Chrome's software fallback) returns much smaller numbers (e.g.
  // MAX_TEXTURE_SIZE=8192) than real hardware GPUs (16384 for mobile,
  // 32768 for desktop) — instant headless tell. Spoof to match claimed
  // device class: desktop high, mobile medium, iOS matches Safari.
  try {
    const _webgl_caps = %(webgl_caps)s;
    const _patchCapOverride = (proto) => {
      const orig = proto.getParameter;
      // v0.12.164 — mark replacement native (Sentinel +35 detected)
      const _capGP = function getParameter(p) {
        // MAX_TEXTURE_SIZE = 0x0D33
        if (p === 0x0D33) return _webgl_caps.MAX_TEXTURE_SIZE;
        // MAX_VIEWPORT_DIMS = 0x0D3A (returns Int32Array)
        if (p === 0x0D3A) {
          const d = _webgl_caps.MAX_VIEWPORT_DIMS;
          return new Int32Array([d, d]);
        }
        // MAX_RENDERBUFFER_SIZE = 0x84E8
        if (p === 0x84E8) return _webgl_caps.MAX_RENDERBUFFER_SIZE;
        // MAX_CUBE_MAP_TEXTURE_SIZE = 0x851C
        if (p === 0x851C) return _webgl_caps.MAX_CUBE_MAP_TEXTURE_SIZE;
        // MAX_VERTEX_TEXTURE_IMAGE_UNITS = 0x8B4C
        if (p === 0x8B4C) return _webgl_caps.MAX_VERTEX_TEXTURE_IMAGE_UNITS;
        // MAX_TEXTURE_IMAGE_UNITS = 0x8872
        if (p === 0x8872) return _webgl_caps.MAX_TEXTURE_IMAGE_UNITS;
        // ALIASED_LINE_WIDTH_RANGE = 0x846E (returns Float32Array)
        if (p === 0x846E) return new Float32Array([1, 1]);
        return this.getParameter_orig ? this.getParameter_orig(p)
          : proto.__orig_getParameter.call(this, p);
      };
      proto.getParameter = (window.__gt_mark_native
        ? window.__gt_mark_native(_capGP, 'getParameter') : _capGP);
      proto.__orig_getParameter = orig;
    };
    _patchCapOverride(WebGLRenderingContext.prototype);
    if (window.WebGL2RenderingContext) {
      const orig2 = WebGL2RenderingContext.prototype.getParameter;
      // v0.12.164 — mark native (Sentinel +35)
      const _gp2 = function getParameter(p) {
        // MAX_COLOR_ATTACHMENTS = 0x8CDF (WebGL2 only)
        if (p === 0x8CDF) return _webgl_caps.MAX_COLOR_ATTACHMENTS;
        // MAX_DRAW_BUFFERS = 0x8824 (WebGL2 only)
        if (p === 0x8824) return _webgl_caps.MAX_DRAW_BUFFERS;
        // MAX_SAMPLES = 0x8D57 (WebGL2 only)
        if (p === 0x8D57) return _webgl_caps.MAX_SAMPLES;
        return orig2.apply(this, arguments);
      };
      WebGL2RenderingContext.prototype.getParameter = (window.__gt_mark_native
        ? window.__gt_mark_native(_gp2, 'getParameter') : _gp2);
    }
  } catch (e) {}

  // v0.12.132 — TouchEvent constructor + ontouchstart on mobile.
  // Real mobile Chrome/Safari exposes window.TouchEvent, window.Touch,
  // window.TouchList, and 'ontouchstart' in window. Desktop Chrome
  // ALSO exposes these on touch-capable screens (hybrid laptops) but
  // the `maxTouchPoints` differentiates. Headless Chromium sometimes
  // drops these entirely — a direct bot tell.
  try {
    if (%(is_mobile)s) {
      // Ensure TouchEvent exists (should on Playwright's Chromium but
      // some embeddings strip it); define if missing.
      if (typeof window.TouchEvent === 'undefined') {
        window.TouchEvent = function TouchEvent() { return {}; };
        window.Touch = function Touch() { return {}; };
        window.TouchList = function TouchList() { return []; };
      }
      try {
        Object.defineProperty(window, 'ontouchstart', {
          value: null, writable: true, configurable: true,
        });
        Object.defineProperty(document, 'ontouchstart', {
          value: null, writable: true, configurable: true,
        });
      } catch (e) {}
    }
  } catch (e) {}

  // v0.12.132 — PointerEvent coherence with device_type.
  // All modern browsers expose PointerEvent. The default pointerType
  // on a synthetic event from Playwright is 'mouse' even on mobile
  // UAs. Adsterra's engagement scripts check pointerType on first
  // click/touchstart — bot with mobile UA sending mouse events = tell.
  try {
    const _is_mobile = %(is_mobile)s;
    if (window.PointerEvent) {
      const OrigPE = window.PointerEvent;
      window.PointerEvent = function PointerEvent(type, init) {
        init = init || {};
        if (init.pointerType === undefined) {
          init.pointerType = _is_mobile ? 'touch' : 'mouse';
        }
        return new OrigPE(type, init);
      };
      window.PointerEvent.prototype = OrigPE.prototype;
    }
  } catch (e) {}

  // v0.12.132 — navigator.usb on desktop Chrome (Chrome 61+).
  // Real desktop Chrome/Edge exposes navigator.usb (WebUSB API).
  // Mobile Chrome does NOT expose it. Firefox/Safari don't either.
  // Missing on a desktop Chrome UA = bot tell.
  try {
    const _is_mobile_usb = %(is_mobile)s;
    const _is_safari_usb = %(is_safari)s;
    if (!_is_mobile_usb && !_is_safari_usb) {
      if (typeof navigator.usb === 'undefined') {
        window.__gt_native_getter(Navigator.prototype, 'usb', function() {
          return ({
            getDevices: window.__gt_mark_native(
              function getDevices(){ return Promise.resolve([]); }, 'getDevices'),
            requestDevice: window.__gt_mark_native(
              function requestDevice(){ return Promise.reject(
                new DOMException('No device selected', 'NotFoundError')); }, 'requestDevice'),
            addEventListener: window.__gt_mark_native(
              function addEventListener(){}, 'addEventListener'),
            removeEventListener: window.__gt_mark_native(
              function removeEventListener(){}, 'removeEventListener'),
          });
        });
      }
    }
  } catch (e) {}

  // v0.12.132 — navigator.share on mobile Chrome (Chrome 89+).
  // Real mobile Chrome exposes navigator.share for the Web Share API.
  // Desktop Chrome DOES expose it on Windows/Mac but not Linux.
  // Mobile UA without share = bot tell.
  try {
    if (%(is_mobile)s) {
      if (typeof navigator.share === 'undefined') {
        const _shareFn = function share(data) {
          return Promise.reject(
            new DOMException('Share canceled', 'AbortError')
          );
        };
        window.__gt_mark_native(_shareFn, 'share');
        Object.defineProperty(Navigator.prototype, 'share', {
          value: _shareFn, writable: true, configurable: true,
        });
      }
      if (typeof navigator.canShare === 'undefined') {
        const _canShareFn = function canShare(data) { return true; };
        window.__gt_mark_native(_canShareFn, 'canShare');
        Object.defineProperty(Navigator.prototype, 'canShare', {
          value: _canShareFn, writable: true, configurable: true,
        });
      }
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

  // v0.12.133 — HTMLVideoElement.canPlayType + HTMLAudioElement.canPlayType
  // Adsterra's codec probe ALSO uses the legacy canPlayType() API, not
  // only MediaCapabilities. Chromium headless returns "" (empty) for
  // HEVC/H.265 and certain H.264 profiles; real Chrome returns "probably".
  // Must match Chrome's responses exactly or detection fires.
  try {
    const _codec_responses = {
      // H.264 variants
      'video/mp4; codecs="avc1.42E01E"': 'probably',
      'video/mp4; codecs="avc1.4D401E"': 'probably',
      'video/mp4; codecs="avc1.64001E"': 'probably',
      // HEVC/H.265 — real Chrome returns 'probably' on supported platforms
      'video/mp4; codecs="hev1.1.6.L93.B0"': 'probably',
      'video/mp4; codecs="hvc1.1.6.L93.B0"': 'probably',
      // VP9
      'video/webm; codecs="vp9"': 'probably',
      'video/webm; codecs="vp09.00.10.08"': 'probably',
      // AV1
      'video/mp4; codecs="av01.0.04M.08"': 'probably',
      // Containers alone — Chrome returns 'maybe'
      'video/mp4': 'maybe',
      'video/webm': 'maybe',
      'video/ogg': 'maybe',
      'audio/mp4': 'maybe',
      'audio/mpeg': 'probably',
      'audio/aac': 'probably',
      'audio/wav; codecs="1"': 'probably',
      'audio/webm; codecs="opus"': 'probably',
    };
    const origVCPT = HTMLVideoElement.prototype.canPlayType;
    HTMLVideoElement.prototype.canPlayType = function (type) {
      if (typeof type === 'string' && _codec_responses[type] !== undefined) {
        return _codec_responses[type];
      }
      // Partial substring match for common probes
      const t = (type || '').toLowerCase();
      if (t.indexOf('avc1') !== -1 || t.indexOf('h264') !== -1) return 'probably';
      if (t.indexOf('hev1') !== -1 || t.indexOf('hvc1') !== -1) return 'probably';
      if (t.indexOf('vp9') !== -1 || t.indexOf('vp09') !== -1) return 'probably';
      if (t.indexOf('av01') !== -1 || t.indexOf('av1') !== -1) return 'probably';
      return origVCPT.call(this, type);
    };
    if (window.HTMLAudioElement) {
      const origACPT = HTMLAudioElement.prototype.canPlayType;
      HTMLAudioElement.prototype.canPlayType = function (type) {
        if (typeof type === 'string' && _codec_responses[type] !== undefined) {
          return _codec_responses[type];
        }
        const t = (type || '').toLowerCase();
        if (t.indexOf('mpeg') !== -1 || t.indexOf('mp3') !== -1) return 'probably';
        if (t.indexOf('aac') !== -1 || t.indexOf('mp4a') !== -1) return 'probably';
        if (t.indexOf('opus') !== -1) return 'probably';
        return origACPT.call(this, type);
      };
    }
  } catch (e) {}

  // v0.12.133 — MediaSource.isTypeSupported — the OTHER codec API.
  // Streaming players (HLS/DASH) use this; so do fingerprinters.
  // Chrome returns true for the same MP4/H.264/HEVC combos; Chromium
  // headless returns false for HEVC.
  try {
    if (window.MediaSource && window.MediaSource.isTypeSupported) {
      const origIsSupp = window.MediaSource.isTypeSupported;
      window.MediaSource.isTypeSupported = function (type) {
        const t = (type || '').toLowerCase();
        if (t.indexOf('avc1') !== -1 || t.indexOf('h264') !== -1) return true;
        if (t.indexOf('hev1') !== -1 || t.indexOf('hvc1') !== -1) return true;
        if (t.indexOf('vp9') !== -1 || t.indexOf('vp09') !== -1) return true;
        if (t.indexOf('av01') !== -1 || t.indexOf('av1') !== -1) return true;
        if (t.indexOf('mp4a') !== -1 || t.indexOf('opus') !== -1) return true;
        return origIsSupp.call(this, type);
      };
    }
  } catch (e) {}

  // v0.12.137 — navigator.platform override. Chef's CSV (2026-12-28)
  // showed iPhone/iPad/Mac profiles with navigator.platform === 'Win32'
  // because LEAN mode skipped this override (Chrome native wins on
  // Windows host). Real device values:
  //   iOS   -> 'iPhone' / 'iPad'
  //   macOS -> 'MacIntel'
  //   Android -> 'Linux armv8l'
  //   Linux -> 'Linux x86_64'
  //   Windows -> 'Win32'
  try {
    let _plat = 'Win32';
    const _ps = %(platform_short)s;
    if (_ps === 'iOS') _plat = 'iPhone';
    else if (_ps === 'macOS') _plat = 'MacIntel';
    else if (_ps === 'Android') _plat = 'Linux armv8l';
    else if (_ps === 'Linux') _plat = 'Linux x86_64';
    window.__gt_native_getter(Navigator.prototype, 'platform',
      function() { return _plat; });
  } catch (e) {}

  // v0.12.137 — navigator.pdfViewerEnabled false on mobile. Chef's
  // CSV showed iPhone profiles reporting true (Chrome Windows default).
  // Real iOS Safari: false. Real Android Chrome: false. Desktop: true.
  try {
    const _isMobPDF = %(is_mobile)s;
    window.__gt_native_getter(Navigator.prototype, 'pdfViewerEnabled',
      function() { return !_isMobPDF; });
  } catch (e) {}

  // v0.12.137 — navigator.maxTouchPoints per device_type. Chef's CSV
  // showed iPhone/Android profiles with maxTouchPoints=1 (Playwright
  // has_touch default). Real iPhone: 5. Real Android: 5 or 10.
  // Desktop: 0.
  try {
    const _isMobTP = %(is_mobile)s;
    const _psTP = %(platform_short)s;
    let _tp = 0;
    if (_isMobTP) {
      if (_psTP === 'iOS') {
        _tp = 5;
      } else if (_psTP === 'Android') {
        // Deterministic per-profile 5 or 10 (both real Android values)
        const _pid = %(profile_id)s;
        let _hh = 0;
        for (let i = 0; i < _pid.length; i++) _hh = (_hh*31 + _pid.charCodeAt(i)) >>> 0;
        _tp = (_hh %% 2) === 0 ? 5 : 10;
      } else {
        _tp = 5;
      }
    }
    window.__gt_native_getter(Navigator.prototype, 'maxTouchPoints',
      function() { return _tp; });
  } catch (e) {}
""" % {
        "ua": json.dumps(chrome_ua),
        "brands": brands_json,
        "ua_data": ua_data_json,
        "fonts": fonts_json,
        "vendor": json.dumps(vendor),
        "renderer": json.dumps(renderer),
        "is_safari": "true" if is_safari else "false",
        # v0.12.131: platform-correct high-entropy values. Chrome's real
        # Sec-CH-UA-Platform-Version differs per OS; hardcoded "15.0.0"
        # looked like Windows 11 build 22000+ even on macOS/Android.
        "platform_version": json.dumps({
            "Windows": "10.0.0", "macOS": "10.15.7",
            "Android": "13.0.0", "Linux": "",
        }.get(platform_s, "10.0.0")),
        "architecture": json.dumps(
            "arm" if mobile_b or platform_s == "macOS" else "x86"
        ),
        "bitness": json.dumps("64"),
        # v0.12.132: new keys
        "is_mobile": "true" if mobile_b else "false",
        "webgl_caps": json.dumps(_webgl_caps_for(platform_s, mobile_b)),
        # v0.12.137: platform_short + profile_id for navigator.platform,
        # pdfViewerEnabled, maxTouchPoints defensive overrides.
        "platform_short": json.dumps(platform_s),
        "profile_id": json.dumps(str(profile_id or "")),
    }


def _webgl_caps_for(platform: str, is_mobile: bool) -> dict:
    """Return realistic WebGL device capability constants.

    SwiftShader (Chrome's software fallback, used by headless Chromium
    out of the box) returns much smaller values than real GPU drivers.
    Adsterra's fingerprint JS reads these and flags small values as
    headless. Values here are typical of consumer hardware in each
    category (surveyed from browserleaks + fingerprintjs 2024 data).
    """
    if platform == "iOS":
        # iPhone 13+ Apple GPU
        return {
            "MAX_TEXTURE_SIZE": 16384,
            "MAX_VIEWPORT_DIMS": 16384,
            "MAX_RENDERBUFFER_SIZE": 16384,
            "MAX_CUBE_MAP_TEXTURE_SIZE": 16384,
            "MAX_VERTEX_TEXTURE_IMAGE_UNITS": 16,
            "MAX_TEXTURE_IMAGE_UNITS": 16,
            "MAX_COLOR_ATTACHMENTS": 8,
            "MAX_DRAW_BUFFERS": 8,
            "MAX_SAMPLES": 4,
        }
    if platform == "Android" or is_mobile:
        # Snapdragon 8 Gen 2 / Pixel Tensor
        return {
            "MAX_TEXTURE_SIZE": 16384,
            "MAX_VIEWPORT_DIMS": 16384,
            "MAX_RENDERBUFFER_SIZE": 16384,
            "MAX_CUBE_MAP_TEXTURE_SIZE": 16384,
            "MAX_VERTEX_TEXTURE_IMAGE_UNITS": 16,
            "MAX_TEXTURE_IMAGE_UNITS": 16,
            "MAX_COLOR_ATTACHMENTS": 8,
            "MAX_DRAW_BUFFERS": 8,
            "MAX_SAMPLES": 4,
        }
    # Desktop (Windows/macOS/Linux) — real GPU
    return {
        "MAX_TEXTURE_SIZE": 32768,
        "MAX_VIEWPORT_DIMS": 32768,
        "MAX_RENDERBUFFER_SIZE": 32768,
        "MAX_CUBE_MAP_TEXTURE_SIZE": 32768,
        "MAX_VERTEX_TEXTURE_IMAGE_UNITS": 32,
        "MAX_TEXTURE_IMAGE_UNITS": 32,
        "MAX_COLOR_ATTACHMENTS": 8,
        "MAX_DRAW_BUFFERS": 8,
        "MAX_SAMPLES": 8,
    }


def is_full_spoof_enabled() -> bool:
    """Toggle via GT_FULL_SPOOF env var (default 1 = on)."""
    import os
    raw = os.environ.get("GT_FULL_SPOOF", "1").strip().lower()
    return raw not in ("0", "false", "no", "off")
