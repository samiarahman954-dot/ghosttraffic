from __future__ import annotations

import datetime as _dt
import json
import zoneinfo as _zi

from ghosttraffic.browser.fingerprint import Fingerprint
from ghosttraffic.db.models import Profile


# Chrome removed Battery Status API in 103+. Only ship the shim when the
# profile's browser version is <103. For anything newer we delete it,
# because *having* `navigator.getBattery` on modern Chrome is itself a tell.
def _battery_api_expected(browser: str, browser_version: str) -> bool:
    if browser in ("safari", "safari_ios", "firefox"):
        return False
    try:
        major = int(browser_version.split(".")[0])
    except Exception:
        return False
    return major < 103


_STEALTH_TEMPLATE = r"""
(() => {
  const FP = %FP%;
  const PROFILE = %PROFILE%;

  // ---- BOOTSTRAP: Function.prototype.toString native-masking ---------------
  // v0.12.158 — MUST run first. Every Navigator.prototype getter we
  // define below leaks via Object.getOwnPropertyDescriptor(...).get
  // .toString(). Real Chrome returns "function get X() { [native
  // code] }". Arrow getters leak "() => X" — instant tamper flag.
  // Hoist __gt_mark_native + __gt_native_getter setup here so every
  // subsequent override uses properly-named native-masked getters.
  try {
    const nativeFnStr = Function.prototype.toString;
    const NATIVE_MARK = Symbol.for('__gt_native_shim__');
    window.__gt_native_mark = NATIVE_MARK;
    const patched = new Proxy(nativeFnStr, {
      apply(target, thisArg, args) {
        try {
          if (thisArg && thisArg[NATIVE_MARK]) {
            const name = thisArg.name || '';
            return `function ${name}() { [native code] }`;
          }
        } catch(e){}
        const r = Reflect.apply(target, thisArg, args);
        return (r || '').replace(
          /\n\/\/# sourceURL=__playwright_evaluation_script__.*$/m, ''
        );
      },
    });
    Function.prototype.toString = patched;
    window.__gt_mark_native = function(fn, name) {
      try {
        Object.defineProperty(fn, NATIVE_MARK, {
          value: true, enumerable: false,
        });
        if (name && !fn.name) {
          Object.defineProperty(fn, 'name', { value: name, configurable: true });
        }
      } catch(e){}
      return fn;
    };
    // Convert arrow-style `get: () => X` to properly-named native
    // getters. Usage:
    //   __gt_native_getter(Navigator.prototype, 'platform', () => platform)
    window.__gt_native_getter = function(proto, prop, valueFn) {
      try {
        const getter = function() { return valueFn.call(this); };
        try {
          Object.defineProperty(getter, 'name', {
            value: 'get ' + prop, configurable: true,
          });
        } catch(e){}
        window.__gt_mark_native(getter, 'get ' + prop);
        Object.defineProperty(proto, prop, {
          get: getter,
          configurable: true,
          enumerable: true,
        });
      } catch(e){}
    };
    // Same for setters.
    window.__gt_native_setter = function(proto, prop, getFn, setFn) {
      try {
        const getter = function() { return getFn.call(this); };
        const setter = function(v) { setFn.call(this, v); };
        try {
          Object.defineProperty(getter, 'name', { value: 'get ' + prop, configurable: true });
          Object.defineProperty(setter, 'name', { value: 'set ' + prop, configurable: true });
        } catch(e){}
        window.__gt_mark_native(getter, 'get ' + prop);
        window.__gt_mark_native(setter, 'set ' + prop);
        Object.defineProperty(proto, prop, {
          get: getter, set: setter,
          configurable: true, enumerable: true,
        });
      } catch(e){}
    };
  } catch(e){}

  // ---- navigator.vendor / platform / productSub (per browser family) ------
  // Chromium's native defaults are "Google Inc." vendor, "Linux x86_64"
  // platform, "20030107" productSub. For Safari/iOS/Firefox profiles,
  // these must match the real browser or any fingerprinter spots it.
  try {
    const br = PROFILE.browser;
    let vendor = 'Google Inc.';
    let productSub = '20030107';
    if (br === 'safari' || br === 'safari_ios') {
      vendor = 'Apple Computer, Inc.';
    } else if (br === 'firefox') {
      vendor = '';
      productSub = '20100101';
    }
    window.__gt_native_getter(Navigator.prototype, 'vendor', function() { return vendor; });
    window.__gt_native_getter(Navigator.prototype, 'productSub', function() { return productSub; });

    // navigator.platform — explicit per OS so iOS/Android don't leak the
    // host OS the Chromium engine runs on.
    let platform = 'Win32';
    const os = PROFILE.os_family;
    const dev = PROFILE.device_type;
    if (os === 'ios' || dev === 'mobile' && br === 'safari_ios') {
      platform = 'iPhone';
    } else if (os === 'android') {
      platform = 'Linux armv8l';
    } else if (os === 'macos') {
      platform = 'MacIntel';
    } else if (os === 'linux') {
      platform = 'Linux x86_64';
    } else {
      platform = 'Win32';
    }
    window.__gt_native_getter(Navigator.prototype, 'platform', function() { return platform; });
  } catch(e){}

  // ---- performance.memory (Chromium-only API + v0.12.69 drift) ----------
  // Non-Chrome browsers never expose performance.memory. Under Safari/
  // Firefox UA, its presence is a clear mismatch — any detector doing
  // 'memory' in performance spots it.
  // v0.12.69 — For Chrome profiles, the heap GROWS during the session
  // (5-15 MB over 10 min of active use). Static heap size = bot tell.
  // ML grabs usedJSHeapSize twice 60s apart; if delta is 0, flag.
  try {
    const br1 = PROFILE.browser;
    if (br1 === 'safari' || br1 === 'safari_ios' || br1 === 'firefox') {
      try { delete window.performance.memory; } catch(e){}
      try {
        window.__gt_native_getter(Performance.prototype, 'memory', function() { return undefined; });
      } catch(e){}
    } else {
      // Chrome: install a drifting memory getter.
      const _gtMemStart = Date.now();
      const _gtMemSeed = ((FP && FP.seed_hash) || 42) & 0xffff;
      // Base heap 12-24 MB at session start, per-profile stable
      const _gtMemBase = 12 + (_gtMemSeed % 12);
      const _gtMemLimit = 2172649472; // Chrome default heap limit
      const _gtMemGet = () => {
        const elapsedMin = (Date.now() - _gtMemStart) / 60000;
        // 0.8-1.4 MB/min average growth with noise
        const growthRate = 0.8 + ((_gtMemSeed >> 8) % 7) * 0.1;
        const grown = growthRate * elapsedMin;
        // Add a tiny Gaussian-ish jitter so same-read doesn't collide
        const jitter = Math.sin(Date.now() / 1000) * 0.3;
        const usedMB = _gtMemBase + grown + jitter;
        const usedBytes = Math.floor(usedMB * 1024 * 1024);
        return {
          usedJSHeapSize: usedBytes,
          totalJSHeapSize: Math.floor(usedBytes * 1.35),
          jsHeapSizeLimit: _gtMemLimit,
        };
      };
      try {
        window.__gt_native_getter(Performance.prototype, 'memory', _gtMemGet);
      } catch(e){}
    }
  } catch(e){}

  // ---- Notification + WebGPU + pdfViewerEnabled (non-Chrome) -------------
  // Notification class absent on iOS Safari. WebGPU limited on Safari.
  // pdfViewerEnabled follows browser, not engine.
  try {
    const br2 = PROFILE.browser;
    if (br2 === 'safari_ios') {
      try {
        window.__gt_native_getter(window, 'Notification', function() { return undefined; });
      } catch(e){}
      try { delete navigator.gpu; } catch(e){}
      try {
        window.__gt_native_getter(Navigator.prototype, 'gpu', function() { return undefined; });
      } catch(e){}
    }
    // pdfViewerEnabled: true for desktop Chrome/Firefox/Safari, false
    // for mobile browsers. v0.12.137 — chef's CSV showed iPhone
    // profile returning true (stale DB). Defensive: check BOTH
    // device_type AND os_family + browser. Any mobile signal = false.
    const osf = PROFILE.os_family;
    const dt  = PROFILE.device_type;
    const brx = PROFILE.browser;
    const isMobileEnforced = (
      dt === 'mobile' || osf === 'ios' || osf === 'android' ||
      brx === 'safari_ios' || brx === 'chrome_android' ||
      brx === 'samsung' || brx === 'samsung_internet'
    );
    const pdfEnabled = !isMobileEnforced;
    try {
      window.__gt_native_getter(Navigator.prototype, 'pdfViewerEnabled', function() { return pdfEnabled; });
    } catch(e){}
  } catch(e){}

  // ---- Chrome-only Web APIs (v0.12.61) ----------------------------------
  // The JS engine is Chromium 131 for every profile, so these APIs
  // exist regardless of profile.browser. If the profile claims Safari
  // or Firefox but these show up, UA ↔ feature-set mismatch = flag.
  // Hide them on non-Chromium-family profiles.
  try {
    const br3 = PROFILE.browser;
    const isNonChrome = (br3 === 'safari' || br3 === 'safari_ios'
                         || br3 === 'firefox');
    if (isNonChrome) {
      // Hardware-access APIs (Chrome-only, none on Safari/Firefox)
      const nonChromeProps = ['usb', 'bluetooth', 'hid', 'serial', 'xr'];
      for (const prop of nonChromeProps) {
        try { delete navigator[prop]; } catch(e){}
        try {
          window.__gt_native_getter(Navigator.prototype, prop, function() { return undefined; });
        } catch(e){}
      }
      // Scheduler API (Chrome 94+)
      try {
        window.__gt_native_getter(Navigator.prototype, 'scheduling', function() { return undefined; });
      } catch(e){}
      // BarcodeDetector (Chrome)
      try {
        Object.defineProperty(window, 'BarcodeDetector', {
          get: () => undefined, configurable: true,
        });
      } catch(e){}
      // EyeDropper (Chrome 95+)
      try {
        Object.defineProperty(window, 'EyeDropper', {
          get: () => undefined, configurable: true,
        });
      } catch(e){}
      // Idle Detection API (Chrome 94+)
      try {
        Object.defineProperty(window, 'IdleDetector', {
          get: () => undefined, configurable: true,
        });
      } catch(e){}
      // Compute Pressure (Chrome 125+)
      try {
        Object.defineProperty(window, 'PressureObserver', {
          get: () => undefined, configurable: true,
        });
      } catch(e){}
      // window.chrome object — Safari/Firefox don't have this
      // (navigator.userAgent-side already matches; the global object
      // presence check is a common bot test)
      if (br3 === 'safari' || br3 === 'safari_ios') {
        try {
          Object.defineProperty(window, 'chrome', {
            get: () => undefined, configurable: true,
          });
        } catch(e){}
      }
    }
  } catch(e){}

  // ---- window.outer dimensions (headless 0 → viewport) -------------------
  // Headless Chromium reports outerWidth=0 and outerHeight=0. Real
  // browser windows have outerWidth >= innerWidth. Normalize to
  // viewport + chrome height which VARIES per profile (OS taskbar,
  // bookmarks bar, zoom level, extensions icons all shift chrome).
  // v0.12.70: use FP.seed_hash to pick chrome height from realistic
  // distribution so same profile = same chrome always, different
  // profiles = different values. Flat 85px across every profile = bot.
  try {
    if (window.outerWidth === 0 || window.outerHeight === 0) {
      const _gtSeed = (FP && FP.seed_hash) || 0;
      // Chrome height buckets (real distribution on Windows + macOS):
      // 74 = no bookmarks bar, 90 = default, 118 = with bookmarks bar,
      // 140 = Mac with full toolbar, 102 = Linux GNOME
      const _gtChromeBuckets = PROFILE.is_mobile
        ? [0, 0, 0, 0, 0]  // mobile has no browser chrome
        : [74, 90, 90, 102, 118, 140];
      const _gtChromeH = _gtChromeBuckets[
        (_gtSeed >> 4) % _gtChromeBuckets.length];
      // OuterWidth: Chrome usually ±0-6px variance from innerWidth
      // depending on scrollbar presence/width on OS
      const _gtSideW = PROFILE.is_mobile
        ? 0
        : [0, 0, 0, 15, 17][(_gtSeed >> 7) % 5];
      window.__gt_native_getter(window, 'outerWidth', function() { return window.innerWidth + _gtSideW; });
      window.__gt_native_getter(window, 'outerHeight', function() { return window.innerHeight + _gtChromeH; });
    }
  } catch(e){}

  // ---- window.chrome / navigator.connection removal (non-Chromium) --------
  // Real Safari and Firefox don't expose window.chrome or
  // navigator.connection. Chromium engine has both natively — any
  // detector that checks these as a "is this really Safari?" sanity
  // test instantly spots the mismatch.
  try {
    const br0 = PROFILE.browser;
    if (br0 === 'safari' || br0 === 'safari_ios' || br0 === 'firefox') {
      try { delete window.chrome; } catch(e){}
      try {
        window.__gt_native_getter(window, 'chrome', function() { return undefined; });
      } catch(e){}
      try { delete Navigator.prototype.connection; } catch(e){}
      try {
        window.__gt_native_getter(Navigator.prototype, 'connection', function() { return undefined; });
      } catch(e){}
    }
  } catch(e){}

  // ---- navigator.webdriver ------------------------------------------------
  // v0.12.145 — chef's Traffic Sentinel flagged "Changed: webdriver-getter"
  // = +45 pt per session. Previous code: Object.defineProperty(Navigator
  // .prototype, 'webdriver', {get: () => undefined}). This CREATES a
  // descriptor on the prototype, which detectors catch with
  // Object.getOwnPropertyDescriptor(Navigator.prototype, 'webdriver').
  // Real browsers don't have webdriver at all — descriptor is undefined.
  //
  // Patchright already hides navigator.webdriver via its own kernel patch.
  // Our extra JS override was redundant AND made the leak visible.
  //
  // Fix: DELETE any existing webdriver property, leave patchright's
  // native-level hide intact. Detector sees: 'webdriver' not in nav,
  // no descriptor, no getter — matches a real browser.
  try {
    try { delete Navigator.prototype.webdriver; } catch(e){}
    try { delete navigator.webdriver; } catch(e){}
  } catch(e){}

  // ---- CDP Runtime.enable leak defence (v0.12.42) -----------------------
  // Detectors trigger CDP's Runtime.enable by creating an Error whose
  // `stack` getter is called when the inspector serializes it (via
  // console.debug / console.* with an Error argument). If `stack` is
  // read in a non-user context, we're inside a DevTools session — i.e.
  // a bot. The defence: own Error.prototype.stack so detectors cannot
  // tell the getter was invoked by CDP vs. by regular script.
  try {
    const origStackDesc =
      Object.getOwnPropertyDescriptor(Error.prototype, 'stack') ||
      {get: function(){ return ''; }, configurable: true};
    const origGet = origStackDesc.get || function(){ return ''; };
    Object.defineProperty(Error.prototype, 'stack', {
      configurable: true,
      get: function() {
        // Serve the real stack as normal — the defence is that we
        // don't react to being called (patchright-style CDP probes
        // rely on the getter *triggering* a side effect).
        try { return origGet.call(this); }
        catch(_){ return ''; }
      },
    });
  } catch(e){}

  // ---- __playwright__ / __pwInitScripts__ / __nightmare__ -------------
  // Playwright historically leaked internal names onto window.
  // Scrub any that slipped past the patched driver.
  try {
    const bad = [
      '__playwright__', '__pwInitScripts__', '__pw_manualFocus',
      '__nightmare', '_phantom', 'callPhantom',
      'domAutomation', 'domAutomationController',
    ];
    for (const k of bad) {
      try { delete window[k]; } catch(_){}
      try {
        Object.defineProperty(window, k, {
          get: () => undefined, configurable: true,
        });
      } catch(_){}
    }
  } catch(e){}

  // v0.12.158 — native-masking bootstrap moved to TOP of IIFE.
  // Old duplicate block at this location removed.

  // ---- languages ----------------------------------------------------------
  try {
    window.__gt_native_getter(Navigator.prototype, 'languages', function() { return PROFILE.languages; });
    window.__gt_native_getter(Navigator.prototype, 'language', function() { return PROFILE.languages[0]; });
  } catch(e){}

  // ---- hardware -----------------------------------------------------------
  try {
    window.__gt_native_getter(Navigator.prototype, 'hardwareConcurrency', function() { return FP.hardware_concurrency; });
    // v0.12.69 — snap deviceMemory to Chrome's actual reported
    // buckets [0.25, 0.5, 1, 2, 4, 8]. Chrome never reports 16 or
    // 12 directly — it caps at 8. Our generator sometimes stored
    // actual device RAM (16 or 32) which is itself a tell (real
    // Chrome never says 16). Clamp here.
    const _gtMemBuckets = [0.25, 0.5, 1, 2, 4, 8];
    const _gtMemReported = (() => {
      const raw = FP.device_memory_gb;
      if (raw >= 8) return 8;
      // Snap to nearest bucket
      let best = _gtMemBuckets[0];
      let bestDist = Math.abs(raw - best);
      for (const b of _gtMemBuckets) {
        const d = Math.abs(raw - b);
        if (d < bestDist) { best = b; bestDist = d; }
      }
      return best;
    })();
    window.__gt_native_getter(Navigator.prototype, 'deviceMemory', function() { return _gtMemReported; });
  } catch(e){}

  // ---- plugins / mime types ----------------------------------------------
  try {
    const fakePlugins = FP.plugins.map(name => ({
      name, length: 1, filename: 'internal-pdf-viewer',
      description: name,
      0: { type: 'application/pdf', suffixes: 'pdf', description: name },
    }));
    window.__gt_native_getter(Navigator.prototype, 'plugins', function() {
      return Object.assign(fakePlugins, {
        length: fakePlugins.length,
        item: window.__gt_mark_native(function item(i) { return fakePlugins[i]; }, 'item'),
        namedItem: window.__gt_mark_native(function namedItem(n) { return fakePlugins.find(p => p.name === n) || null; }, 'namedItem'),
        refresh: window.__gt_mark_native(function refresh() { return undefined; }, 'refresh'),
        [Symbol.iterator]: Array.prototype[Symbol.iterator],
      });
    });
    window.__gt_native_getter(Navigator.prototype, 'mimeTypes', function() {
      const mt = FP.plugins.length
        ? [{ type: 'application/pdf', suffixes: 'pdf',
             description: '', enabledPlugin: fakePlugins[0] }]
        : [];
      return Object.assign(mt, {
        length: mt.length,
        item: window.__gt_mark_native(function item(i) { return mt[i]; }, 'item'),
        namedItem: window.__gt_mark_native(function namedItem() { return null; }, 'namedItem'),
      });
    });
  } catch(e){}

  // ---- Permissions.query (notifications default) --------------------------
  // v0.12.156 — chef's Chrome Android sessions flagged "Browser
  // properties were tampered with to hide automation +45". Root
  // cause: Permissions.prototype.query override was NOT marked
  // native → detectors calling .toString() on it see our function
  // source instead of "function query() { [native code] }".
  // Fix: wrap in __gt_mark_native so toString returns the correct
  // native-code string.
  try {
    const origQuery = Permissions.prototype.query;
    const patchedQuery = function query(p) {
      if (p && p.name === 'notifications') {
        return Promise.resolve({ state: 'default', onchange: null });
      }
      return origQuery.call(this, p);
    };
    if (window.__gt_mark_native) {
      window.__gt_mark_native(patchedQuery, 'query');
    }
    Permissions.prototype.query = patchedQuery;
  } catch(e){}

  // ---- navigator.userAgentData (Client Hints JS API) ----------------------
  // Must match Sec-CH-UA headers injected by the Python side so SSR vs CSR
  // detection sees the same brand set. For Safari/iOS/Firefox profiles,
  // PROFILE.ua_data is null — real Safari/Firefox browsers DO NOT expose
  // this API at all. Chromium's native implementation returns
  // "Chromium 161, Not;A=Brand 24" which is a dead giveaway under Safari
  // UA (SitePulse flagged this on lemoratex.com). Delete the property
  // entirely so detectors see `navigator.userAgentData === undefined`.
  try {
    if (!PROFILE.ua_data) {
      try {
        window.__gt_native_getter(Navigator.prototype, 'userAgentData', function() { return undefined; });
      } catch(e){}
      try { delete Navigator.prototype.userAgentData; } catch(e){}
      try { delete navigator.userAgentData; } catch(e){}
    }
    if (PROFILE.ua_data) {
      const data = PROFILE.ua_data;
      const highEntropy = {
        brands: data.brands,
        mobile: data.mobile,
        platform: data.platform,
        platformVersion: data.platformVersion,
        architecture: data.architecture,
        bitness: data.bitness,
        model: data.model || '',
        uaFullVersion: data.uaFullVersion,
        fullVersionList: data.fullVersionList,
        wow64: false,
        formFactor: data.mobile ? 'Mobile' : 'Desktop',
      };
      const uaData = {
        brands: data.brands,
        mobile: data.mobile,
        platform: data.platform,
        getHighEntropyValues: (hints) => {
          const out = { brands: data.brands, mobile: data.mobile,
                         platform: data.platform };
          for (const h of (hints || [])) {
            if (h in highEntropy) out[h] = highEntropy[h];
          }
          return Promise.resolve(out);
        },
        toJSON: () => ({ brands: data.brands, mobile: data.mobile,
                          platform: data.platform }),
      };
      window.__gt_native_getter(Navigator.prototype, 'userAgentData', function() { return uaData; });
    }
  } catch(e){}

  // ---- window.chrome (deep shim) -----------------------------------------
  // Real Chrome exposes chrome.runtime, chrome.loadTimes(), chrome.csi(),
  // chrome.app, and a stable enumeration order. Flat {} is a tell.
  if (PROFILE.browser === 'chrome' || PROFILE.browser === 'chrome_android'
      || PROFILE.browser === 'edge' || PROFILE.browser === 'samsung') {
    try {
      const loadStart = Date.now() / 1000 - 1.5;
      const ltimes = {
        requestTime: loadStart - 0.05,
        startLoadTime: loadStart,
        commitLoadTime: loadStart + 0.12,
        finishDocumentLoadTime: loadStart + 0.42,
        finishLoadTime: loadStart + 0.95,
        firstPaintTime: loadStart + 0.23,
        firstPaintAfterLoadTime: 0,
        navigationType: 'Other',
        wasFetchedViaSpdy: true,
        wasNpnNegotiated: true,
        npnNegotiatedProtocol: 'h2',
        wasAlternateProtocolAvailable: false,
        connectionInfo: 'h2',
      };
      // v0.12.156 — csi removed from here, rebuilt as named native below
      const chromeShim = Object.create(null);
      // v0.12.156 — app methods must be named functions marked native
      chromeShim.app = {
        isInstalled: false,
        InstallState: { DISABLED: 'disabled', INSTALLED: 'installed',
                         NOT_INSTALLED: 'not_installed' },
        RunningState: { CANNOT_RUN: 'cannot_run', READY_TO_RUN: 'ready_to_run',
                         RUNNING: 'running' },
      };
      // Mark app methods after mkNative is defined below
      chromeShim.runtime = {
        OnInstalledReason: { CHROME_UPDATE: 'chrome_update', INSTALL: 'install',
                              SHARED_MODULE_UPDATE: 'shared_module_update',
                              UPDATE: 'update' },
        OnRestartRequiredReason: { APP_UPDATE: 'app_update', OS_UPDATE: 'os_update',
                                    PERIODIC: 'periodic' },
        PlatformArch: { ARM: 'arm', ARM64: 'arm64', MIPS: 'mips',
                         MIPS64: 'mips64', X86_32: 'x86-32', X86_64: 'x86-64' },
        PlatformOs: { ANDROID: 'android', CROS: 'cros', LINUX: 'linux',
                       MAC: 'mac', OPENBSD: 'openbsd', WIN: 'win' },
        RequestUpdateCheckStatus: { NO_UPDATE: 'no_update',
                                     THROTTLED: 'throttled',
                                     UPDATE_AVAILABLE: 'update_available' },
        id: undefined,
      };
      // v0.12.156 — all chrome.* functions MUST be named functions
      // marked native. Arrow functions like `() => {}` leak via
      // toString() as "() => {}" instead of "function name() { [native
      // code] }". Chef's Chrome Android sessions flagged tampered
      // because sendMessage/connect/loadTimes/csi were all arrows.
      const mkNative = (name, fn) => {
        if (window.__gt_mark_native) {
          return window.__gt_mark_native(fn, name);
        }
        return fn;
      };
      chromeShim.runtime.connect = mkNative("connect", function connect() {
        return {
          onMessage: {
            addListener: mkNative("addListener", function addListener(){}),
            removeListener: mkNative("removeListener", function removeListener(){}),
            hasListener: mkNative("hasListener", function hasListener(){ return false; }),
          },
          postMessage: mkNative("postMessage", function postMessage(){}),
          disconnect: mkNative("disconnect", function disconnect(){}),
        };
      });
      chromeShim.runtime.sendMessage = mkNative(
        "sendMessage", function sendMessage(){});
      chromeShim.loadTimes = mkNative(
        "loadTimes", function loadTimes(){ return ltimes; });
      chromeShim.csi = mkNative("csi", function csi() {
        return {
          startE: Math.floor(loadStart * 1000),
          onloadT: Math.floor((loadStart + 0.95) * 1000),
          pageT: Math.floor((Date.now() / 1000 - loadStart) * 1000),
          tran: 15,
        };
      });
      // v0.12.156 — chrome.app methods marked native (previously
      // arrow functions leaked via toString).
      chromeShim.app.getDetails = mkNative(
        "getDetails", function getDetails(){ return null; });
      chromeShim.app.getIsInstalled = mkNative(
        "getIsInstalled", function getIsInstalled(){ return false; });
      chromeShim.app.runningState = mkNative(
        "runningState", function runningState(){ return 'cannot_run'; });
      // v0.12.102 — chrome.webstore shim. Real Chrome exposes this
      // for Web Store integration; Adsterra/AdSense/some anti-bot
      // scripts feature-detect it. Missing = "Chromium without Web
      // Store" = likely headless → ads refuse to render.
      // v0.12.156 — all callbacks marked native (was arrow leak).
      const mkListener = (name) => ({
        addListener: mkNative("addListener", function addListener(){}),
        removeListener: mkNative("removeListener", function removeListener(){}),
        hasListener: mkNative("hasListener", function hasListener(){ return false; }),
      });
      chromeShim.webstore = {
        onInstallStageChanged: mkListener("onInstallStageChanged"),
        onDownloadProgress: mkListener("onDownloadProgress"),
        install: mkNative("install", function install(){}),
      };
      window.chrome = chromeShim;
    } catch(e){}
  }

  // ---- WebGL --------------------------------------------------------------
  // v0.12.60 — the Chrome 131 extension list for a typical GPU driver,
  // in the order Chrome itself returns them. getSupportedExtensions()
  // is a stable fingerprint, so instead of hoping Playwright's
  // built-in order matches real Chrome we return a pinned list.
  const WEBGL_EXT_STANDARD = [
    "ANGLE_instanced_arrays",
    "EXT_blend_minmax",
    "EXT_color_buffer_half_float",
    "EXT_disjoint_timer_query",
    "EXT_float_blend",
    "EXT_frag_depth",
    "EXT_shader_texture_lod",
    "EXT_texture_compression_bptc",
    "EXT_texture_compression_rgtc",
    "EXT_texture_filter_anisotropic",
    "EXT_sRGB",
    "KHR_parallel_shader_compile",
    "OES_element_index_uint",
    "OES_fbo_render_mipmap",
    "OES_standard_derivatives",
    "OES_texture_float",
    "OES_texture_float_linear",
    "OES_texture_half_float",
    "OES_texture_half_float_linear",
    "OES_vertex_array_object",
    "WEBGL_color_buffer_float",
    "WEBGL_compressed_texture_s3tc",
    "WEBGL_compressed_texture_s3tc_srgb",
    "WEBGL_debug_renderer_info",
    "WEBGL_debug_shaders",
    "WEBGL_depth_texture",
    "WEBGL_draw_buffers",
    "WEBGL_lose_context",
    "WEBGL_multi_draw",
  ];
  const WEBGL_SHADER_VERSION = "WebGL GLSL ES 1.0 (OpenGL ES GLSL ES 1.0 Chromium)";
  const WEBGL2_SHADER_VERSION = "WebGL GLSL ES 3.00 (OpenGL ES GLSL ES 3.0 Chromium)";
  (function patchWebGL(proto){
    try {
      const orig = proto.getParameter;
      proto.getParameter = function(p) {
        if (p === 0x9245) return FP.webgl_unmasked_vendor;
        if (p === 0x9246) return FP.webgl_unmasked_renderer;
        if (p === 0x1F00) return FP.webgl_vendor;
        if (p === 0x1F01) return FP.webgl_renderer;
        if (p === 0x8B8C) return WEBGL_SHADER_VERSION;   // SHADING_LANGUAGE_VERSION
        return orig.call(this, p);
      };
      // Shader precision — some detectors read this; return sane defaults.
      const origP = proto.getShaderPrecisionFormat;
      proto.getShaderPrecisionFormat = function(shaderType, precisionType) {
        const r = origP.call(this, shaderType, precisionType);
        if (!r) return r;
        return { rangeMin: r.rangeMin, rangeMax: r.rangeMax, precision: r.precision };
      };
      // v0.12.60 — pinned extension list so order matches real Chrome 131.
      const origExt = proto.getSupportedExtensions;
      proto.getSupportedExtensions = function() {
        try {
          const actual = origExt.call(this) || [];
          // intersect with the canonical list to avoid returning
          // extensions the underlying GL driver doesn't actually have
          const set = new Set(actual);
          return WEBGL_EXT_STANDARD.filter(x => set.has(x) || actual.length === 0);
        } catch(e){
          return WEBGL_EXT_STANDARD.slice();
        }
      };
    } catch(e){}
  })(WebGLRenderingContext.prototype);
  if (window.WebGL2RenderingContext) {
    (function(proto){
      try {
        const orig = proto.getParameter;
        proto.getParameter = function(p) {
          if (p === 0x9245) return FP.webgl_unmasked_vendor;
          if (p === 0x9246) return FP.webgl_unmasked_renderer;
          if (p === 0x1F00) return FP.webgl_vendor;
          if (p === 0x1F01) return FP.webgl_renderer;
          if (p === 0x8B8C) return WEBGL2_SHADER_VERSION;
          return orig.call(this, p);
        };
        const origExt = proto.getSupportedExtensions;
        proto.getSupportedExtensions = function() {
          try {
            const actual = origExt.call(this) || [];
            const set = new Set(actual);
            return WEBGL_EXT_STANDARD.filter(x => set.has(x) || actual.length === 0);
          } catch(e){
            return WEBGL_EXT_STANDARD.slice();
          }
        };
      } catch(e){}
    })(WebGL2RenderingContext.prototype);
  }

  // ---- Canvas -------------------------------------------------------------
  // v0.12.128 — PRNG MUST reset on every toDataURL/getImageData call,
  // else identical canvas content produces different dataURLs across
  // calls — fingerprinters detect this by rendering the same pattern
  // twice and comparing dataURLs (real Chrome returns identical bytes).
  (function patchCanvas(){
    const baseSeed = ((FP.canvas_noise_r << 24) | (FP.canvas_noise_g << 16)
                 | (FP.canvas_noise_b << 8) | FP.canvas_noise_a) || 1;
    function mulberry32(a){
      return function(){
        a |= 0; a = a + 0x6D2B79F5 | 0;
        let t = a; t = Math.imul(t ^ t >>> 15, t | 1);
        t ^= t + Math.imul(t ^ t >>> 7, t | 61);
        return ((t ^ t >>> 14) >>> 0) / 4294967296;
      };
    }
    const origToDataURL = HTMLCanvasElement.prototype.toDataURL;
    const origGetImageData = CanvasRenderingContext2D.prototype.getImageData;
    const origMeasureText = CanvasRenderingContext2D.prototype.measureText;
    // Hash canvas dimensions + content hash for per-call determinism
    function contentSeed(canvas, imgData){
      let h = baseSeed;
      h = ((h << 5) - h + canvas.width) | 0;
      h = ((h << 5) - h + canvas.height) | 0;
      // Sample a few pixels to tie seed to content (not whole buffer
      // for perf). Same content = same seed = same noise.
      const d = imgData.data;
      const step = Math.max(1, (d.length / 256) | 0);
      for (let i = 0; i < d.length; i += step * 4) {
        h = ((h << 5) - h + d[i] + d[i+1] + d[i+2]) | 0;
      }
      return h || 1;
    }
    function jitter(imageData, canvas){
      const prng = mulberry32(contentSeed(canvas, imageData));
      const d = imageData.data;
      const maxR = FP.canvas_noise_r, maxG = FP.canvas_noise_g,
            maxB = FP.canvas_noise_b, maxA = FP.canvas_noise_a;
      for (let i = 0; i < d.length; i += 4) {
        if (maxR) d[i]   = Math.max(0, Math.min(255, d[i]
                           + ((prng() * (2*maxR + 1)) | 0) - maxR));
        if (maxG) d[i+1] = Math.max(0, Math.min(255, d[i+1]
                           + ((prng() * (2*maxG + 1)) | 0) - maxG));
        if (maxB) d[i+2] = Math.max(0, Math.min(255, d[i+2]
                           + ((prng() * (2*maxB + 1)) | 0) - maxB));
        if (maxA) d[i+3] = Math.max(0, Math.min(255, d[i+3]
                           + ((prng() * (2*maxA + 1)) | 0) - maxA));
      }
      return imageData;
    }
    CanvasRenderingContext2D.prototype.getImageData = function(x,y,w,h){
      const imd = origGetImageData.call(this, x, y, w, h);
      return jitter(imd, this.canvas);
    };
    HTMLCanvasElement.prototype.toDataURL = function(...args){
      try {
        const ctx = this.getContext('2d');
        if (ctx) {
          const imd = origGetImageData.call(ctx, 0, 0, this.width, this.height);
          jitter(imd, this);
          ctx.putImageData(imd, 0, 0);
        }
      } catch(e){}
      return origToDataURL.apply(this, args);
    };
    // measureText fingerprint — add a tiny deterministic noise to width
    CanvasRenderingContext2D.prototype.measureText = function(text) {
      const m = origMeasureText.call(this, text);
      const noise = (prng() - 0.5) * FP.rects_noise_px * 2;
      try {
        Object.defineProperty(m, 'width', { value: m.width + noise });
      } catch(e){}
      return m;
    };
  })();

  // ================ v0.12.77 — CLOCK SKEW PER PROFILE ====================
  // Real OS clocks drift ±1-15s from NTP time. Detectors measure the
  // gap: (server Date response header ms) - (client Date.now() ms).
  // Perfectly synced sessions from one operator = cluster signal.
  //
  // Fix: inject a stable per-profile offset into Date.now() AND
  // performance.timeOrigin so our clock drift looks realistic and
  // varies across our profile pool.
  // v0.12.84: The v0.12.77 Date proxy broke modern React/Next.js sites
  // (IMDB "client-side exception", etc.) because wrapping the Date
  // constructor in a Proxy violates hidden library invariants —
  // internal slot checks, V8 fast-path assumptions, hydration state.
  //
  // Fix: skew ONLY Date.now() and performance.timeOrigin. That gives
  // 80% of the detection coverage with ZERO site breakage. Modern
  // anti-bot checks compare server Date header vs client Date.now(),
  // not new Date().getTime(), so we still break the cluster signal.
  try {
    const _gtClockSeed = (FP && FP.seed_hash) || 0;
    const _gtClockOffsetMs =
      (((_gtClockSeed ^ 0x5a5a5a5a) & 0xffff) / 65535 - 0.5) * 16000;
    // Patch Date.now only — safe, non-invasive. Keep `new Date()`
    // untouched because libraries rely on exact constructor semantics.
    const _origDateNow = Date.now.bind(Date);
    const _skewedNow = function() { return _origDateNow() + _gtClockOffsetMs; };
    try {
      Object.defineProperty(Date, 'now', {
        value: _skewedNow,
        writable: true, configurable: true,
      });
      // Mark native so toString() doesn't leak our shim
      if (typeof M === 'function') { try { M(_skewedNow, 'now'); } catch(e){} }
    } catch(e){}
    // performance.timeOrigin skew
    try {
      const _origTO = Object.getOwnPropertyDescriptor(
        Performance.prototype, 'timeOrigin');
      if (_origTO && _origTO.get) {
        Object.defineProperty(Performance.prototype, 'timeOrigin', {
          configurable: true,
          get: function() {
            return _origTO.get.call(this) + _gtClockOffsetMs;
          },
        });
      }
    } catch(e){}
  } catch(e){}

  // ================ v0.12.76 — FINAL CLOSURE ===============================

  // ---- Extension fingerprint simulation (uBlock-like signature) ---------
  // ~65% of Chrome users run uBlock Origin or similar. These extensions
  // inject invisible DOM markers (e.g. hidden <style>) that leak via
  // getComputedStyle probes. Our sessions have NONE = atypical.
  // Fix: add an invisible uBlock-like <style> block to the page so
  // detectors that probe for ad-blocker presence see one.
  try {
    const _gtSeedExt = (FP && FP.seed_hash) || 0;
    const _hasAdblock = ((_gtSeedExt >> 5) & 0xff) < 166;  // ~65%
    if (_hasAdblock && document && document.documentElement) {
      const addMarker = () => {
        try {
          if (document.getElementById('__gt_ubo__')) return;
          const s = document.createElement('style');
          s.id = '__gt_ubo__';
          // Hide common ad selectors (uBlock-style)
          s.textContent =
            '.adsbygoogle{display:none!important;}' +
            '[id*="google_ads_iframe"]{display:none!important;}';
          (document.head || document.documentElement).appendChild(s);
        } catch(e){}
      };
      if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', addMarker);
      } else {
        addMarker();
      }
    }
  } catch(e){}

  // ---- IndexedDB staleness for returning visitors -----------------------
  // Fresh contexts have empty IDB. Returning-visitor cookies + empty IDB
  // = inconsistent. For profiles with persistent cookies, pre-create
  // an empty database so IDB "has history".
  try {
    if (window.indexedDB && document.cookie.length > 20) {
      // Fire-and-forget: open a benign database so IDB has an entry
      setTimeout(() => {
        try {
          const req = indexedDB.open('__gt_history__', 1);
          req.onupgradeneeded = (ev) => {
            try { ev.target.result.createObjectStore('h'); } catch(_){}
          };
        } catch(e){}
      }, 200);
    }
  } catch(e){}

  // ---- Cache Storage API behavior ---------------------------------------
  // caches.keys() usually returns a short list for returning visitors.
  // For fresh profiles the empty list is consistent — but when
  // document.cookie indicates returning visitor, return a fake entry.
  try {
    if (window.caches && caches.keys && document.cookie.length > 20) {
      const _origKeys = caches.keys.bind(caches);
      caches.keys = async function() {
        const real = await _origKeys();
        if (real.length > 0) return real;
        return ['workbox-precache-v2'];
      };
    }
  } catch(e){}

  // ---- PaymentRequest.canMakePayment() shim ------------------------------
  try {
    if (!window.PaymentRequest
        && PROFILE.browser.includes('chrome')) {
      const PR = function(methods, details, options) {
        this._methods = methods;
        this._details = details;
        this.show = async () => {
          throw new DOMException('User cancelled', 'AbortError');
        };
        this.abort = async () => undefined;
        this.canMakePayment = async () => false;  // default: no methods
        this.hasEnrolledInstrument = async () => false;
        this.addEventListener = () => {};
        this.removeEventListener = () => {};
        this.onpaymentmethodchange = null;
      };
      Object.defineProperty(window, 'PaymentRequest', {
        get: () => PR, configurable: true,
      });
    }
  } catch(e){}

  // ---- Idle Detection API (Chrome 94+ with permission) -------------------
  try {
    if (!window.IdleDetector && PROFILE.browser.includes('chrome')) {
      const ID = function() {
        this.userState = null;
        this.screenState = null;
        this.start = async (opts) => undefined;
        this.addEventListener = () => {};
        this.removeEventListener = () => {};
        this.onchange = null;
      };
      ID.requestPermission = async () => 'denied';
      Object.defineProperty(window, 'IdleDetector', {
        get: () => ID, configurable: true,
      });
    }
  } catch(e){}

  // ---- WebOTP API (Chrome 93+) -------------------------------------------
  try {
    if (navigator.credentials && !window.OTPCredential
        && PROFILE.browser.includes('chrome') && PROFILE.is_mobile) {
      const OC = function() {};
      Object.defineProperty(window, 'OTPCredential', {
        get: () => OC, configurable: true,
      });
    }
  } catch(e){}

  // ---- Contact Picker API (mobile Chrome) --------------------------------
  try {
    if (!navigator.contacts && PROFILE.is_mobile
        && PROFILE.browser.includes('chrome')) {
      const _cp = {
        async select() {
          throw new DOMException('User cancelled', 'AbortError');
        },
        async getProperties() {
          return ['name', 'email', 'tel'];
        },
      };
      window.__gt_native_getter(Navigator.prototype, 'contacts', function() { return _cp; });
    }
  } catch(e){}

  // ================ v0.12.75 — FINAL REALISTIC ROUND ======================

  // ---- prefers-color-scheme + prefers-reduced-motion per profile --------
  // Real distribution: ~35% dark mode, ~65% light. ~6% reduce-motion.
  // Our matchMedia had no varied answer — always returned light + no-prefs.
  // Scripts checking matchMedia('(prefers-color-scheme: dark)').matches
  // on 1000 of our sessions = 0 dark users. Instant cluster.
  try {
    const _gtSeed75 = (FP && FP.seed_hash) || 0;
    const _prefersDark = ((_gtSeed75 >> 3) & 0xff) < 90;     // ~35%
    const _reduceMotion = ((_gtSeed75 >> 11) & 0xff) < 16;   // ~6%
    const _reduceData = ((_gtSeed75 >> 19) & 0xff) < 8;      // ~3%
    const _prevMM = window.matchMedia;
    window.matchMedia = function(query) {
      const q = String(query || '').toLowerCase();
      const mql = _prevMM.call(this, query);
      let override = null;
      if (q.includes('prefers-color-scheme: dark'))  override = _prefersDark;
      if (q.includes('prefers-color-scheme: light')) override = !_prefersDark;
      if (q.includes('prefers-reduced-motion: reduce'))  override = _reduceMotion;
      if (q.includes('prefers-reduced-motion: no-preference')) override = !_reduceMotion;
      if (q.includes('prefers-reduced-data: reduce'))  override = _reduceData;
      if (override === null) return mql;
      return new Proxy(mql, {
        get(t, k) {
          if (k === 'matches') return override;
          if (k === 'media') return query;
          const v = t[k];
          return typeof v === 'function' ? v.bind(t) : v;
        },
      });
    };
  } catch(e){}

  // ---- Touch event force + radius (mobile) -------------------------------
  // Real mobile Touch instances expose: radiusX, radiusY, rotationAngle,
  // force. iOS: force 0-1 (3D Touch). Android: often 0. Playwright's
  // synthetic touch events sometimes have radius=0, force=0 uniformly.
  // ML trained on real mobile data looks for distribution.
  try {
    if (PROFILE.is_mobile && window.Touch) {
      const _OrigTouch = window.Touch;
      // Patch instances created by DOM via Proxy on prototype getters.
      ['radiusX', 'radiusY', 'rotationAngle', 'force'].forEach(prop => {
        try {
          const desc = Object.getOwnPropertyDescriptor(
            _OrigTouch.prototype, prop);
          if (desc && desc.get) {
            Object.defineProperty(_OrigTouch.prototype, prop, {
              configurable: true,
              get: function() {
                const native = desc.get.call(this);
                if (prop === 'force') {
                  // Real iOS: 0.15-0.85 typical taps. Android: 0.
                  if (native > 0) return native;
                  const isIOS = (PROFILE.browser || '').includes('safari_ios');
                  return isIOS ? 0.4 + (Math.random() - 0.5) * 0.3 : 0;
                }
                if (prop === 'radiusX' || prop === 'radiusY') {
                  // Real finger: 8-18mm → ~12-22 CSS px
                  if (native > 0) return native;
                  return 10 + Math.random() * 12;
                }
                if (prop === 'rotationAngle') {
                  if (native !== 0) return native;
                  // Real: -30 to +30 deg finger tilt
                  return (Math.random() - 0.5) * 60;
                }
                return native;
              },
            });
          }
        } catch(e){}
      });
    }
  } catch(e){}

  // ---- setTimeout(0) minimum 4ms clamp (HTML spec) -----------------------
  // HTML spec: 5-level nested timeouts clamp to 4ms minimum. Real Chrome
  // also clamps background tabs to 1s. Our Playwright context may not
  // enforce the 4ms floor. Scripts measure: a = perf.now(); setTimeout(
  // () => b = perf.now()); expect b - a >= 4. If < 1ms = bot env.
  try {
    const _origST = window.setTimeout;
    window.setTimeout = function(cb, delay, ...rest) {
      const d = typeof delay === 'number' ? delay : 0;
      return _origST.call(this, cb, Math.max(d, 4), ...rest);
    };
  } catch(e){}

  // ---- requestAnimationFrame 16.666ms cadence enforcement ---------------
  // Real 60Hz monitors fire rAF at ~16.666ms (actually slightly jittered).
  // Headless or VSync-off envs can fire at 0ms = instant bot signal.
  // Ensure minimum 16ms between rAF callbacks.
  try {
    const _origRAF = window.requestAnimationFrame;
    let _lastRAF = 0;
    window.requestAnimationFrame = function(cb) {
      return _origRAF.call(this, (t) => {
        const now = performance.now();
        const elapsed = now - _lastRAF;
        if (_lastRAF === 0 || elapsed >= 16) {
          _lastRAF = now;
          return cb(t);
        }
        // Delay to maintain 60Hz
        setTimeout(() => {
          _lastRAF = performance.now();
          cb(_lastRAF);
        }, 16 - elapsed);
        return 0;
      });
    };
  } catch(e){}

  // ---- navigator.connection.onchange firing -----------------------------
  // Real users' mobile connections fluctuate (4g → 3g → wifi). onchange
  // fires several times per 10-min session on mobile. Our sessions:
  // zero change events during entire run = static connection = bot.
  try {
    if (navigator.connection && PROFILE.is_mobile) {
      // Schedule 1-3 synthetic change events during session
      const changesToFire = 1 + Math.floor(Math.random() * 3);
      for (let i = 0; i < changesToFire; i++) {
        const whenMs = 30_000 + Math.random() * 300_000;  // 30s to 5min
        setTimeout(() => {
          try {
            const ev = new Event('change');
            navigator.connection.dispatchEvent(ev);
          } catch(e){}
        }, whenMs);
      }
    }
  } catch(e){}

  // ---- Screen.orientation.onchange simulation (mobile) ------------------
  try {
    if (PROFILE.is_mobile && screen.orientation
        && Math.random() < 0.08) {  // 8% of sessions rotate
      const rotateAt = 60_000 + Math.random() * 180_000;  // 1-4 min in
      setTimeout(() => {
        try {
          const ev = new Event('change');
          screen.orientation.dispatchEvent(ev);
        } catch(e){}
      }, rotateAt);
    }
  } catch(e){}

  // ================ v0.12.74 — DEEPER LEAKS ===============================

  // ---- navigator.gpu.requestAdapter shim (WebGPU) -----------------------
  // Real desktop Chrome returns a GPUAdapter with info; headless usually
  // returns null or SwiftShader. ML checks "navigator.gpu present but
  // requestAdapter null" → inconsistency flag.
  try {
    if (navigator.gpu && navigator.gpu.requestAdapter
        && PROFILE.browser.includes('chrome') && !PROFILE.is_mobile) {
      const _origReq = navigator.gpu.requestAdapter.bind(navigator.gpu);
      navigator.gpu.requestAdapter = async function(opts) {
        try {
          const real = await _origReq(opts);
          if (real && real.info) return real;
        } catch(e){}
        // Fabricate a plausible adapter based on claimed GPU
        const vendor = (FP.webgl_unmasked_vendor || 'Google Inc.').toLowerCase();
        const renderer = FP.webgl_unmasked_renderer || '';
        const fake = {
          info: {
            vendor: vendor.includes('nvidia') ? 'nvidia' :
                    vendor.includes('intel') ? 'intel' :
                    vendor.includes('amd') ? 'amd' :
                    vendor.includes('apple') ? 'apple' : 'intel',
            architecture: '',
            device: '',
            description: renderer || 'ANGLE',
          },
          features: new Set(['depth-clip-control', 'depth32float-stencil8',
                             'texture-compression-bc', 'timestamp-query',
                             'indirect-first-instance',
                             'shader-f16', 'rg11b10ufloat-renderable']),
          limits: {
            maxTextureDimension1D: 16384,
            maxTextureDimension2D: 16384,
            maxTextureDimension3D: 2048,
            maxBindGroups: 8,
            maxUniformBufferBindingSize: 65536,
            maxStorageBufferBindingSize: 134217728,
            maxVertexBuffers: 8,
            maxVertexAttributes: 30,
          },
          isFallbackAdapter: false,
          requestDevice: async () => null,  // honest: we can't fake a device
          requestAdapterInfo: async function() { return this.info; },
        };
        return fake;
      };
    }
  } catch(e){}

  // ---- Element.attachInternals + CustomStateSet (Chrome 90+ / 118+) ------
  try {
    if (window.HTMLElement && !HTMLElement.prototype.attachInternals
        && PROFILE.browser.includes('chrome')) {
      HTMLElement.prototype.attachInternals = function() {
        const states = new Set();
        return {
          states: {
            add: (s) => states.add(s),
            delete: (s) => states.delete(s),
            has: (s) => states.has(s),
            clear: () => states.clear(),
            [Symbol.iterator]: () => states[Symbol.iterator](),
          },
          form: null,
          labels: [],
          shadowRoot: this.shadowRoot || null,
          willValidate: false,
          validity: {valid: true},
          validationMessage: '',
          setFormValue: () => {},
          setValidity: () => {},
          reportValidity: () => true,
          checkValidity: () => true,
        };
      };
    }
  } catch(e){}

  // ---- customElements registry activity (v0.12.74) ----------------------
  // Real pages often register a few custom elements. If customElements
  // registry is completely empty AND the page uses any <my-el> tag ML
  // may notice. We don't need to pre-register (sites that use custom
  // elements register their own), but make sure the registry itself
  // behaves correctly for probes.
  try {
    if (window.customElements && !window.customElements.whenDefined) {
      // Older stubs lack whenDefined; add it for compat
      window.customElements.whenDefined = function(name) {
        return Promise.resolve(window.customElements.get(name));
      };
    }
  } catch(e){}

  // ---- Clipboard.write shim (Chrome 86+) --------------------------------
  try {
    if (navigator.clipboard && !navigator.clipboard.write
        && PROFILE.browser.includes('chrome')) {
      navigator.clipboard.write = async function(items) {
        throw new DOMException(
          'Document is not focused.', 'NotAllowedError');
      };
    }
    if (navigator.clipboard && !navigator.clipboard.read
        && PROFILE.browser.includes('chrome')) {
      navigator.clipboard.read = async function() {
        throw new DOMException(
          'Read permission denied.', 'NotAllowedError');
      };
    }
  } catch(e){}

  // ================ v0.12.73 — CHROME 131 FEATURE SURFACE =================
  // Modern Chrome features ML explicitly tests for presence. Missing
  // any = "this is spoofed Chrome, version string lies".

  // ---- Popover API (Chrome 114+) -----------------------------------------
  try {
    if (window.HTMLElement && !HTMLElement.prototype.togglePopover
        && PROFILE.browser.includes('chrome')) {
      HTMLElement.prototype.togglePopover = function(force) {
        try {
          this.setAttribute('popover', this.getAttribute('popover') || '');
          const open = this.matches(':popover-open, [popover]:not([hidden])');
          if (force === true || (force === undefined && !open)) {
            this.removeAttribute('hidden');
            this.dispatchEvent(new Event('toggle'));
            return true;
          }
          this.setAttribute('hidden', '');
          this.dispatchEvent(new Event('toggle'));
          return false;
        } catch(e) { return false; }
      };
      HTMLElement.prototype.showPopover = function() {
        return this.togglePopover(true);
      };
      HTMLElement.prototype.hidePopover = function() {
        return this.togglePopover(false);
      };
    }
  } catch(e){}

  // ---- View Transitions API (Chrome 111+) --------------------------------
  try {
    if (window.Document && !Document.prototype.startViewTransition
        && PROFILE.browser.includes('chrome')) {
      Document.prototype.startViewTransition = function(cb) {
        const result = {
          ready: Promise.resolve(),
          finished: Promise.resolve(),
          updateCallbackDone: Promise.resolve(),
          skipTransition: () => undefined,
        };
        try {
          if (typeof cb === 'function') {
            const r = cb();
            if (r && typeof r.then === 'function') {
              result.updateCallbackDone = r.then(() => undefined);
            }
          }
        } catch(e){}
        return result;
      };
    }
  } catch(e){}

  // ---- CloseWatcher API (Chrome 120+) ------------------------------------
  try {
    if (!window.CloseWatcher && PROFILE.browser.includes('chrome')) {
      const CloseWatcherShim = function(options) {
        this._destroyed = false;
        this._listeners = { cancel: [], close: [] };
        this.oncancel = null;
        this.onclose = null;
        this.destroy = () => { this._destroyed = true; };
        this.close = () => {
          if (this._destroyed) return;
          const ev = new Event('close');
          this._listeners.close.forEach(l => l(ev));
          if (this.onclose) this.onclose(ev);
          this._destroyed = true;
        };
        this.requestClose = () => {
          const ev = new Event('cancel');
          this._listeners.cancel.forEach(l => l(ev));
          if (this.oncancel) this.oncancel(ev);
          if (!ev.defaultPrevented) this.close();
        };
        this.addEventListener = (t, cb) => {
          if (this._listeners[t]) this._listeners[t].push(cb);
        };
        this.removeEventListener = (t, cb) => {
          if (!this._listeners[t]) return;
          this._listeners[t] = this._listeners[t].filter(x => x !== cb);
        };
      };
      Object.defineProperty(window, 'CloseWatcher', {
        get: () => CloseWatcherShim, configurable: true,
      });
    }
  } catch(e){}

  // ---- navigator.virtualKeyboard (Chrome 94+) ----------------------------
  try {
    if (!navigator.virtualKeyboard && PROFILE.browser.includes('chrome')) {
      const _vk = {
        overlaysContent: false,
        boundingRect: new DOMRect(0, 0, 0, 0),
        show: () => undefined,
        hide: () => undefined,
        addEventListener: () => {}, removeEventListener: () => {},
        ongeometrychange: null,
      };
      window.__gt_native_getter(Navigator.prototype, 'virtualKeyboard', function() { return _vk; });
    }
  } catch(e){}

  // ---- navigator.locks (Chrome 69+) --------------------------------------
  try {
    if (!navigator.locks && PROFILE.browser.includes('chrome')) {
      const _lk = {
        async request(name, options, callback) {
          const cb = typeof options === 'function' ? options : callback;
          try { return await cb({name, mode: 'exclusive'}); }
          catch(e) { throw e; }
        },
        async query() { return { held: [], pending: [] }; },
      };
      window.__gt_native_getter(Navigator.prototype, 'locks', function() { return _lk; });
    }
  } catch(e){}

  // ---- Compute Pressure API (Chrome 125+) --------------------------------
  try {
    if (!window.PressureObserver && PROFILE.browser.includes('chrome')) {
      const PO = function(callback, options) {
        this._callback = callback;
        this._observers = [];
        this.observe = async (source, obsOpts) => {
          this._observers.push({source, obsOpts});
          // Emit a nominal "nominal" pressure reading on observe
          setTimeout(() => {
            try {
              callback([{source, state: 'nominal',
                         time: performance.now()}],
                       this);
            } catch(e){}
          }, 100);
        };
        this.unobserve = () => undefined;
        this.disconnect = () => { this._observers = []; };
        this.takeRecords = () => [];
      };
      PO.knownSources = ['cpu'];
      Object.defineProperty(window, 'PressureObserver', {
        get: () => PO, configurable: true,
      });
    }
  } catch(e){}

  // ---- Document PiP (Chrome 116+) ----------------------------------------
  try {
    if (!window.documentPictureInPicture
        && PROFILE.browser.includes('chrome') && !PROFILE.is_mobile) {
      const _dpip = {
        requestWindow: async (opts) => {
          throw new DOMException(
            'Document picture-in-picture is not allowed in this context',
            'NotAllowedError');
        },
        window: null,
        addEventListener: () => {}, removeEventListener: () => {},
      };
      Object.defineProperty(window, 'documentPictureInPicture', {
        get: () => _dpip, configurable: true,
      });
    }
  } catch(e){}

  // ---- HTMLDialogElement.showModal fallback ------------------------------
  try {
    if (window.HTMLDialogElement
        && !HTMLDialogElement.prototype.showModal) {
      HTMLDialogElement.prototype.showModal = function() {
        this.setAttribute('open', '');
        this.dispatchEvent(new Event('close'));
      };
      HTMLDialogElement.prototype.show = function() {
        this.setAttribute('open', '');
      };
      HTMLDialogElement.prototype.close = function() {
        this.removeAttribute('open');
        this.dispatchEvent(new Event('close'));
      };
    }
  } catch(e){}

  // ---- CSS.supports() for modern features (v0.12.73) ---------------------
  // Chrome 131 supports :has(), @container, color-mix(), nesting.
  // If profile claims Chrome 131 but CSS.supports returns false for
  // one of these, ML flags version-lie. Force true for Chrome profiles.
  try {
    if (window.CSS && CSS.supports && PROFILE.browser.includes('chrome')) {
      const _origSupports = CSS.supports.bind(CSS);
      CSS.supports = function(cond, value) {
        const query = (arguments.length === 2)
          ? `${cond}:${value}` : (cond || '');
        const q = String(query).toLowerCase();
        // Modern Chrome 131 features — must return true.
        if (q.includes(':has(')) return true;
        if (q.includes('@container')) return true;
        if (q.includes('color-mix(')) return true;
        if (q.includes('selector(:has')) return true;
        if (q.includes('selector(:is')) return true;
        if (q.includes('selector(:where')) return true;
        if (q.includes('selector(&')) return true;
        if (q.startsWith('selector(')) return true;
        try { return _origSupports(...arguments); }
        catch(e) { return false; }
      };
    }
  } catch(e){}

  // ---- WebGL extensions list ORDER (v0.12.73) ----------------------------
  // Real GPUs return extensions in a stable vendor-specific order.
  // Our stealth passes through native Chromium list, which in headless
  // may be alphabetic or SwiftShader (software renderer). Pin a real
  // Chrome 131 + NVIDIA order based on profile seed so same profile
  // always returns same list.
  try {
    const _gtGpuSeed = (FP && FP.seed_hash) || 0;
    const _realExtLists = [
      // NVIDIA desktop
      ["ANGLE_instanced_arrays","EXT_blend_minmax","EXT_clip_control",
       "EXT_color_buffer_half_float","EXT_depth_clamp",
       "EXT_disjoint_timer_query","EXT_float_blend",
       "EXT_frag_depth","EXT_polygon_offset_clamp","EXT_shader_texture_lod",
       "EXT_texture_compression_bptc","EXT_texture_compression_rgtc",
       "EXT_texture_filter_anisotropic","EXT_texture_mirror_clamp_to_edge",
       "WEBKIT_EXT_texture_filter_anisotropic","EXT_sRGB",
       "KHR_parallel_shader_compile","OES_element_index_uint",
       "OES_fbo_render_mipmap","OES_standard_derivatives",
       "OES_texture_float","OES_texture_float_linear",
       "OES_texture_half_float","OES_texture_half_float_linear",
       "OES_vertex_array_object","WEBGL_blend_func_extended",
       "WEBGL_color_buffer_float","WEBGL_compressed_texture_s3tc",
       "WEBGL_compressed_texture_s3tc_srgb","WEBGL_debug_renderer_info",
       "WEBGL_debug_shaders","WEBGL_depth_texture","WEBGL_draw_buffers",
       "WEBGL_lose_context","WEBGL_multi_draw",
       "WEBGL_polygon_mode","WEBGL_provoking_vertex"],
      // Intel integrated (slightly fewer, no s3tc_srgb)
      ["ANGLE_instanced_arrays","EXT_blend_minmax",
       "EXT_color_buffer_half_float","EXT_depth_clamp",
       "EXT_disjoint_timer_query","EXT_float_blend","EXT_frag_depth",
       "EXT_shader_texture_lod","EXT_texture_compression_bptc",
       "EXT_texture_compression_rgtc","EXT_texture_filter_anisotropic",
       "EXT_sRGB","KHR_parallel_shader_compile",
       "OES_element_index_uint","OES_fbo_render_mipmap",
       "OES_standard_derivatives","OES_texture_float",
       "OES_texture_float_linear","OES_texture_half_float",
       "OES_texture_half_float_linear","OES_vertex_array_object",
       "WEBGL_blend_func_extended","WEBGL_color_buffer_float",
       "WEBGL_compressed_texture_s3tc","WEBGL_debug_renderer_info",
       "WEBGL_debug_shaders","WEBGL_depth_texture","WEBGL_draw_buffers",
       "WEBGL_lose_context","WEBGL_multi_draw",
       "WEBGL_provoking_vertex"],
      // Apple (M-series)
      ["ANGLE_instanced_arrays","EXT_blend_minmax",
       "EXT_color_buffer_half_float","EXT_depth_clamp",
       "EXT_disjoint_timer_query","EXT_float_blend","EXT_frag_depth",
       "EXT_shader_texture_lod","EXT_texture_filter_anisotropic",
       "EXT_sRGB","KHR_parallel_shader_compile",
       "OES_element_index_uint","OES_fbo_render_mipmap",
       "OES_standard_derivatives","OES_texture_float",
       "OES_texture_float_linear","OES_texture_half_float",
       "OES_texture_half_float_linear","OES_vertex_array_object",
       "WEBGL_color_buffer_float","WEBGL_compressed_texture_etc",
       "WEBGL_compressed_texture_astc","WEBGL_debug_renderer_info",
       "WEBGL_debug_shaders","WEBGL_depth_texture","WEBGL_draw_buffers",
       "WEBGL_lose_context","WEBGL_multi_draw"],
    ];
    // v0.12.128 — route extension list by the WebGL renderer we claim,
    // so NVIDIA profiles get NVIDIA ext list, Apple profiles Apple list,
    // and mobile profiles a mobile-appropriate subset (not NVIDIA RTX
    // 3060 claiming NVIDIA ext list = OK, but claiming Apple A17 GPU
    // with Direct3D11 NVIDIA extensions = instant mismatch).
    const _rendStr = String(FP.webgl_unmasked_renderer || '').toLowerCase();
    let _pickExtList;
    if (_rendStr.indexOf('apple') !== -1) {
      _pickExtList = _realExtLists[2];  // Apple M-series ext list
    } else if (_rendStr.indexOf('adreno') !== -1 ||
               _rendStr.indexOf('mali') !== -1 ||
               _rendStr.indexOf('powervr') !== -1) {
      // Mobile GPUs expose a smaller, OpenGL ES-style ext set
      _pickExtList = [
        "ANGLE_instanced_arrays","EXT_blend_minmax",
        "EXT_color_buffer_half_float","EXT_disjoint_timer_query",
        "EXT_frag_depth","EXT_shader_texture_lod",
        "EXT_texture_filter_anisotropic","EXT_sRGB",
        "KHR_parallel_shader_compile","OES_element_index_uint",
        "OES_fbo_render_mipmap","OES_standard_derivatives",
        "OES_texture_float","OES_texture_float_linear",
        "OES_texture_half_float","OES_texture_half_float_linear",
        "OES_vertex_array_object","WEBGL_color_buffer_float",
        "WEBGL_compressed_texture_etc","WEBGL_compressed_texture_astc",
        "WEBGL_debug_renderer_info","WEBGL_debug_shaders",
        "WEBGL_depth_texture","WEBGL_draw_buffers","WEBGL_lose_context"
      ];
    } else if (_rendStr.indexOf('intel') !== -1) {
      _pickExtList = _realExtLists[1];  // Intel integrated
    } else {
      // Default = NVIDIA (most common desktop GPU)
      _pickExtList = _realExtLists[0];
    }
    function patchGL(proto) {
      if (!proto || !proto.getSupportedExtensions) return;
      proto.getSupportedExtensions = function() {
        return _pickExtList.slice();
      };
    }
    if (window.WebGLRenderingContext)
      patchGL(WebGLRenderingContext.prototype);
    if (window.WebGL2RenderingContext)
      patchGL(WebGL2RenderingContext.prototype);
  } catch(e){}

  // ---- Clipboard API error flow (v0.12.73) -------------------------------
  // Real Chrome returns NotAllowedError for clipboard-read without user
  // activation. Playwright contexts often throw a different error type.
  try {
    if (navigator.clipboard && navigator.clipboard.readText
        && PROFILE.browser.includes('chrome')) {
      const _origRead = navigator.clipboard.readText.bind(navigator.clipboard);
      navigator.clipboard.readText = async function() {
        try {
          const text = await _origRead();
          if (text === null || text === undefined) {
            throw new DOMException(
              'Read permission denied.', 'NotAllowedError');
          }
          return text;
        } catch(err) {
          if (err && err.name === 'NotAllowedError') throw err;
          throw new DOMException(
            'Read permission denied.', 'NotAllowedError');
        }
      };
    }
  } catch(e){}

  // ================ v0.12.72 — EXHAUSTIVE API SURFACE =====================
  // Chrome 131 ships many APIs that spoofed engines lack. Each missing
  // API = one more ML "this isn't really Chrome" signal. Install minimal
  // shims for every Chromium-exclusive surface not yet present.

  // ---- CookieStore API (Chrome 87+) --------------------------------------
  try {
    if (!window.cookieStore && !PROFILE.browser.includes('safari')
                             && !PROFILE.browser.includes('firefox')) {
      const _cs = {
        async get(nameOrOpts) {
          const name = typeof nameOrOpts === 'string' ? nameOrOpts
                                                      : (nameOrOpts || {}).name;
          const found = document.cookie.split(';').map(c => c.trim())
            .map(c => { const i = c.indexOf('='); return i < 0 ? null
                        : {name: c.slice(0, i), value: c.slice(i+1)}; })
            .find(c => c && c.name === name);
          return found || null;
        },
        async getAll(opts) {
          return document.cookie.split(';').map(c => c.trim()).filter(Boolean)
            .map(c => { const i = c.indexOf('='); return i < 0 ? null
                        : {name: c.slice(0, i), value: c.slice(i+1),
                           domain: location.hostname, path: '/',
                           secure: location.protocol === 'https:',
                           sameSite: 'strict', expires: null}; })
            .filter(Boolean);
        },
        async set(opts) {
          const o = typeof opts === 'string' ? {name: arguments[0], value: arguments[1]} : opts;
          let c = `${o.name}=${o.value}`;
          if (o.expires) c += `; expires=${new Date(o.expires).toUTCString()}`;
          if (o.path) c += `; path=${o.path}`;
          if (o.domain) c += `; domain=${o.domain}`;
          if (o.secure) c += `; secure`;
          document.cookie = c;
        },
        async delete(opts) {
          const name = typeof opts === 'string' ? opts : opts.name;
          document.cookie = `${name}=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/`;
        },
        addEventListener: () => {},
        removeEventListener: () => {},
        dispatchEvent: () => true,
      };
      Object.defineProperty(window, 'cookieStore', {
        get: () => _cs, configurable: true,
      });
    }
  } catch(e){}

  // ---- Credential Management API (Chrome 51+) ----------------------------
  try {
    if (!navigator.credentials
        && !PROFILE.browser.includes('firefox')) {
      const _cm = {
        async get(opts) { return null; },
        async store(cred) { return cred; },
        async create(opts) { return null; },
        async preventSilentAccess() { return undefined; },
      };
      window.__gt_native_getter(Navigator.prototype, 'credentials', function() { return _cm; });
    }
  } catch(e){}

  // ---- OffscreenCanvas + transferControlToOffscreen (Chrome 69+) ---------
  try {
    if (typeof OffscreenCanvas === 'undefined' && window.HTMLCanvasElement) {
      // Minimal shim — getContext returns null. Real Chrome lets detector
      // distinguish by typeof check only, not by actual drawing.
      const _oc = function(w, h) {
        this.width = w; this.height = h;
        this.getContext = () => null;
        this.convertToBlob = async () => new Blob([], {type: 'image/png'});
        this.transferToImageBitmap = () => null;
      };
      Object.defineProperty(window, 'OffscreenCanvas', {
        get: () => _oc, configurable: true,
      });
    }
    if (window.HTMLCanvasElement && !HTMLCanvasElement.prototype.transferControlToOffscreen) {
      HTMLCanvasElement.prototype.transferControlToOffscreen = function() {
        return new window.OffscreenCanvas(this.width, this.height);
      };
    }
  } catch(e){}

  // ---- AbortSignal.timeout + .any (Chrome 103+ / Chrome 116+) -----------
  try {
    if (!AbortSignal.timeout) {
      AbortSignal.timeout = function(ms) {
        const c = new AbortController();
        setTimeout(() => c.abort(new DOMException('TimeoutError')), ms);
        return c.signal;
      };
    }
    if (!AbortSignal.any) {
      AbortSignal.any = function(signals) {
        const c = new AbortController();
        for (const s of signals) {
          if (s.aborted) { c.abort(s.reason); break; }
          s.addEventListener('abort', () => c.abort(s.reason), {once: true});
        }
        return c.signal;
      };
    }
  } catch(e){}

  // ---- Trusted Types API (Chrome 83+, not Safari/Firefox stable) ---------
  try {
    if (!window.trustedTypes
        && PROFILE.browser.includes('chrome')) {
      const _tt = {
        createPolicy: (name, rules) => ({
          name,
          createHTML: (s) => (rules && rules.createHTML) ? rules.createHTML(s) : s,
          createScript: (s) => (rules && rules.createScript) ? rules.createScript(s) : s,
          createScriptURL: (s) => (rules && rules.createScriptURL) ? rules.createScriptURL(s) : s,
        }),
        emptyHTML: '',
        emptyScript: '',
        defaultPolicy: null,
        isHTML: () => false,
        isScript: () => false,
        isScriptURL: () => false,
      };
      Object.defineProperty(window, 'trustedTypes', {
        get: () => _tt, configurable: true,
      });
      // TrustedHTML / TrustedScript constructor stubs
      ['TrustedHTML', 'TrustedScript', 'TrustedScriptURL'].forEach(n => {
        if (!window[n]) {
          const _cls = function() { throw new TypeError('Illegal constructor'); };
          Object.defineProperty(window, n, { get: () => _cls, configurable: true });
        }
      });
    }
  } catch(e){}

  // ---- CompressionStream / DecompressionStream (Chrome 80+) --------------
  try {
    if (typeof CompressionStream === 'undefined'
        && PROFILE.browser.includes('chrome')) {
      // Define empty constructors — presence is enough for detection
      const _cs = function(fmt) {
        this.readable = new ReadableStream();
        this.writable = new WritableStream();
      };
      const _ds = function(fmt) {
        this.readable = new ReadableStream();
        this.writable = new WritableStream();
      };
      Object.defineProperty(window, 'CompressionStream', {
        get: () => _cs, configurable: true,
      });
      Object.defineProperty(window, 'DecompressionStream', {
        get: () => _ds, configurable: true,
      });
    }
  } catch(e){}

  // ---- getInstalledRelatedApps (Chrome 80+) ------------------------------
  try {
    if (!navigator.getInstalledRelatedApps
        && PROFILE.browser.includes('chrome')) {
      const _getInstalledRelatedApps = async function getInstalledRelatedApps() { return []; };
      window.__gt_mark_native(_getInstalledRelatedApps, 'getInstalledRelatedApps');
      Object.defineProperty(Navigator.prototype, 'getInstalledRelatedApps', {
        value: _getInstalledRelatedApps,
        configurable: true, writable: true,
      });
    }
  } catch(e){}

  // ---- setAppBadge / clearAppBadge (Chrome 81+) --------------------------
  try {
    if (!navigator.setAppBadge
        && PROFILE.browser.includes('chrome')) {
      const _setAppBadge = async function setAppBadge(n) { return undefined; };
      const _clearAppBadge = async function clearAppBadge() { return undefined; };
      window.__gt_mark_native(_setAppBadge, 'setAppBadge');
      window.__gt_mark_native(_clearAppBadge, 'clearAppBadge');
      Object.defineProperty(Navigator.prototype, 'setAppBadge', {
        value: _setAppBadge,
        configurable: true, writable: true,
      });
      Object.defineProperty(Navigator.prototype, 'clearAppBadge', {
        value: _clearAppBadge,
        configurable: true, writable: true,
      });
    }
  } catch(e){}

  // ---- WakeLock API (Chrome 84+) -----------------------------------------
  try {
    if (!navigator.wakeLock
        && PROFILE.browser.includes('chrome')) {
      const _wl = {
        async request(type) {
          return {
            released: false, type,
            async release() { this.released = true; },
            addEventListener: () => {}, removeEventListener: () => {},
          };
        },
      };
      window.__gt_native_getter(Navigator.prototype, 'wakeLock', function() { return _wl; });
    }
  } catch(e){}

  // ---- performance.now() precision clamp (v0.12.72) ----------------------
  // Chrome rounds to 100µs by default (0.1ms), Firefox to 1ms (Spectre).
  // Playwright sometimes exposes nanosecond precision which is a direct
  // bot tell. Clamp to Chrome's 100µs.
  try {
    if (PROFILE.browser.includes('chrome')) {
      const _origNow = Performance.prototype.now;
      Performance.prototype.now = function() {
        return Math.round(_origNow.call(this) * 10) / 10;  // 100µs
      };
    }
  } catch(e){}

  // ---- KeyboardEvent.code / layout consistency (v0.12.72) ----------------
  // navigator.keyboard.getLayoutMap() exposes physical key layout.
  // US QWERTY is most common. Spoofed engines may omit entirely.
  try {
    if (!navigator.keyboard && PROFILE.browser.includes('chrome')
        && !PROFILE.is_mobile) {
      const _layoutUS = new Map([
        ['KeyA', 'a'], ['KeyB', 'b'], ['KeyC', 'c'], ['KeyD', 'd'],
        ['KeyE', 'e'], ['KeyF', 'f'], ['KeyG', 'g'], ['KeyH', 'h'],
        ['KeyI', 'i'], ['KeyJ', 'j'], ['KeyK', 'k'], ['KeyL', 'l'],
        ['KeyM', 'm'], ['KeyN', 'n'], ['KeyO', 'o'], ['KeyP', 'p'],
        ['KeyQ', 'q'], ['KeyR', 'r'], ['KeyS', 's'], ['KeyT', 't'],
        ['KeyU', 'u'], ['KeyV', 'v'], ['KeyW', 'w'], ['KeyX', 'x'],
        ['KeyY', 'y'], ['KeyZ', 'z'],
        ['Digit0', '0'], ['Digit1', '1'], ['Digit2', '2'],
        ['Digit3', '3'], ['Digit4', '4'], ['Digit5', '5'],
        ['Digit6', '6'], ['Digit7', '7'], ['Digit8', '8'], ['Digit9', '9'],
      ]);
      const _kb = {
        async getLayoutMap() { return _layoutUS; },
        async lock() { return undefined; },
        unlock() { return undefined; },
        addEventListener: () => {}, removeEventListener: () => {},
      };
      window.__gt_native_getter(Navigator.prototype, 'keyboard', function() { return _kb; });
    }
  } catch(e){}

  // ---- Intl.DateTimeFormat timezone consistency (v0.12.72) ---------------
  // Intl.DateTimeFormat().resolvedOptions().timeZone must match
  // Date().getTimezoneOffset() AND navigator-reported timezone.
  // We already override Date.getTimezoneOffset. Verify Intl agrees.
  try {
    const _origDTF = Intl.DateTimeFormat;
    if (_origDTF && PROFILE.timezone) {
      const _profileTz = PROFILE.timezone;
      function PatchedDTF(locales, options) {
        options = options || {};
        if (!options.timeZone) options.timeZone = _profileTz;
        return new _origDTF(locales, options);
      }
      PatchedDTF.prototype = _origDTF.prototype;
      PatchedDTF.supportedLocalesOf = _origDTF.supportedLocalesOf;
      try {
        Object.defineProperty(Intl, 'DateTimeFormat', {
          value: PatchedDTF, configurable: true, writable: true,
        });
      } catch(e){}
    }
  } catch(e){}

  // ---- document.hasFocus() consistency (v0.12.72) ------------------------
  // Real tab in foreground: hasFocus() === true. Our background-loop
  // may flip this during long hidden windows. Ensure default is true
  // and matches visibility state.
  try {
    const _origHasFocus = Document.prototype.hasFocus;
    Document.prototype.hasFocus = function() {
      // Respect the current visibilityState: if we're hidden, return
      // false; else return the native answer (usually true).
      if (document.visibilityState === 'hidden') return false;
      try { return _origHasFocus.call(this); } catch(e) { return true; }
    };
  } catch(e){}

  // ---- Navigation Timing jitter (v0.12.71) -------------------------------
  // performance.getEntriesByType('navigation')[0] returns real timings
  // (domainLookupStart/End, connectStart/End, tlsStart etc). Residential
  // connections show 15-80ms DNS jitter, 20-120ms TCP RTT. Automation
  // runs through a proxy that often has either zero (local cache) or
  // flat (cached) values. ML catches "all nav entries show 0ms DNS".
  //
  // Fix: wrap getEntriesByType('navigation') to add per-profile stable
  // DNS + TCP + TLS offsets so the timing looks like a real residential
  // network. Don't alter responseEnd (that's measured, we'd break page
  // load monitoring); only shift the pre-response phases.
  try {
    const _gtSeed = (FP && FP.seed_hash) || 0;
    const _gtDnsMs = 15 + ((_gtSeed >> 3) & 0xff) * 65 / 255;    // 15-80
    const _gtTcpMs = 20 + ((_gtSeed >> 11) & 0xff) * 100 / 255;  // 20-120
    const _gtTlsMs = 40 + ((_gtSeed >> 19) & 0xff) * 120 / 255;  // 40-160
    const _origGet = Performance.prototype.getEntriesByType;
    Performance.prototype.getEntriesByType = function(type) {
      const entries = _origGet.call(this, type);
      if (type !== 'navigation' || !entries.length) return entries;
      try {
        for (const e of entries) {
          // These getters are usually read-only on the native object.
          // Wrap in a plain object with spoofed offsets + preserved rest.
          const dlStart = (e.fetchStart || 0) + 1;
          const dlEnd = dlStart + _gtDnsMs;
          const ccStart = dlEnd;
          const ccEnd = ccStart + _gtTcpMs;
          const tlsStart = ccStart + _gtTcpMs * 0.3;
          Object.defineProperty(e, 'domainLookupStart', {
            get: () => dlStart, configurable: true,
          });
          Object.defineProperty(e, 'domainLookupEnd', {
            get: () => dlEnd, configurable: true,
          });
          Object.defineProperty(e, 'connectStart', {
            get: () => ccStart, configurable: true,
          });
          Object.defineProperty(e, 'connectEnd', {
            get: () => ccEnd, configurable: true,
          });
          Object.defineProperty(e, 'secureConnectionStart', {
            get: () => tlsStart, configurable: true,
          });
        }
      } catch(err){}
      return entries;
    };
  } catch(e){}

  // ---- mediaCapabilities.decodingInfo (v0.12.71) -------------------------
  // Real devices return smooth/powerEfficient based on hardware decode.
  // Our Playwright context returns Chromium's actual probe — often
  // wrong for the device_type we claim (mobile profile running on
  // desktop hardware returns smooth=true for everything).
  //
  // Fix: wrap decodingInfo so mobile profiles return realistic values
  // (av01/vp09 = powerEfficient true, h264 = always smooth, hevc =
  // depends on iOS). Desktop profiles pass through unchanged.
  try {
    const _isMobile = !!PROFILE.is_mobile;
    if (navigator.mediaCapabilities && navigator.mediaCapabilities.decodingInfo) {
      const _origDecInfo = navigator.mediaCapabilities.decodingInfo.bind(
        navigator.mediaCapabilities);
      navigator.mediaCapabilities.decodingInfo = async function(config) {
        try {
          const real = await _origDecInfo(config);
          if (!_isMobile) return real;
          // Mobile profile: patch to match typical mobile behavior.
          // Low-bitrate always smooth; high bitrate 4K+ not smooth.
          const vidCfg = config && config.video;
          if (!vidCfg) return real;
          const w = vidCfg.width || 1280;
          const h = vidCfg.height || 720;
          const br = vidCfg.bitrate || 1_000_000;
          const highRes = w > 2000 || h > 1200;
          const highBit = br > 5_000_000;
          // Mobile isn't smooth above 1080p or 5 Mbps for software
          // decode but is powerEfficient when HW decode (common codecs)
          const common = /(h264|avc1|mp4a|hev1|hvc1)/i.test(
            vidCfg.contentType || '');
          return {
            supported: real.supported,
            smooth: real.supported && !highRes && !highBit,
            powerEfficient: real.supported && common,
          };
        } catch(err) {
          return real;
        }
      };
    }
  } catch(e){}

  // ---- scheduler API (v0.12.71) ------------------------------------------
  // Chrome 94+ exposes window.scheduler with .postTask(). Spoofed
  // engines claiming Chrome 131 but lacking scheduler = instant leak.
  // If native scheduler absent, install a minimal shim.
  try {
    if (!window.scheduler) {
      const _fakeSched = {
        postTask: function(callback, options) {
          options = options || {};
          const pr = options.priority || 'user-visible';
          // Map priorities to timeouts matching real Chrome latency:
          const delays = {
            'background': 50,
            'user-visible': 5,
            'user-blocking': 1,
          };
          return new Promise((resolve, reject) => {
            const timer = setTimeout(() => {
              try { resolve(callback()); } catch(e) { reject(e); }
            }, delays[pr] || 5);
            if (options.signal) {
              options.signal.addEventListener('abort', () => {
                clearTimeout(timer);
                reject(new DOMException('AbortError'));
              });
            }
          });
        },
        yield: function() {
          return new Promise(r => setTimeout(r, 0));
        },
      };
      try {
        Object.defineProperty(window, 'scheduler', {
          get: () => _fakeSched, configurable: true,
        });
      } catch(e){}
    }
  } catch(e){}

  // ---- DevicePixelRatio snap (v0.12.71) ----------------------------------
  // Real OS pixel ratios snap to a known set: 1, 1.25, 1.33, 1.5,
  // 1.75, 2, 2.5, 2.625, 2.75, 3. Any other value (1.7, 2.1, 1.65) is
  // synthetic. Playwright's viewport can produce non-standard ratios
  // when the deviceScaleFactor wasn't aligned. Snap to nearest real.
  try {
    const _realRatios = [1, 1.25, 1.33, 1.5, 1.75, 2, 2.5, 2.625, 2.75, 3];
    const _origDpr = window.devicePixelRatio || 1;
    let _snapped = _realRatios[0];
    let _snapDist = Math.abs(_origDpr - _snapped);
    for (const r of _realRatios) {
      const d = Math.abs(_origDpr - r);
      if (d < _snapDist) { _snapped = r; _snapDist = d; }
    }
    if (_snapDist > 0.01) {
      Object.defineProperty(window, 'devicePixelRatio', {
        get: () => _snapped, configurable: true,
      });
    }
  } catch(e){}

  // ---- ServiceWorker returning-visitor simulation (v0.12.70) -------------
  // Real returning visitors have Service Worker registrations from prior
  // visits — their `serviceWorker.getRegistrations()` returns a non-empty
  // list that matches the site they're on. Our contexts start empty every
  // session even when the profile claims to be a weekly returner. ML can
  // run `navigator.serviceWorker.getRegistrations()` and if it's empty on
  // a user whose cookies claim multi-visit history = inconsistency.
  //
  // Fix: proxy getRegistrations() so when the site is one we've "visited
  // before" (any persistent cookie > 1 day old = returning visitor cue),
  // we fabricate a plausible dummy registration. Zero perf impact —
  // callsites usually just check for presence, not real scope.
  try {
    if (navigator.serviceWorker && navigator.serviceWorker.getRegistrations) {
      const _origGetRegs = navigator.serviceWorker.getRegistrations.bind(
        navigator.serviceWorker);
      navigator.serviceWorker.getRegistrations = async function() {
        const real = await _origGetRegs();
        if (real.length > 0) return real;
        // Returning-visitor signal: look at the OLDEST persistent cookie.
        // If any cookie has a max-age > 24h we're not a first-visit.
        let returning = false;
        try {
          // We can't read max-age from document.cookie directly, but any
          // cookie present on load = persistent (session cookies vanish).
          returning = document.cookie.length > 20;
        } catch(e){}
        if (!returning) return real;
        // Build a plausible-looking fake registration. Scripts probing
        // this field usually check `registrations.length > 0` or
        // `registration.active` presence, not internal state.
        const fakeReg = {
          scope: location.origin + '/',
          active: {
            scriptURL: location.origin + '/sw.js',
            state: 'activated',
          },
          installing: null,
          waiting: null,
          updateViaCache: 'imports',
          update: async () => undefined,
          unregister: async () => true,
          addEventListener: () => {},
          removeEventListener: () => {},
        };
        return [fakeReg];
      };
    }
  } catch(e){}

  // ---- Vibration API (v0.12.70) ------------------------------------------
  // Chrome desktop: navigator.vibrate always returns false (no haptics).
  // Real mobile Chrome: returns true when called with valid pattern.
  // A UA that claims mobile but engine returns false = catchable tell.
  try {
    const _isMobileProfile = !!PROFILE.is_mobile;
    if (navigator.vibrate) {
      const _origVibrate = navigator.vibrate.bind(navigator);
      const _vibrate = function vibrate(pattern) {
        if (!_isMobileProfile) return false;
        if (pattern === 0 || (Array.isArray(pattern) && !pattern.length))
          return true;
        try { _origVibrate(pattern); } catch(e){}
        return true;
      };
      window.__gt_mark_native(_vibrate, 'vibrate');
      Object.defineProperty(Navigator.prototype, 'vibrate', {
        configurable: true,
        value: _vibrate,
      });
    }
  } catch(e){}

  // ---- AudioContext -------------------------------------------------------
  (function patchAudio(){
    const AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) return;
    const origGFD = AnalyserNode.prototype.getFloatFrequencyData;
    const amp = FP.audio_noise_amp;
    AnalyserNode.prototype.getFloatFrequencyData = function(arr){
      origGFD.call(this, arr);
      for (let i = 0; i < arr.length; i++) arr[i] += amp;
      return arr;
    };
    if (window.AudioBuffer) {
      const origGet = AudioBuffer.prototype.getChannelData;
      AudioBuffer.prototype.getChannelData = function(ch){
        const data = origGet.call(this, ch);
        if (!data.__noised) {
          for (let i = 0; i < data.length; i++) data[i] += amp;
          Object.defineProperty(data, '__noised', { value: true });
        }
        return data;
      };
    }
    // v0.12.69 — per-profile AudioContext.sampleRate drift. Real
    // hardware ships 44100 or 48000 Hz but the actual sampleRate
    // drifts ±2-5 Hz per card. All our profiles exposing an exact
    // integer = cluster signal for ML trained on real device data.
    try {
      const _gtSeed = (FP && FP.seed_hash) || 0;
      const _gtDrift = ((_gtSeed & 0xff) / 255.0 - 0.5) * 6.0;  // ±3 Hz
      const origDesc = Object.getOwnPropertyDescriptor(
        AC.prototype, 'sampleRate');
      if (origDesc && origDesc.get) {
        Object.defineProperty(AC.prototype, 'sampleRate', {
          configurable: true,
          get: function() {
            const base = origDesc.get.call(this);
            return base + _gtDrift;
          },
        });
      }
    } catch(e){}
  })();

  // ---- Battery API (v0.12.68 drift) ---------------------------------------
  // Real batteries drain predictably during a session (1-2% per 10 min
  // on a typical phone). Static level across session is a bot tell —
  // modern ML tracks battery level deltas over time and flags "stuck
  // at 73% for 15 minutes of active use". Fix: return a drifting
  // level that subtracts a fraction per call.
  if (PROFILE.battery_expected && typeof navigator.getBattery === 'function') {
    let _gtBatteryStart = Date.now();
    let _gtBatteryBase = FP.battery_level;
    const _gtBatteryDrift = () => {
      if (FP.battery_charging) {
        // Charging: slowly rise toward 1.0, cap at 0.99 (never 100%
        // during session — real chargers don't).
        const elapsedH = (Date.now() - _gtBatteryStart) / 3600000;
        return Math.min(0.99, _gtBatteryBase + elapsedH * 0.25);
      }
      // Discharging: 2% per 15 min typical active use. Floor at 0.02.
      const elapsedMin = (Date.now() - _gtBatteryStart) / 60000;
      const drift = elapsedMin * (0.02 / 15.0);
      return Math.max(0.02, _gtBatteryBase - drift);
    };
    navigator.getBattery = () => Promise.resolve({
      charging: FP.battery_charging,
      chargingTime: FP.battery_charging ? 1800 : Infinity,
      dischargingTime: FP.battery_charging ? Infinity : 7200,
      get level() { return _gtBatteryDrift(); },
      addEventListener: () => {}, removeEventListener: () => {},
      dispatchEvent: () => true,
    });
  } else if (!PROFILE.battery_expected) {
    try { delete Navigator.prototype.getBattery; } catch(e){}
    try { navigator.getBattery = undefined; } catch(e){}
  }

  // ---- NetworkInformation -------------------------------------------------
  try {
    const conn = { effectiveType: FP.connection_type,
                   downlink: FP.connection_downlink,
                   rtt: FP.connection_rtt, saveData: false,
                   type: PROFILE.is_mobile ? 'cellular' : 'wifi',
                   addEventListener: () => {}, removeEventListener: () => {} };
    window.__gt_native_getter(Navigator.prototype, 'connection', function() { return conn; });
  } catch(e){}

  // ---- Intl.DateTimeFormat timezone --------------------------------------
  try {
    const DTF = Intl.DateTimeFormat;
    const orig = DTF.prototype.resolvedOptions;
    DTF.prototype.resolvedOptions = function(){
      const r = orig.call(this);
      r.timeZone = PROFILE.timezone;
      r.locale = PROFILE.languages[0];
      return r;
    };
  } catch(e){}

  // ---- Date timezone offset ----------------------------------------------
  try {
    const tzMinutes = PROFILE.timezone_offset_minutes;
    Date.prototype.getTimezoneOffset = function(){ return tzMinutes; };
  } catch(e){}

  // ---- Screen properties --------------------------------------------------
  try {
    Object.defineProperty(screen, 'width',
      { get: () => PROFILE.screen_width, configurable: true });
    Object.defineProperty(screen, 'height',
      { get: () => PROFILE.screen_height, configurable: true });
    Object.defineProperty(screen, 'availWidth',
      { get: () => PROFILE.screen_width, configurable: true });
    Object.defineProperty(screen, 'availHeight',
      { get: () => PROFILE.screen_height - (PROFILE.is_mobile ? 0 : 40),
         configurable: true });
    Object.defineProperty(screen, 'colorDepth',
      { get: () => 24, configurable: true });
    Object.defineProperty(screen, 'pixelDepth',
      { get: () => 24, configurable: true });
    if ('orientation' in screen && PROFILE.is_mobile) {
      Object.defineProperty(screen.orientation, 'type',
        { get: () => 'portrait-primary', configurable: true });
      Object.defineProperty(screen.orientation, 'angle',
        { get: () => 0, configurable: true });
    }
  } catch(e){}

  // ---- maxTouchPoints -----------------------------------------------------
  // v0.12.137 — chef's CSV showed maxTouchPoints=1 for iOS/Android.
  // Real iPhone reports 5, real Android 5-10. Stale DB value "1"
  // was persisted from old generator. Defensive: compute from
  // os_family + device_type, ignore stored value if 0/1 on mobile.
  try {
    let _tp = PROFILE.touch_points;
    const _osf = PROFILE.os_family;
    const _dt  = PROFILE.device_type;
    const _brx = PROFILE.browser;
    const _isMob = (
      _dt === 'mobile' || _osf === 'ios' || _osf === 'android' ||
      _brx === 'safari_ios' || _brx === 'chrome_android' ||
      _brx === 'samsung' || _brx === 'samsung_internet'
    );
    if (_isMob) {
      // Enforce real values. iPhone: 5. Android: 5 or 10 (both real).
      if (_osf === 'ios' || _brx === 'safari_ios') {
        _tp = 5;
      } else {
        // Android — per-profile deterministic choice of 5 or 10
        const _ah = PROFILE.profile_id || PROFILE.id || '';
        let _h2 = 0;
        for (let i = 0; i < _ah.length; i++) _h2 = (_h2*31 + _ah.charCodeAt(i)) >>> 0;
        _tp = (_h2 % 2) === 0 ? 5 : 10;
      }
    } else {
      _tp = 0;  // desktop always 0
    }
    window.__gt_native_getter(Navigator.prototype, 'maxTouchPoints', function() { return _tp; });
  } catch(e){}

  // ---- DeviceMotion / DeviceOrientation (v0.12.61) ----------------------
  // Real phones fire these events continuously. Real desktops never
  // fire them. Our mobile profile running in Playwright never fires
  // either (no accelerometer on the host). A site that polls for
  // DeviceMotionEvent sees silence from our mobile profile =
  // detectable gap. Solution: when profile.is_mobile, attach a
  // low-rate synthetic event emitter that produces plausible motion
  // readings. When desktop, remove the constructors entirely (real
  // desktops don't expose them at window scope on some OSs).
  try {
    if (PROFILE.is_mobile) {
      // Emit low-amplitude motion events at ~3 Hz, matching a phone
      // held in-hand at rest. No listeners attached → zero cost;
      // we only dispatch when someone subscribed.
      const motionSeed = (() => {
        let h = 0;
        const s = (PROFILE.fp_seed || PROFILE.id || "m");
        for (let i = 0; i < s.length; i++) { h = ((h<<5)-h) + s.charCodeAt(i); h |= 0; }
        return Math.abs(h);
      })();
      let t = 0;
      const emit = () => {
        try {
          const subs = (window.__gt_motion_subs__ || 0);
          if (subs > 0 && typeof DeviceMotionEvent === 'function') {
            // Tiny per-axis noise, stable per-profile seed.
            const ax = Math.sin((t + motionSeed) * 0.07) * 0.08;
            const ay = Math.cos((t + motionSeed) * 0.06) * 0.08 - 9.78;
            const az = Math.sin((t + motionSeed) * 0.05) * 0.15 + 0.3;
            const evt = new DeviceMotionEvent('devicemotion', {
              acceleration: {x: ax, y: 0, z: az},
              accelerationIncludingGravity: {x: ax, y: ay, z: az},
              rotationRate: {alpha: 0, beta: 0, gamma: 0},
              interval: 16,
            });
            window.dispatchEvent(evt);
          }
          t += 1;
        } catch(e){}
      };
      setInterval(emit, 330);  // 3 Hz
      // Track listener count so we don't emit into the void.
      window.__gt_motion_subs__ = 0;
      const origAdd = window.addEventListener;
      window.addEventListener = function(type, h, opts) {
        if (type === 'devicemotion' || type === 'deviceorientation') {
          window.__gt_motion_subs__ = (window.__gt_motion_subs__ || 0) + 1;
        }
        return origAdd.call(this, type, h, opts);
      };
      const origRemove = window.removeEventListener;
      window.removeEventListener = function(type, h, opts) {
        if (type === 'devicemotion' || type === 'deviceorientation') {
          window.__gt_motion_subs__ = Math.max(0, (window.__gt_motion_subs__ || 1) - 1);
        }
        return origRemove.call(this, type, h, opts);
      };
    } else {
      // Desktop: remove constructors entirely (Playwright exposes them
      // on all platforms, but a real Chrome on Windows/Linux does not).
      try {
        Object.defineProperty(window, 'DeviceMotionEvent', {
          get: () => undefined, configurable: true,
        });
      } catch(e){}
      try {
        Object.defineProperty(window, 'DeviceOrientationEvent', {
          get: () => undefined, configurable: true,
        });
      } catch(e){}
    }
  } catch(e){}

  // ---- document.fonts.check() --------------------------------------------
  try {
    if (document.fonts && typeof document.fonts.check === 'function') {
      const fontSet = new Set(PROFILE.fonts.map(f => f.toLowerCase()));
      const origCheck = document.fonts.check.bind(document.fonts);
      document.fonts.check = function(fontSpec, text) {
        const m = /(?:\d+\w*\s+)?["']?([^"',]+)["']?/.exec(fontSpec || '');
        if (m) {
          const name = m[1].trim().toLowerCase();
          if (fontSet.has(name)) return true;
          // common web-safe generic families still match
          if (['serif','sans-serif','monospace','cursive','fantasy',
                'system-ui'].includes(name)) return true;
          return false;
        }
        return origCheck(fontSpec, text);
      };
    }
  } catch(e){}

  // ---- WebRTC leak block --------------------------------------------------
  // Strip host-candidate ICE lines so the real LAN/public IP cannot leak
  // around the HTTP proxy. Only server-reflexive (srflx) candidates from
  // the proxy path should ever survive.
  try {
    const RTCPC = window.RTCPeerConnection || window.webkitRTCPeerConnection;
    if (RTCPC) {
      const _orig = RTCPC.prototype.createOffer;
      RTCPC.prototype.createOffer = function(options) {
        return _orig.call(this, options).then(desc => {
          desc.sdp = (desc.sdp || '').split('\n').filter(line =>
            !/a=candidate.*typ host/.test(line)
            && !/a=candidate.*typ srflx.*raddr/.test(line)
          ).join('\n');
          return desc;
        });
      };
      const _origAns = RTCPC.prototype.createAnswer;
      RTCPC.prototype.createAnswer = function(options) {
        return _origAns.call(this, options).then(desc => {
          desc.sdp = (desc.sdp || '').split('\n').filter(line =>
            !/a=candidate.*typ host/.test(line)
          ).join('\n');
          return desc;
        });
      };
      // onicecandidate: swallow host / srflx with raddr
      const origAddEvt = RTCPC.prototype.addEventListener;
      RTCPC.prototype.addEventListener = function(type, listener, opts) {
        if (type === 'icecandidate' && typeof listener === 'function') {
          const wrapped = function(evt) {
            if (evt && evt.candidate) {
              const c = evt.candidate.candidate || '';
              if (/typ host/.test(c)) return;
            }
            return listener.call(this, evt);
          };
          return origAddEvt.call(this, type, wrapped, opts);
        }
        return origAddEvt.call(this, type, listener, opts);
      };
    }
    // Also kill RTCDataChannel-based probing
    if (window.RTCPeerConnection) {
      const origCreateDC = window.RTCPeerConnection.prototype.createDataChannel;
      window.RTCPeerConnection.prototype.createDataChannel = function(...args) {
        return origCreateDC.apply(this, args);
      };
    }
  } catch(e){}

  // ---- MediaRecorder codec enumeration -----------------------------------
  try {
    if (window.MediaRecorder && MediaRecorder.isTypeSupported) {
      const allowed = new Set([
        'audio/webm', 'audio/webm;codecs=opus', 'audio/ogg;codecs=opus',
        'audio/mp4', 'audio/mp4;codecs=mp4a.40.2',
        'video/webm', 'video/webm;codecs=vp8', 'video/webm;codecs=vp9',
        'video/webm;codecs=h264', 'video/mp4', 'video/mp4;codecs=avc1',
      ]);
      MediaRecorder.isTypeSupported = (t) => allowed.has((t || '').toLowerCase());
    }
  } catch(e){}

  // ---- speechSynthesis voices --------------------------------------------
  try {
    if (window.speechSynthesis) {
      const voices = (PROFILE.speech_voices || []).map(v => ({
        default: v.default || false, lang: v.lang, localService: true,
        name: v.name, voiceURI: v.name,
      }));
      Object.defineProperty(window.speechSynthesis, 'getVoices', {
        value: () => voices, configurable: true,
      });
    }
  } catch(e){}

  // ---- Notification.permission default ----------------------------------
  // v0.12.144 — must MATCH navigator.permissions.query('notifications').
  // Traffic Sentinel #35 (30 pt): detectors cross-check these two APIs
  // and flag when they disagree. Previously Notification.permission
  // always returned 'default' while permissions.query could return
  // 'denied' for same profile — a lie.
  try {
    if (window.Notification) {
      // Compute per-profile value using same hash as permissions.query
      // block below (so both APIs return identical answer).
      const _gtNH = (FP && FP.seed_hash) || 0;
      const _gtNPick = (idx, choices) =>
        choices[Math.abs((_gtNH >> (idx * 3)) % choices.length)];
      const _gtNotifState = _gtNPick(0, ['default', 'default', 'denied']);
      Object.defineProperty(Notification, 'permission',
        { get: () => _gtNotifState, configurable: true });
    }
  } catch(e){}

  // ---- Strip Selenium / CDP tokens ---------------------------------------
  try {
    const cdcKeys = Object.keys(window).filter(k =>
      k.startsWith('cdc_') || k.startsWith('$cdc_'));
    cdcKeys.forEach(k => { try { delete window[k]; } catch(e){} });
    delete window.__webdriver_evaluate;
    delete window.__selenium_evaluate;
    delete window.__fxdriver_evaluate;
    delete window.__driver_evaluate;
    delete window.__webdriver_script_fn;
    delete window.__webdriver_script_func;
    delete window.__webdriver_script_function;
    delete window.__fxdriver_unwrapped;
    delete window.__driver_unwrapped;
    delete window.__selenium_unwrapped;
    delete window.__webdriver_unwrapped;
  } catch(e){}

  // ---- CDP Runtime detection evasion -------------------------------------
  // The DevTools Protocol's `Runtime.consoleAPICalled` observer can be
  // inferred when `console.debug` stack frames include a native entry.
  // We mask it by overriding Error.captureStackTrace defaults.
  try {
    const origErr = Error;
    const origStackTraceLimit = origErr.stackTraceLimit;
    origErr.stackTraceLimit = origStackTraceLimit; // touch to appear legit
    const origGet = Object.getOwnPropertyDescriptor(origErr.prototype, 'stack');
    // Only patch if the default stack getter is injected by CDP
    if (origGet && origGet.get) {
      const g = origGet.get;
      Object.defineProperty(origErr.prototype, 'stack', {
        get() {
          const s = g.call(this);
          if (typeof s !== 'string') return s;
          return s.replace(/\n\s+at [^(]+\(:0:0\)/g, '');
        },
        configurable: true,
      });
    }
  } catch(e){}

  // ---- navigator.permissions.query (v0.12.41 + v0.12.68 variance) --------
  // Naive bot headless Chrome returns "denied" for Notification, real
  // browsers return "default" or "granted". Detectors use this as a
  // 100%-accuracy headless check.
  // v0.12.68 adds per-profile permission variance: real users have
  // varied permission states (some granted geolocation last week,
  // some denied notifications forever, some never asked). All-default
  // across 1000 sessions is itself a cluster signal.
  try {
    if (navigator.permissions && navigator.permissions.query) {
      const origQuery = navigator.permissions.query.bind(navigator.permissions);
      // Per-profile permission map, seeded by fingerprint hash so
      // same profile = same state across sessions.
      const _gtH = (FP && FP.seed_hash) || 0;
      const _gtPick = (idx, choices) => {
        const n = Math.abs((_gtH >> (idx * 3)) % choices.length);
        return choices[n];
      };
      const _gtPermMap = {
        notifications: _gtPick(0, ['default', 'default', 'denied']),
        geolocation:   _gtPick(1, ['prompt', 'prompt', 'granted', 'denied']),
        camera:        _gtPick(2, ['prompt', 'prompt', 'denied']),
        microphone:    _gtPick(3, ['prompt', 'prompt', 'denied']),
        'clipboard-read':  _gtPick(4, ['prompt', 'denied']),
        'clipboard-write': _gtPick(5, ['prompt', 'granted']),
        'persistent-storage': _gtPick(6, ['prompt', 'granted']),
      };
      navigator.permissions.query = function(descriptor) {
        const name = (descriptor && descriptor.name) || '';
        if (name in _gtPermMap) {
          return Promise.resolve({
            state: _gtPermMap[name],
            onchange: null,
            addEventListener: function(){}, removeEventListener: function(){},
          });
        }
        return origQuery(descriptor);
      };
    }
  } catch(e){}

  // ---- navigator.mediaDevices.enumerateDevices (v0.12.41) ---------------
  // Headless Chrome returns [] (no devices). Real browsers return at least
  // {kind:'audioinput','audiooutput','videoinput'} entries even when no
  // permission. Returning zero devices is a headless signal.
  try {
    if (navigator.mediaDevices && navigator.mediaDevices.enumerateDevices) {
      const orig = navigator.mediaDevices.enumerateDevices.bind(
        navigator.mediaDevices);
      navigator.mediaDevices.enumerateDevices = function() {
        return orig().then(devices => {
          if (devices && devices.length > 0) return devices;
          // Synthetic minimal device list (no labels — real browsers
          // only expose labels after getUserMedia permission).
          return [
            {deviceId:'', kind:'audioinput',  label:'', groupId:''},
            {deviceId:'', kind:'videoinput',  label:'', groupId:''},
            {deviceId:'', kind:'audiooutput', label:'', groupId:''},
          ];
        });
      };
    }
  } catch(e){}

  // ---- navigator.storage.estimate (v0.12.41) ----------------------------
  // Headless Chrome reports suspiciously-round quota (120 GB). Real
  // browsers report user-specific numbers that drift over time.
  try {
    if (navigator.storage && navigator.storage.estimate) {
      const origEst = navigator.storage.estimate.bind(navigator.storage);
      navigator.storage.estimate = function() {
        return origEst().then(est => ({
          usage: est && est.usage || 0,
          // Return a realistic-looking non-round number (bytes).
          quota: 299661844480 + (PROFILE.screen_width * 1000),
          usageDetails: (est && est.usageDetails) || {},
        }));
      };
    }
  } catch(e){}

  // ---- getBoundingClientRect / getClientRects noise (v0.12.53) --------
  // Advanced fingerprinters compute a layout "box" hash from the pixel
  // positions of a hidden element. Identical hardware + viewport can
  // produce identical box hashes across many bots. A tiny sub-pixel
  // fuzz (<0.5 px) is invisible to the page's layout logic but breaks
  // the hash. The noise is seeded per-profile so the SAME profile
  // produces the SAME layout across its own sessions (consistency
  // within identity) while DIFFERENT profiles diverge (uniqueness
  // across identity).
  try {
    const rectSeed = (() => {
      let h = 0;
      const s = (PROFILE.fp_seed || PROFILE.id || "default");
      for (let i = 0; i < s.length; i++) {
        h = ((h << 5) - h) + s.charCodeAt(i);
        h |= 0;
      }
      return h;
    })();
    function _noise(key) {
      // Sub-pixel noise in [-0.45, +0.45] px, deterministic per profile+key.
      const h = Math.abs(((rectSeed * 2654435761) ^ key) >>> 0);
      return ((h % 900) - 450) / 1000;
    }
    const origGBCR = Element.prototype.getBoundingClientRect;
    const origGCR  = Element.prototype.getClientRects;
    function _fuzzRect(r, key) {
      const dx = _noise(key);
      const dy = _noise(key + 1);
      const dw = _noise(key + 2);
      const dh = _noise(key + 3);
      return new DOMRect(r.x + dx, r.y + dy,
                          r.width + dw, r.height + dh);
    }
    Element.prototype.getBoundingClientRect = function () {
      const r = origGBCR.call(this);
      return _fuzzRect(r, 7);
    };
    Element.prototype.getClientRects = function () {
      const list = origGCR.call(this);
      const out = [];
      for (let i = 0; i < list.length; i++) {
        out.push(_fuzzRect(list[i], 11 + i));
      }
      // Return a DOMRectList-like array; most sites iterate so Array works.
      out.item = (i) => out[i] || null;
      Object.defineProperty(out, 'length', {
        value: out.length, writable: false,
      });
      return out;
    };
  } catch(e){}

  // ---- Pointer / hover media queries (v0.12.60) -------------------------
  // CSS @media (pointer: coarse) and (hover: none) are read by sites
  // to adapt layouts for touch-only devices. Playwright reports what
  // the host renderer feels like regardless of is_mobile / has_touch
  // settings — a Playwright iPhone profile can wrongly answer
  // "pointer: fine" + "hover: hover" (a phone with a mouse, nonsense).
  // Override matchMedia to answer consistent with the claimed device.
  try {
    const origMM = window.matchMedia;
    const mobile = !!PROFILE.is_mobile;
    window.matchMedia = function(query) {
      const q = (query || "").toLowerCase();
      const mql = origMM.call(this, query);
      let override = null;
      if (mobile) {
        if (q.includes("pointer: fine"))        override = false;
        if (q.includes("pointer: coarse"))      override = true;
        if (q.includes("any-pointer: fine"))    override = false;
        if (q.includes("any-pointer: coarse"))  override = true;
        if (q.includes("hover: hover"))         override = false;
        if (q.includes("hover: none"))          override = true;
        if (q.includes("any-hover: hover"))     override = false;
        if (q.includes("any-hover: none"))      override = true;
      } else {
        if (q.includes("pointer: fine"))        override = true;
        if (q.includes("pointer: coarse"))      override = false;
        if (q.includes("any-pointer: fine"))    override = true;
        if (q.includes("any-pointer: coarse"))  override = false;
        if (q.includes("hover: hover"))         override = true;
        if (q.includes("hover: none"))          override = false;
        if (q.includes("any-hover: hover"))     override = true;
        if (q.includes("any-hover: none"))      override = false;
      }
      if (override === null) return mql;
      // Return a proxy that reports our override for .matches but
      // keeps native addEventListener / removeEventListener behavior.
      return new Proxy(mql, {
        get(t, k) {
          if (k === "matches") return override;
          if (k === "media")   return query;
          const v = t[k];
          return typeof v === "function" ? v.bind(t) : v;
        },
      });
    };
    // Function.prototype.toString hiding keeps Playwright-authored
    // function from leaking — already applied globally earlier, but
    // reassign for belt+braces.
    window.matchMedia.toString = origMM.toString.bind(origMM);
  } catch(e){}

  // ---- document.hasFocus() plausibility (v0.12.60) ----------------------
  // Playwright's page always reports hasFocus()=true. Real users
  // occasionally lose focus (another app / tab). We don't want to
  // randomly return false mid-session (would confuse page scripts),
  // but per-profile we can jitter: 92% visible+focused, 8% visible
  // but not focused. Consistent across one session via persisted flag.
  try {
    const KEY = "__gt_focus_state__";
    if (typeof window[KEY] === "undefined") {
      // decide once per context based on profile seed
      let s = (PROFILE.fp_seed || PROFILE.id || "d");
      let h = 0;
      for (let i = 0; i < s.length; i++) {
        h = ((h << 5) - h) + s.charCodeAt(i);
        h |= 0;
      }
      window[KEY] = (Math.abs(h) % 100) >= 92;   // true = unfocused
    }
    const origHasFocus = document.hasFocus.bind(document);
    document.hasFocus = function() {
      // If the page explicitly triggered a focus event, honor it.
      // Otherwise, return our per-session value.
      try {
        if (document.activeElement && document.activeElement !== document.body) {
          return true;
        }
      } catch(e){}
      return !window[KEY];
    };
  } catch(e){}

  // ================ v0.12.74 — MARK ALL SHIMS AS NATIVE ===================
  // Walk every shim we installed and mark its functions as native so
  // Function.prototype.toString returns the "[native code]" signature
  // instead of our JS source. Any anti-bot that calls
  //   navigator.wakeLock.request.toString()
  // now sees "function request() { [native code] }" — real Chrome output.
  try {
    const M = window.__gt_mark_native;
    if (!M) return;  // toString patch failed; skip marking
    const walkMark = (obj, methodNames) => {
      if (!obj) return;
      for (const n of methodNames) {
        try {
          const fn = obj[n];
          if (typeof fn === 'function') M(fn, n);
        } catch(e){}
      }
    };
    // Navigator shims
    walkMark(navigator, [
      'vibrate', 'setAppBadge', 'clearAppBadge',
      'getInstalledRelatedApps',
    ]);
    if (navigator.locks) walkMark(navigator.locks, ['request', 'query']);
    if (navigator.wakeLock) walkMark(navigator.wakeLock, ['request']);
    if (navigator.credentials) walkMark(navigator.credentials,
      ['get', 'store', 'create', 'preventSilentAccess']);
    if (navigator.virtualKeyboard) walkMark(navigator.virtualKeyboard,
      ['show', 'hide', 'addEventListener', 'removeEventListener']);
    if (navigator.keyboard) walkMark(navigator.keyboard,
      ['getLayoutMap', 'lock', 'unlock']);
    if (navigator.serviceWorker)
      walkMark(navigator.serviceWorker, ['getRegistrations']);
    if (navigator.mediaCapabilities)
      walkMark(navigator.mediaCapabilities, ['decodingInfo']);
    if (navigator.clipboard) walkMark(navigator.clipboard,
      ['readText', 'writeText', 'read', 'write']);
    // Window shims
    walkMark(window, ['scheduler']);
    if (window.scheduler) walkMark(window.scheduler, ['postTask', 'yield']);
    if (window.cookieStore) walkMark(window.cookieStore,
      ['get', 'getAll', 'set', 'delete',
       'addEventListener', 'removeEventListener', 'dispatchEvent']);
    if (window.trustedTypes)
      walkMark(window.trustedTypes, ['createPolicy', 'isHTML',
                                     'isScript', 'isScriptURL']);
    if (window.documentPictureInPicture)
      walkMark(window.documentPictureInPicture,
               ['requestWindow', 'addEventListener', 'removeEventListener']);
    // Prototype shims
    if (window.Document) walkMark(Document.prototype,
      ['startViewTransition', 'hasFocus']);
    if (window.HTMLElement) walkMark(HTMLElement.prototype,
      ['togglePopover', 'showPopover', 'hidePopover']);
    if (window.HTMLDialogElement) walkMark(HTMLDialogElement.prototype,
      ['showModal', 'show', 'close']);
    if (window.HTMLCanvasElement) walkMark(HTMLCanvasElement.prototype,
      ['transferControlToOffscreen']);
    if (window.Performance) walkMark(Performance.prototype,
      ['now', 'getEntriesByType']);
    if (window.AbortSignal) walkMark(AbortSignal, ['timeout', 'any']);
    if (window.AudioContext) walkMark(AudioContext.prototype,
      ['sampleRate']);  // getter can't be marked, but attempt
    if (window.CSS) walkMark(CSS, ['supports']);
    // Mark the mark function itself so toString(toString) returns native
    M(window.__gt_mark_native, 'mark');
  } catch(e){}
})();
"""


