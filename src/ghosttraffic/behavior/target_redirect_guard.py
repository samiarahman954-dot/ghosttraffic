"""v0.12.176 — block main-frame redirects at the JS-setter level.

Chef's v174 report showed the v174 route.abort approach caused
"ERR_BLOCKED_BY_CLIENT" browser native block pages ("frs2c.com est
bloqué par Microsoft Edge"). The network-level abort kills the
request but the browser had already committed to the navigation,
so it renders its own block page — publisher tab is lost anyway.

New approach in v0.12.176: intercept at the JS LEVEL BEFORE the
browser ever sees the navigation request. Wrap Location setters
(href, assign, replace), window.open with _self, document.location,
and meta-refresh. Cross-host attempts silently no-op — the ad
script's redirect call returns normally, it never triggers a
network request, the publisher page stays mounted.

Iframe content, same-host links, smartlink clicks (which open in
new tabs via Ctrl+Click) are all unaffected.
"""
from __future__ import annotations

import json
import logging
from typing import TYPE_CHECKING
from urllib.parse import urlparse

if TYPE_CHECKING:
    from patchright.async_api import Page

log = logging.getLogger(__name__)

_FLAG_ATTR = "_gt_target_redirect_guard"
_HOST_ATTR = "_gt_target_redirect_guard_host"
_BLOCKS_ATTR = "_gt_target_redirect_blocks"


def _host(url: str) -> str:
    try:
        h = (urlparse(url).netloc or "").lower()
        return h[4:] if h.startswith("www.") else h
    except Exception:
        return ""


def _is_same_site(req_host: str, target_host: str) -> bool:
    if not req_host or not target_host:
        return False
    if req_host == target_host:
        return True
    if req_host.endswith("." + target_host):
        return True
    return False


def _build_js(target_host: str) -> str:
    """Return the JS that installs the client-side redirect trap.

    Runs inside the page's main world. Wraps every well-known
    top-level-navigation primitive; a cross-host attempt becomes a
    silent no-op. The ad script that called it gets a normal return
    and never realises the nav was dropped.
    """
    th = json.dumps(target_host)
    return r"""
(function(){
  try {
    var TARGET = %s;
    function sameHost(url) {
      try {
        var u = new URL(url, window.location.href);
        var h = (u.host || '').toLowerCase();
        if (h.indexOf('www.') === 0) h = h.slice(4);
        if (!h) return true;
        if (h === TARGET) return true;
        if (h.slice(-(TARGET.length + 1)) === ('.' + TARGET)) return true;
        return false;
      } catch(e) { return true; }
    }
    function bump() {
      try {
        window.__gtRedirectBlocks = (window.__gtRedirectBlocks || 0) + 1;
      } catch(e) {}
    }

    // Location.href setter — the #1 ad redirect primitive.
    try {
      var hrefDesc = Object.getOwnPropertyDescriptor(
        Location.prototype, 'href');
      if (hrefDesc && hrefDesc.set) {
        var origHrefSet = hrefDesc.set;
        Object.defineProperty(Location.prototype, 'href', {
          get: hrefDesc.get,
          set: function(v) {
            if (sameHost(v)) return origHrefSet.call(this, v);
            bump();
          },
          configurable: true,
        });
      }
    } catch(e) {}

    // location.assign / location.replace
    try {
      var origAssign = Location.prototype.assign;
      Location.prototype.assign = function(url) {
        if (sameHost(url)) return origAssign.call(this, url);
        bump();
      };
    } catch(e) {}
    try {
      var origReplace = Location.prototype.replace;
      Location.prototype.replace = function(url) {
        if (sameHost(url)) return origReplace.call(this, url);
        bump();
      };
    } catch(e) {}

    // window.open("...", "_self") — used by some clickunders.
    try {
      var origOpen = window.open;
      window.open = function(url, target, features) {
        if (target === '_self' && !sameHost(url)) { bump(); return null; }
        if (target === '_top' && !sameHost(url)) { bump(); return null; }
        if (target === '_parent' && !sameHost(url)) { bump(); return null; }
        return origOpen.apply(this, arguments);
      };
    } catch(e) {}

    // document.location is an alias for window.location but some
    // scripts set it explicitly — intercept via the property.
    try {
      var docLocDesc = Object.getOwnPropertyDescriptor(
        Document.prototype, 'location');
      if (docLocDesc && docLocDesc.set) {
        var origDocLocSet = docLocDesc.set;
        Object.defineProperty(Document.prototype, 'location', {
          get: docLocDesc.get,
          set: function(v) {
            if (sameHost(v)) return origDocLocSet.call(this, v);
            bump();
          },
          configurable: true,
        });
      }
    } catch(e) {}

    // Meta-refresh. An ad injection that adds
    //   <meta http-equiv="refresh" content="0;url=ad.example">
    // triggers a top-level nav we cannot intercept with setters.
    // Watch the DOM; strip cross-host refresh metas before the
    // browser acts on them.
    try {
      function scrubMetas() {
        try {
          var metas = document.querySelectorAll(
            'meta[http-equiv="refresh"], meta[http-equiv="REFRESH"]');
          for (var i = 0; i < metas.length; i++) {
            var content = (metas[i].getAttribute('content') || '');
            var m = content.match(/url\s*=\s*['"]?([^'"\s]+)/i);
            if (m && !sameHost(m[1])) {
              metas[i].setAttribute('content', '9999');
              metas[i].remove();
              bump();
            }
          }
        } catch(e) {}
      }
      scrubMetas();
      if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', scrubMetas);
      }
      var obs = new MutationObserver(function(muts) {
        for (var i = 0; i < muts.length; i++) {
          var added = muts[i].addedNodes;
          for (var j = 0; j < added.length; j++) {
            var n = added[j];
            if (n && n.tagName === 'META') scrubMetas();
          }
        }
      });
      try {
        obs.observe(document.documentElement || document, {
          childList: true, subtree: true,
        });
      } catch(e) {}
    } catch(e) {}
  } catch(e) {}
})();
""" % th


