"""v0.12.164 — Web Worker context spoofing.

Chef's Traffic Sentinel (2027-01-01 03:44) flagged:
  "Browser contradicts itself in a background worker +50"
  "Background worker says: platform: Win32"

Main page had platform=Linux armv8l (our Android spoof). But
Worker context ran on Patchright's real chromium which exposes
platform=Win32 (chef's Windows machine). This mismatch — +50 pts
on its own, enough to flag bot immediately.

Playwright/Patchright's `context.add_init_script()` only injects
into document contexts (page, iframe), NOT into Web Workers.
Workers get their own isolated global scope without our overrides.

Fix: override window.Worker, window.SharedWorker, navigator.
serviceWorker.register so every worker script is wrapped with a
prepended stealth shim that sets matching navigator values in the
worker's isolated scope.

The shim covers the props detectors check in worker context:
  navigator.platform, navigator.userAgent, navigator.hardwareConcurrency,
  navigator.deviceMemory, navigator.language, navigator.languages
"""
from __future__ import annotations


def build_worker_shim(platform: str, user_agent: str,
                      cores: int, memory_gb: int,
                      languages: list[str]) -> str:
    """Return JS that installs Worker constructor interception in page
    context. Every new Worker created will have a prepended shim that
    overrides navigator in the worker's own scope before the worker's
    real script runs.

    Call this once per page at init. Profile values are interpolated
    at build time; there is no per-worker work at runtime (just a
    constructor wrap + blob-URL swap).
    """
    import json
    langs_js = json.dumps(languages)
    primary_lang = languages[0] if languages else "en-US"

    # The inner shim — this JS text will be prepended to every worker
    # script. Uses Object.defineProperty on the worker's own Navigator
    # prototype to match what the main page reports.
    inner = f"""
;(function(){{
  try {{
    var _plat = {json.dumps(platform)};
    var _ua = {json.dumps(user_agent)};
    var _cores = {int(cores)};
    var _mem = {int(memory_gb)};
    var _langs = {langs_js};
    var _lang = {json.dumps(primary_lang)};
    if (typeof navigator !== 'undefined' && navigator) {{
      try {{ Object.defineProperty(navigator, 'platform',
          {{ get: function(){{ return _plat; }}, configurable: true }}); }} catch(e){{}}
      try {{ Object.defineProperty(navigator, 'userAgent',
          {{ get: function(){{ return _ua; }}, configurable: true }}); }} catch(e){{}}
      try {{ Object.defineProperty(navigator, 'hardwareConcurrency',
          {{ get: function(){{ return _cores; }}, configurable: true }}); }} catch(e){{}}
      try {{ Object.defineProperty(navigator, 'deviceMemory',
          {{ get: function(){{ return _mem; }}, configurable: true }}); }} catch(e){{}}
      try {{ Object.defineProperty(navigator, 'language',
          {{ get: function(){{ return _lang; }}, configurable: true }}); }} catch(e){{}}
      try {{ Object.defineProperty(navigator, 'languages',
          {{ get: function(){{ return _langs.slice(); }}, configurable: true }}); }} catch(e){{}}
    }}
  }} catch(e){{}}
}})();
""".strip()

    # Serialize inner as a JS string literal we can concatenate inside
    # the outer wrapper (this is the text prepended to worker scripts)
    inner_literal = json.dumps(inner)

    outer = f"""
(function(){{
  try {{
    var WORKER_SHIM = {inner_literal};
    var _OrigWorker = window.Worker;
    var _OrigSharedWorker = window.SharedWorker;
    var _origCreateObjectURL = URL.createObjectURL;

    function wrapUrl(url) {{
      // If it's already a blob URL from our own wrap, leave it.
      if (url && typeof url === 'string' && url.indexOf('blob:') === 0
          && url.indexOf('#gt-wrapped') !== -1) {{
        return url;
      }}
      // Fetch the worker source, prepend shim, return a new blob URL.
      try {{
        var xhr = new XMLHttpRequest();
        xhr.open('GET', url, false);   // sync fetch — acceptable at
        // worker-creation time. Non-sync path would reorder events.
        xhr.send(null);
        var src = xhr.responseText || '';
        var wrapped = WORKER_SHIM + '\\n' + src;
        var blob = new Blob([wrapped], {{type: 'application/javascript'}});
        return _origCreateObjectURL(blob) + '#gt-wrapped';
      }} catch(e) {{
        // Fetch failed (CORS, 404, etc.). Return original so worker
        // still loads — the leak remains for this one worker, but
        // breaking the worker creation is worse.
        return url;
      }}
    }}

    if (_OrigWorker) {{
      window.Worker = function(url, options) {{
        try {{
          var wrappedUrl = wrapUrl(url);
          return new _OrigWorker(wrappedUrl, options);
        }} catch(e) {{
          return new _OrigWorker(url, options);
        }}
      }};
      window.Worker.prototype = _OrigWorker.prototype;
      try {{
        Object.defineProperty(window.Worker, 'name', {{value: 'Worker'}});
      }} catch(e){{}}
    }}

    if (_OrigSharedWorker) {{
      window.SharedWorker = function(url, options) {{
        try {{
          var wrappedUrl = wrapUrl(url);
          return new _OrigSharedWorker(wrappedUrl, options);
        }} catch(e) {{
          return new _OrigSharedWorker(url, options);
        }}
      }};
      window.SharedWorker.prototype = _OrigSharedWorker.prototype;
      try {{
        Object.defineProperty(window.SharedWorker, 'name',
            {{value: 'SharedWorker'}});
      }} catch(e){{}}
    }}

    // Also wrap serviceWorker.register — service workers leak the same
    // way. Fetches are async but register() takes a URL.
    if (navigator && navigator.serviceWorker
        && navigator.serviceWorker.register) {{
      var _origRegister = navigator.serviceWorker.register.bind(
          navigator.serviceWorker);
      navigator.serviceWorker.register = function(url, options) {{
        try {{
          var wrappedUrl = wrapUrl(url);
          return _origRegister(wrappedUrl, options);
        }} catch(e) {{
          return _origRegister(url, options);
        }}
      }};
    }}
  }} catch(e){{}}
}})();
""".strip()

    return outer