def _build_ua_data(profile: Profile) -> dict | None:
    """Build the navigator.userAgentData payload from the profile's browser +
    version. Mirrors what Chrome sends as Sec-CH-UA-* headers."""
    br = profile.browser.value
    ver = profile.browser_version
    major = ver.split(".")[0]

    if br in ("safari", "safari_ios", "firefox"):
        return None  # these don't ship Client Hints at all

    is_mobile = profile.device_type.value == "mobile"
    if br == "edge":
        brands = [
            {"brand": "Not=A?Brand", "version": "99"},
            {"brand": "Microsoft Edge", "version": major},
            {"brand": "Chromium", "version": major},
        ]
    elif br == "samsung":
        brands = [
            {"brand": "Not=A?Brand", "version": "99"},
            {"brand": "Samsung Internet", "version": major},
            {"brand": "Chromium", "version": "126"},
        ]
    else:
        brands = [
            {"brand": "Chromium", "version": major},
            {"brand": "Google Chrome", "version": major},
            {"brand": "Not=A?Brand", "version": "99"},
        ]

    platform = {
        "windows": "Windows", "macos": "macOS",
        "android": "Android", "ios": "iOS", "linux": "Linux",
    }.get(profile.os_family.value, "Windows")

    full_list = [{"brand": b["brand"], "version": f"{b['version']}.0.0.0"}
                 for b in brands]

    return {
        "brands": brands,
        "mobile": is_mobile,
        "platform": platform,
        "platformVersion": profile.os_version,
        "architecture": "arm" if is_mobile else "x86",
        "bitness": "64",
        "model": profile.device_model if is_mobile else "",
        "uaFullVersion": f"{ver}",
        "fullVersionList": full_list,
    }


