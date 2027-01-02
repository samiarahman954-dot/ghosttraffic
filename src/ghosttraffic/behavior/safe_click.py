"""Safe page-click primitive.

Popunder and some other ad formats trigger on ANY user click event on the
page, not specifically on the ad itself. Our mouse+scroll flow rarely
clicks, which is why popunder revenue was weak.

This primitive clicks ONCE per session on a random visually-empty area —
not a link, button, input, image, or ad. The click dispatches a real
MouseEvent (so page-level JS listeners fire = popunder window opens) but
hits nothing interactive = zero fraud risk, zero accidental ad click.

Safety:
  - Never clicks <a>, <button>, <input>, <select>, <textarea>, <form>
  - Never clicks elements with role="button" or role="link"
  - Never clicks nodes inside class/id containing "ad" "ads" "advert"
  - Never clicks images or embeds (<img>, <iframe>, <video>, <embed>)
  - Up to 8 random points are tried; if none are safe, no-op

Called from the target-page behavior loop once per session."""
from __future__ import annotations

import logging
import random
from typing import TYPE_CHECKING

log = logging.getLogger(__name__)

if TYPE_CHECKING:
    from patchright.async_api import Page


_PROBE_JS = """
(args) => {
  const x = args.x, y = args.y;
  const el = document.elementFromPoint(x, y);
  if (!el) return {safe:false, reason:'no_element'};
  // Walk ancestors: nothing we hit must be interactive or ad-ish.
  // v0.12.162 — chef order "direct kono ads e click dibe na":
  // expanded filters to block every ad network's rendering pattern.
  let node = el;
  for (let i = 0; i < 8 && node; i++) {
    const t = (node.tagName || '').toLowerCase();
    // v162: added 'ins' (AdSense ad container), 'canvas' (video ads)
    if (['a','button','input','select','textarea','form','img',
         'iframe','video','embed','object','label','ins','canvas',
         'picture','source'].includes(t)) {
      return {safe:false, reason:'interactive:'+t};
    }
    const role = (node.getAttribute && node.getAttribute('role')) || '';
    if (role === 'button' || role === 'link' || role === 'menuitem'
        || role === 'option' || role === 'tab') {
      return {safe:false, reason:'role:'+role};
    }
    const id = ((node.id || '') + ' ' +
                (node.className && typeof node.className === 'string'
                 ? node.className : '')).toLowerCase();
    // v162: wider ad-class detection (was: ad|ads|advert|banner|popup|popunder|sponsor)
    if (/\\b(ad|ads|adv|advert|banner|popup|popunder|sponsor|promo|affil|partner|interstitial|takeover|native-ad|outbrain|taboola|mgid|revcontent|criteo|doubleclick|googlesyn|googlead|adsense|adsbygoogle|adsterra|monetag|propeller|popads|clicksor|revshare)\\b/.test(id)) {
      return {safe:false, reason:'ad-ish:'+id.slice(0, 40)};
    }
    // v162: block any element with data-ad-*, data-google-ad-*,
    // data-aa-*, data-zone-id, data-adsbygoogle-status attributes
    if (node.attributes) {
      for (let a = 0; a < node.attributes.length; a++) {
        const an = node.attributes[a].name.toLowerCase();
        if (an.startsWith('data-ad') || an.startsWith('data-google-ad')
            || an.startsWith('data-aa-') || an === 'data-zone-id'
            || an === 'data-adsbygoogle-status'
            || an === 'data-ad-slot' || an === 'data-ad-client') {
          return {safe:false, reason:'data-ad-attr:'+an};
        }
      }
    }
    node = node.parentElement;
  }
  return {safe:true};
}
"""