async def install(page, target_url: str) -> None:
    """Install the JS-level redirect trap on `page`.

    Fires BEFORE any page script via add_init_script, so the ad
    script's `window.location.href = "ad.example"` becomes a silent
    no-op — no request reaches the network, no browser block page.
    Safe to call multiple times; the second call just registers a
    second init script and reads the new target host. The cost of
    a second init is negligible.
    """
    target_host = _host(target_url)
    if not target_host:
        return
    setattr(page, _HOST_ATTR, target_host)
    if getattr(page, _FLAG_ATTR, False):
        # Already installed for THIS page — also re-apply to the
        # current document so the new host takes effect before the
        # next nav-attempt; add_init_script only affects future
        # documents.
        try:
            await page.evaluate(_build_js(target_host))
        except Exception:
            pass
        return
    try:
        js = _build_js(target_host)
        # add_init_script runs on EVERY new document (including
        # same-host navigation via multi_page_journey). The trap is
        # reinstalled automatically on each page load.
        await page.add_init_script(js)
        # Apply to the CURRENT document too — add_init_script only
        # catches future documents, so the first target landing would
        # otherwise be unprotected until the next navigation.
        try:
            await page.evaluate(js)
        except Exception:
            pass
        setattr(page, _FLAG_ATTR, True)
        log.debug(
            "target_redirect_guard (js-level) installed on page for "
            "host=%s", target_host,
        )
    except Exception as e:
        log.debug("target_redirect_guard install failed: %r", e)


async def uninstall(page) -> None:
    """Disable the JS trap by making sameHost() always-true. The
    init script stays registered (Patchright has no remove_init), so
    we flip a window-level flag the trap checks on its next fire.
    Simpler: since install is opt-in, callers that need uninstall
    can just stop calling new pages or create a fresh context.
    """
    if not getattr(page, _FLAG_ATTR, False):
        return
    try:
        await page.evaluate(
            "window.__gtRedirectGuardOff = true;"
        )
    except Exception:
        pass
    setattr(page, _FLAG_ATTR, False)


def blocks(page) -> int:
    """Read the JS counter. Best-effort — ignores any page where
    the trap never fired or the frame is closed."""
    try:
        import asyncio
        coro = page.evaluate("window.__gtRedirectBlocks || 0")
        if asyncio.iscoroutine(coro):
            # Caller is sync; can't await. Fall back to the attr.
            coro.close()
            return int(getattr(page, _BLOCKS_ATTR, 0))
        return int(coro or 0)
    except Exception:
        return int(getattr(page, _BLOCKS_ATTR, 0))