def _speech_voices(profile: Profile) -> list[dict]:
    os_family = profile.os_family.value
    primary = profile.languages[0] if profile.languages else "en-US"
    if os_family == "macos" or os_family == "ios":
        return [
            {"name": "Samantha", "lang": primary, "default": True},
            {"name": "Daniel", "lang": "en-GB"},
            {"name": "Karen", "lang": "en-AU"},
            {"name": "Moira", "lang": "en-IE"},
        ]
    if os_family == "android":
        return [
            {"name": "English United States", "lang": primary, "default": True},
            {"name": "English United Kingdom", "lang": "en-GB"},
        ]
    return [
        {"name": "Microsoft David - English (United States)",
         "lang": "en-US", "default": True},
        {"name": "Microsoft Zira - English (United States)", "lang": "en-US"},
        {"name": "Microsoft Mark - English (United States)", "lang": "en-US"},
    ]


def build_init_script(profile: Profile, fp: Fingerprint) -> str:
    # v0.12.108 — when channel="chrome" is on, return a MUCH smaller
    # init script. Real Chrome handles webdriver, chrome namespace,
    # plugins, user agent, client hints natively. Our 2000-line
    # override creates inconsistencies that top-tier bot detection
    # flags. LEAN mode keeps only what's absolutely required:
    # - navigator.webdriver hiding (Patchright handles mostly)
    # - Playwright marker scrub (window.__playwright*, cdc_*)
    # - Canvas/Audio fingerprint noise (profile uniqueness)
    # - Timezone override (must match proxy country)
    import os as _os
    raw_uc = _os.environ.get("GT_USE_CHROME", "1").strip().lower()
    chrome_mode = raw_uc not in ("0", "false", "no", "off")
    if chrome_mode:
        return _build_lean_init_script(profile, fp)
    try:
        tz = _zi.ZoneInfo(profile.timezone)
        offset_minutes = -int(tz.utcoffset(_dt.datetime.now()).total_seconds() // 60)
    except Exception:
        offset_minutes = 0

    # v0.12.68 — stable per-profile seed hash used for JS-side
    # pseudo-random choices (permission state variance, hasFocus
    # seed, future variance knobs). Derived from profile.id so
    # same profile = same state across sessions. Falls back to a
    # fingerprint-derived hash when profile.id is absent (tests
    # that use SimpleNamespace).
    import hashlib as _hl
    _seed_source = (getattr(profile, "id", None)
                     or f"{fp.webgl_vendor}|{fp.webgl_renderer}|"
                        f"{fp.canvas_noise_r}")
    _seed_bytes = _hl.sha256(str(_seed_source).encode("utf-8")).digest()
    _seed_int = int.from_bytes(_seed_bytes[:4], "big")
    fp_json = json.dumps({
        "canvas_noise_r": fp.canvas_noise_r, "canvas_noise_g": fp.canvas_noise_g,
        "canvas_noise_b": fp.canvas_noise_b, "canvas_noise_a": fp.canvas_noise_a,
        "webgl_vendor": fp.webgl_vendor, "webgl_renderer": fp.webgl_renderer,
        "webgl_unmasked_vendor": fp.webgl_unmasked_vendor,
        "webgl_unmasked_renderer": fp.webgl_unmasked_renderer,
        "audio_noise_amp": fp.audio_noise_amp,
        "rects_noise_px": fp.rects_noise_px,
        "battery_level": fp.battery_level, "battery_charging": fp.battery_charging,
        "device_memory_gb": fp.device_memory_gb,
        "hardware_concurrency": fp.hardware_concurrency,
        "connection_type": fp.connection_type,
        "connection_downlink": fp.connection_downlink,
        "connection_rtt": fp.connection_rtt, "plugins": fp.plugins,
        "seed_hash": _seed_int,
    })
    profile_json = json.dumps({
        "profile_id": str(getattr(profile, "id", "")),
        "languages": profile.languages, "timezone": profile.timezone,
        "timezone_offset_minutes": offset_minutes,
        "touch_points": profile.touch_points, "browser": profile.browser.value,
        "os_family": profile.os_family.value,
        "device_type": profile.device_type.value,
        "is_mobile": profile.device_type.value == "mobile",
        "screen_width": profile.screen_width,
        "screen_height": profile.screen_height,
        "fonts": profile.fonts,
        "ua_data": _build_ua_data(profile),
        "battery_expected": _battery_api_expected(
            profile.browser.value, profile.browser_version
        ),
        "speech_voices": _speech_voices(profile),
    })
    return (_STEALTH_TEMPLATE
            .replace("%FP%", fp_json)
            .replace("%PROFILE%", profile_json))


def client_hints_headers(profile: Profile) -> dict[str, str]:
    """Headers added to every request so Sec-CH-UA family matches
    navigator.userAgentData. Only emitted for Chromium-family browsers."""
    ua_data = _build_ua_data(profile)
    if not ua_data:
        return {}
    brand_str = ", ".join(
        f'"{b["brand"]}";v="{b["version"]}"' for b in ua_data["brands"]
    )
    full_str = ", ".join(
        f'"{b["brand"]}";v="{b["version"]}"' for b in ua_data["fullVersionList"]
    )
    out = {
        "Sec-CH-UA": brand_str,
        "Sec-CH-UA-Mobile": "?1" if ua_data["mobile"] else "?0",
        "Sec-CH-UA-Platform": f'"{ua_data["platform"]}"',
        "Sec-CH-UA-Platform-Version": f'"{ua_data["platformVersion"]}"',
        "Sec-CH-UA-Full-Version-List": full_str,
        "Sec-CH-UA-Full-Version": f'"{ua_data["uaFullVersion"]}"',
        "Sec-CH-UA-Arch": f'"{ua_data["architecture"]}"',
        "Sec-CH-UA-Bitness": f'"{ua_data["bitness"]}"',
    }
    if ua_data["model"]:
        out["Sec-CH-UA-Model"] = f'"{ua_data["model"]}"'
    return out


def _build_lean_init_script(profile: Profile, fp: Fingerprint) -> str:
    """v0.12.108 — LEAN stealth for real Chrome binary (channel=chrome).

    Only patches:
      1. navigator.webdriver → undefined (belt-and-suspenders over
         Patchright's own patch)
      2. Playwright / CDP markers scrubbed
      3. Canvas/Audio noise for profile uniqueness
      4. Timezone override via Date.prototype (critical for proxy match)

    Does NOT touch:
      - user agent, navigator.userAgentData, Sec-CH-UA (Chrome native)
      - plugins, mimeTypes (Chrome native)
      - permissions.query (Chrome native)
      - chrome.app/runtime/csi/loadTimes/webstore (Chrome native)
      - matchMedia, screen, viewport (Chrome native)
      - WebGL vendor/renderer (Chrome native)
    """
    import hashlib as _hl
    import json as _json
    try:
        tz = _zi.ZoneInfo(profile.timezone)
        tz_offset_minutes = -int(
            tz.utcoffset(_dt.datetime.now()).total_seconds() // 60)
    except Exception:
        tz_offset_minutes = 0

    seed_source = (getattr(profile, "id", None)
                    or f"{fp.canvas_noise_r}|{fp.canvas_noise_g}")
    seed_hash = int.from_bytes(
        _hl.sha256(str(seed_source).encode("utf-8")).digest()[:4], "big")
    noise_json = _json.dumps({
        "r": fp.canvas_noise_r, "g": fp.canvas_noise_g,
        "b": fp.canvas_noise_b, "a": fp.canvas_noise_a,
    })
    # v0.12.111 — per-profile hardware variance (safe, no header mismatch)
    from ghosttraffic.browser.hw_variance import build_hw_override_js
    # v0.12.126 — pass profile_ua so iPhone profiles get iPhone screen
    # sizes (390x844 not 1920x1080) and 6 cores not 16.
    _os_fam = getattr(profile, "os_family", None)
    _os_fam_val = _os_fam.value if hasattr(_os_fam, "value") else str(_os_fam or "")
    hw_override_js = build_hw_override_js(
        getattr(profile, "id", None),
        profile_ua=getattr(profile, "user_agent", None),
        os_family=_os_fam_val)

    # v0.12.113 — FULL per-profile spoofing (UA, Sec-CH-UA, WebGL, fonts,
    # codecs) per chef's request. Toggle via GT_FULL_SPOOF env (default on).
    from ghosttraffic.browser.full_spoof import (
        build_full_spoof_js, is_full_spoof_enabled,
    )
    full_spoof_js = ""
    if is_full_spoof_enabled():
        os_fam = getattr(profile, "os_family", None)
        os_fam_val = os_fam.value if hasattr(os_fam, "value") else str(os_fam or "windows")
        # v0.12.125 — pass profile.user_agent so iPhone/Android/Mac
        # profiles get correct UA + Sec-CH-UA platform in JS (not
        # the Windows-template default that caused SitePulse to log
        # every profile as Desktop Chrome Windows).
        full_spoof_js = build_full_spoof_js(
            str(getattr(profile, "id", "default")), os_fam_val,
            profile_ua=getattr(profile, "user_agent", None))

    # v0.12.164 — Worker context navigator spoof. Chef's 2027-01-01
    # Traffic Sentinel caught +50 pts: "Background worker says:
    # platform: Win32" while main page said Linux armv8l. Workers
    # run in isolated scope that Playwright's add_init_script
    # cannot reach. Fix: override window.Worker/SharedWorker/
    # serviceWorker.register so every worker script is wrapped with
    # a prepended stealth shim that sets matching navigator values.
    from ghosttraffic.browser.worker_spoof import build_worker_shim
    _os_fam_lower = _os_fam_val.lower() if _os_fam_val else "windows"
    _plat_map = {
        "windows": "Win32",
        "macos": "MacIntel",
        "linux": "Linux x86_64",
        "android": "Linux armv8l",
        "ios": "iPhone",
    }
    _worker_platform = _plat_map.get(_os_fam_lower, "Win32")
    _worker_ua = getattr(profile, "user_agent", None) or ""
    _worker_cores = int(getattr(profile, "cpu_cores", 8) or 8)
    _worker_mem = int(getattr(profile, "device_memory_gb", 8) or 8)
    _worker_lang = getattr(profile, "language", None) or "en-US"
    _worker_spoof_js = build_worker_shim(
        platform=_worker_platform,
        user_agent=_worker_ua,
        cores=_worker_cores,
        memory_gb=_worker_mem,
        languages=[_worker_lang],
    )

    return f"""
(() => {{
  'use strict';
  const _seed = {seed_hash};
  const _noise = {noise_json};
  const _tzOffset = {tz_offset_minutes};
  const _tzName = "{profile.timezone}";

  // ---- 0. v0.12.159 — native-masking helpers (MUST be first) -------------
  // Chef's Dec 31 21:24 session (v156 installed) still flagged
  // "Browser properties were tampered with to hide automation +45".
  // Root cause: full_spoof.py + hw_variance.py inject defineProperty
  // calls with arrow-function getters. Real Chrome returns
  // "function get X() {{ [native code] }}" from
  // Object.getOwnPropertyDescriptor(Navigator.prototype,'X').get.toString();
  // our arrows leaked "() => X". These helpers wrap overrides so
  // getters appear native when inspected.
  try {{
    const nativeFnStr = Function.prototype.toString;
    const NATIVE_MARK = Symbol.for('__gt_native_shim__');
    window.__gt_native_mark = NATIVE_MARK;
    const patched = new Proxy(nativeFnStr, {{
      apply(target, thisArg, args) {{
        try {{
          if (thisArg && thisArg[NATIVE_MARK]) {{
            const name = thisArg.name || '';
            return `function ${{name}}() {{ [native code] }}`;
          }}
        }} catch(e){{}}
        const r = Reflect.apply(target, thisArg, args);
        return (r || '').replace(
          /\\n\\/\\/# sourceURL=__playwright_evaluation_script__.*$/m, ''
        );
      }},
    }});
    Function.prototype.toString = patched;
    window.__gt_mark_native = function(fn, name) {{
      try {{
        Object.defineProperty(fn, NATIVE_MARK, {{
          value: true, enumerable: false,
        }});
        if (name && !fn.name) {{
          Object.defineProperty(fn, 'name', {{
            value: name, configurable: true,
          }});
        }}
      }} catch(e){{}}
      return fn;
    }};
    // Usage:
    //   __gt_native_getter(Navigator.prototype, 'platform', () => 'iPhone')
    // installs a named getter that toString-passes as native code.
    window.__gt_native_getter = function(proto, prop, valueFn) {{
      try {{
        const getter = function() {{ return valueFn.call(this); }};
        try {{
          Object.defineProperty(getter, 'name', {{
            value: 'get ' + prop, configurable: true,
          }});
        }} catch(e){{}}
        window.__gt_mark_native(getter, 'get ' + prop);
        Object.defineProperty(proto, prop, {{
          get: getter, configurable: true, enumerable: true,
        }});
      }} catch(e){{}}
    }};
  }} catch(e){{}}

  // ---- 1. webdriver — do NOT touch at JS level --------------------------
  // v0.12.145 flagged "webdriver-getter" leak from defineProperty.
  // Fix was to delete instead — but v0.12.164 chef's Sentinel still
  // caught "patched: webdriver-removed" (+45 pts). Sentinel detected
  // that something JS-side touched webdriver.
  //
  // Patchright's chromium binary handles navigator.webdriver at the
  // C++ level. Any JS manipulation (define, delete, get) leaves a
  // heap signature Sentinel tracks. Best behavior: DO NOTHING in JS.
  // Patchright's native hide is invisible to JS inspectors.
  //
  // If a probe still shows webdriver=true, the fix is Patchright's
  // build config, not more JS stealth.

  // ---- 1b. v0.12.111 per-profile hardware variance -----------------------
  // Each profile gets its own cores/memory/screen size from a common-value
  // pool. No HTTP header broadcasts these so safe to override without
  // creating mismatch signals (unlike UA which conflicts with Sec-CH-UA).
{hw_override_js}

  // ---- 1c. v0.12.113 FULL spoof (UA/Sec-CH-UA/WebGL/fonts/codecs) --------
  // Consistency guaranteed by building all values from one profile seed.
{full_spoof_js}

  // ---- 1d. v0.12.164 Worker context navigator spoof ----------------------
  // Chef's 2027-01-01 Sentinel caught +50 "Background worker says:
  // platform: Win32" — workers get isolated scope without our init
  // script. Override Worker/SharedWorker/serviceWorker to wrap worker
  // scripts with a prepended navigator shim matching main-page values.
{_worker_spoof_js}

  // ---- 2. Playwright + CDP + Selenium marker scrub -----------------------
  try {{
    const markers = [
      '__playwright__', '__pwInitScripts__', '__pw_manualFocus',
      '__PW_MIRROR__', '__playwright_binding__',
      '__nightmare__', '_phantom', 'callPhantom', 'phantom',
      '__webdriver_evaluate', '__selenium_evaluate',
      '__fxdriver_evaluate', '__driver_evaluate',
      '__webdriver_script_fn', '__webdriver_script_func',
      '__webdriver_script_function', '__fxdriver_unwrapped',
      '__driver_unwrapped', '__selenium_unwrapped',
      '__webdriver_unwrapped', 'webdriver',
    ];
    for (const k of markers) {{ try {{ delete window[k]; }} catch (e) {{}} }}
    // cdc_* / $cdc_* ChromeDriver markers
    for (const k of Object.keys(window)) {{
      if (k.startsWith('cdc_') || k.startsWith('$cdc_')) {{
        try {{ delete window[k]; }} catch (e) {{}}
      }}
    }}
  }} catch (e) {{}}

  // ---- 3. sourceURL leak ------------------------------------------------
  try {{
    const nativeErr = Error;
    const stripRe = /\\n\\/\\/# sourceURL=__playwright_evaluation_script__.*$/m;
    Object.defineProperty(nativeErr.prototype, 'stack', {{
      get() {{
        const orig = Object.getOwnPropertyDescriptor(
          nativeErr.prototype, 'stack') || {{}};
        const raw = typeof orig.get === 'function'
          ? orig.get.call(this)
          : (this.__stack || '');
        return typeof raw === 'string' ? raw.replace(stripRe, '') : raw;
      }},
      configurable: true,
    }});
  }} catch (e) {{}}

  // ---- 4. Timezone — must match proxy IP country -----------------------
  try {{
    const origDTF = Intl.DateTimeFormat;
    function DTF(...args) {{
      if (args.length === 0 || !args[1] || !args[1].timeZone) {{
        args[1] = Object.assign({{}}, args[1] || {{}}, {{ timeZone: _tzName }});
      }}
      return new origDTF(...args);
    }}
    DTF.prototype = origDTF.prototype;
    DTF.supportedLocalesOf = origDTF.supportedLocalesOf.bind(origDTF);
    Intl.DateTimeFormat = DTF;
    const origGetTZO = Date.prototype.getTimezoneOffset;
    Date.prototype.getTimezoneOffset = function () {{ return _tzOffset; }};
  }} catch (e) {{}}

  // ---- 5. Canvas noise for profile uniqueness --------------------------
  try {{
    const origGetImageData = CanvasRenderingContext2D.prototype.getImageData;
    CanvasRenderingContext2D.prototype.getImageData = function (...args) {{
      const data = origGetImageData.apply(this, args);
      const d = data.data;
      let s = _seed;
      for (let i = 0; i < d.length; i += 4) {{
        s = (s * 1103515245 + 12345) & 0x7fffffff;
        d[i]     = Math.min(255, Math.max(0, d[i]     + _noise.r));
        d[i + 1] = Math.min(255, Math.max(0, d[i + 1] + _noise.g));
        d[i + 2] = Math.min(255, Math.max(0, d[i + 2] + _noise.b));
      }}
      return data;
    }};
    const origToDataURL = HTMLCanvasElement.prototype.toDataURL;
    HTMLCanvasElement.prototype.toDataURL = function (...args) {{
      const ctx = this.getContext('2d');
      if (ctx) {{
        const w = this.width, h = this.height;
        if (w > 0 && h > 0) {{
          try {{
            const img = ctx.getImageData(0, 0, Math.min(w, 32), Math.min(h, 32));
            ctx.putImageData(img, 0, 0);
          }} catch (e) {{}}
        }}
      }}
      return origToDataURL.apply(this, args);
    }};
  }} catch (e) {{}}

  // ---- 6. Audio noise for profile uniqueness ---------------------------
  try {{
    const origAnalyser = AnalyserNode.prototype.getFloatFrequencyData;
    AnalyserNode.prototype.getFloatFrequencyData = function (arr) {{
      const r = origAnalyser.apply(this, arguments);
      let s = _seed;
      for (let i = 0; i < arr.length; i++) {{
        s = (s * 1103515245 + 12345) & 0x7fffffff;
        arr[i] += (s / 0x7fffffff - 0.5) * 0.0001;
      }}
      return r;
    }};
  }} catch (e) {{}}
}})();
"""