async def safe_background_click(page: "Page", *,
                                 attempts: int = 8) -> bool:
    """Try up to `attempts` random viewport points, click the first safe
    one. Returns True if we clicked, False if no safe point was found.

    The click is a real MouseEvent (via page.mouse), so page-level JS
    listeners (which is what popunder networks hook) fire.

    v0.12.168 — RATE-LIMIT per page. Chef's FIM report showed 19 hijacks
    in one session (safe_click fired many times → each triggered a
    nav-push popunder → FIM had to recover each time). Cap to at most
    2 safe_clicks per page load. After that, skip silently. The
    popunder budget is 2-3 per session anyway; extra clicks only
    generate hijack-recover churn, not more revenue.
    """
    # Rate-limit via a page-attached counter keyed by current url
    try:
        current_url = page.url or ""
    except Exception:
        current_url = ""
    # Initialize registry on the context if not present
    try:
        ctx = page.context
        reg = getattr(ctx, "_gt_safeclick_count", None)
        if reg is None:
            reg = {}
            ctx._gt_safeclick_count = reg
        n = reg.get(current_url, 0)
        if n >= 2:
            log.debug("safe_click: budget exhausted for %s (2/2), skipping",
                       current_url[:80])
            return False
        reg[current_url] = n + 1
    except Exception:
        pass

    # v0.12.185 — dismiss scam popups BEFORE picking a click point.
    # Chef's Jan 3 screenshot showed a fake Google Photos notification
    # intercepting our click → Confirm button pressed → navigated to
    # scam landing. The dismisser clicks the X (never Confirm/Cancel)
    # or hides the overlay so the real content is clickable again.
    try:
        from ghosttraffic.behavior.popup_dismisser import dismiss_popups
        await dismiss_popups(page)
    except Exception as e:
        log.debug("safe_click: popup_dismisser failed: %r", e)

    try:
        viewport = await page.evaluate(
            "() => ({w: window.innerWidth, h: window.innerHeight})")
    except Exception as e:
        log.debug("safe_click: viewport probe failed: %r", e)
        return False

    w, h = int(viewport.get("w", 0)), int(viewport.get("h", 0))
    if w < 100 or h < 100:
        return False

    # Stay in the middle 70% of viewport to avoid clicking header/footer
    # chrome, scrollbars, or sticky bars.
    x_lo, x_hi = int(w * 0.15), int(w * 0.85)
    y_lo, y_hi = int(h * 0.20), int(h * 0.80)

    for _ in range(attempts):
        x = random.randint(x_lo, x_hi)
        y = random.randint(y_lo, y_hi)
        try:
            verdict = await page.evaluate(_PROBE_JS, {"x": x, "y": y})
        except Exception as e:
            log.debug("safe_click: probe failed: %r", e)
            continue
        if not verdict.get("safe"):
            continue
        try:
            # v0.12.136 — chef hit NYT "clicking much faster than typical
            # of a human". 40-120ms mousedown→up delay was too fast.
            # Real users: 90-250ms, outliers up to 400ms. Bump floor so
            # Akamai Behavioral Analytics doesn't flag.
            await page.mouse.click(x, y, delay=random.randint(90, 240))
            log.info("safe_click: clicked viewport whitespace at (%d,%d)",
                     x, y)
            return True
        except Exception as e:
            log.debug("safe_click: click failed at (%d,%d): %r", x, y, e)
            continue

    # v0.12.181 — CONTENT-PARAGRAPH FALLBACK. Deterministic branch
    # when random probes fail: find an article/content paragraph and
    # click its visible coords. Chef's
    # "click dise na" feedback: random probes hit sidebar/ads on small
    # screens, nothing qualified safe, popunder never fired. Paragraphs
    # inside article body have no interactive ancestors and are the
    # real-user click surface anyway (text select, cursor move).
    try:
        coords = await page.evaluate(
            """() => {
              const candidates = [
                'article p', '.entry-content p', '.post-content p',
                'main p', '#content p', '[itemprop="articleBody"] p',
                'article li', '.entry-content li', 'article div',
              ];
              for (const sel of candidates) {
                const els = document.querySelectorAll(sel);
                for (const el of els) {
                  const r = el.getBoundingClientRect();
                  if (r.width < 80 || r.height < 16) continue;
                  if (r.top < 60 || r.bottom > window.innerHeight - 40) continue;
                  // Must not have an interactive ancestor.
                  let n = el, bad = false;
                  for (let i = 0; i < 6 && n; i++) {
                    const t = (n.tagName || '').toLowerCase();
                    if (['a','button','input','form','iframe'].includes(t)) {
                      bad = true; break;
                    }
                    const id = ((n.id||'') + ' ' +
                      (typeof n.className === 'string' ? n.className : '')
                    ).toLowerCase();
                    if (/\\b(ad|ads|advert|banner|sponsor|promo)\\b/.test(id)) {
                      bad = true; break;
                    }
                    n = n.parentElement;
                  }
                  if (bad) continue;
                  return {
                    x: Math.round(r.left + r.width * 0.4),
                    y: Math.round(r.top + r.height * 0.5),
                  };
                }
              }
              return null;
            }"""
        )
        if coords and isinstance(coords, dict):
            x, y = int(coords["x"]), int(coords["y"])
            await page.mouse.click(x, y, delay=random.randint(90, 240))
            log.info("safe_click: content-paragraph fallback clicked at "
                     "(%d,%d)", x, y)
            return True
    except Exception as e:
        log.debug("safe_click: content fallback failed: %r", e)

    log.info("safe_click: no safe point found after %d attempts",
             attempts)
    return False
