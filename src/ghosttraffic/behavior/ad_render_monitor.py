"""v0.12.100 — passive ad-render monitor.

Chef complained ads still not showing + debug showed no reason why.
This module hooks every target session: records ad network requests,
responses, errors, and checks slot contents at the end. Then dumps
a summary to the debug sink so chef can SEE what happened.

Called from runner at end of target dwell. Writes 1 debug event
per outcome (rendered / empty / blocked / script_error / no_calls).
"""
from __future__ import annotations

import logging
from typing import Any
from urllib.parse import urlparse

log = logging.getLogger(__name__)


# Known ad-network URL patterns (host contains any of these → ad call).
# v0.12.179 — Monetag / PropellerAds families removed per chef's order
# (their auto-redirect on page load was blamed for qemow.com /
# frs2c.com hijacks). Any monetag/propellerads call is now treated as
# non-ad and handled by target_redirect_guard.
_AD_HOST_PATTERNS = (
    "adsterra", "bauval", "abscloud", "revenuecpmgate",
    "highperformanceformat", "topcreativeformat",
    "profitabledisplaynetwork", "displayverification",
    "hilltopads", "sprintservesrv", "admaven", "adcash",
    "doubleclick", "googlesyndication", "googleadservices",
    "media.net", "taboola", "outbrain", "revcontent",
)


def _is_ad_url(url: str) -> bool:
    """Strict matching so similar-named non-ad domains don't
    accidentally match. Pattern matches as a domain token:
    exact host equals the pattern, or host ends in '.<pattern>'."""
    if not url:
        return False
    try:
        host = (urlparse(url).hostname or "").lower()
    except Exception:
        return False
    if not host:
        return False
    # Try full-domain pattern match first (e.g. "bauval.org" matches
    # bauval.org and cdn.bauval.org but NOT notbauval.org)
    for p in _AD_HOST_PATTERNS:
        if "." in p:
            if host == p or host.endswith("." + p):
                return True
        else:
            # Single-word pattern (e.g. "adsterra", "quge5") — must
            # be a domain LABEL in host, not substring. "adsterra"
            # matches adsterra.com, cdn.adsterra.io, but not
            # "fakeadsterratrick.com"
            labels = host.split(".")
            if p in labels:
                return True
    return False


class AdRenderMonitor:
    """Attach to a page; records ad-network traffic + verdict."""

    def __init__(self):
        self.ad_requests: list[dict] = []
        self.ad_responses: list[dict] = []
        self.ad_failures: list[dict] = []
        self.console_errors: list[str] = []

    def _wire_page(self, page: Any) -> None:
        """Internal: wire listeners to a single page object."""
        def on_request(req):
            try:
                if _is_ad_url(req.url):
                    self.ad_requests.append({
                        "url": req.url,
                        "method": req.method,
                        "resource_type": req.resource_type,
                    })
            except Exception:
                pass

        def on_response(resp):
            try:
                if _is_ad_url(resp.url):
                    self.ad_responses.append({
                        "url": resp.url,
                        "status": resp.status,
                    })
            except Exception:
                pass

        def on_request_failed(req):
            try:
                if _is_ad_url(req.url):
                    self.ad_failures.append({
                        "url": req.url,
                        "failure": req.failure or "unknown",
                    })
            except Exception:
                pass

        def on_console(msg):
            try:
                if msg.type == "error":
                    txt = msg.text
                    if any(p in txt.lower() for p in
                           ("ad", "advertis", "script", "src")):
                        self.console_errors.append(txt[:200])
            except Exception:
                pass

        try:
            page.on("request", on_request)
            page.on("response", on_response)
            page.on("requestfailed", on_request_failed)
            page.on("console", on_console)
        except Exception as e:
            log.debug("wire_page failed: %r", e)

    def attach(self, page: Any) -> None:
        """Wire listeners to the given page AND to any new page
        opened by its context (so popunders / `_blank` ad clicks
        also get tracked)."""
        self._wire_page(page)
        # Popunder tracking — Adsterra/Monetag popunders open new tabs
        # via `window.open()`. Hook context.on('page') so the monitor
        # follows them too.
        try:
            ctx = getattr(page, "context", None)
            if ctx is not None:
                def _on_new_page(newp):
                    try:
                        self._wire_page(newp)
                    except Exception:
                        pass
                ctx.on("page", _on_new_page)
        except Exception as e:
            log.debug("context popunder hook failed: %r", e)

    async def summarize_and_log(self, page: Any) -> dict:
        """Count ad containers on the page, measure how many are
        actually filled, and log the result to the debug sink."""
        # v102b: wait for ad scripts to finish rendering. Adsterra's
        # <script data-cfasync="false"> loads async; even if 24 ad
        # requests succeeded, the DOM-injection step may still be
        # in flight when we probe. Give it 2.5s.
        try:
            await page.wait_for_timeout(2500)
        except Exception:
            pass
        try:
            summary = await page.evaluate(
                """
                () => {
                  // Container-based detection (traditional slots).
                  // v102b: empty ad slots (chef's Adsterra code is
                  // literally <div id="container-xxx"></div> — zero
                  // size when empty) must still COUNT, otherwise the
                  // detector reports 0 containers for a site that
                  // actually has slots waiting to be filled.
                  // v103: added Veloz-theme-specific selectors.
                  // Veloz wraps each ad in .slot[data-slot=header/...]
                  // and injects the real ad into .slot-box > iframe
                  // (srcdoc). We need to count the wrappers AND
                  // enter the srcdoc iframes to see if ads rendered.
                  const strictSelectors = [
                    // These patterns are known ad-specific — count
                    // them even if currently 0×0 (empty slot).
                    'ins.adsbygoogle',
                    'div[id^="container-"]',
                    'div[data-cfasync]',
                    '[id^="atOptions"]',
                    '[id*="taboola-"]',
                    // v103 Veloz theme:
                    '.slot[data-slot]',
                    'div[class*="slot-"]',
                  ];
                  const looseSelectors = [
                    // Looser patterns — only count if actually sized
                    // (otherwise false positives from site chrome).
                    '[id*="ad-"]', '[id*="ads-"]',
                    '[class*="ad-"]', '[class*="ads-"]',
                    '[class*="banner"]', '[class*="sponsor"]',
                    '[class*="OUTBRAIN"]',
                  ];
                  const seen = new Set();
                  const containers = [];
                  // Strict selectors — ALWAYS count
                  for (const sel of strictSelectors) {
                    try {
                      for (const el of document.querySelectorAll(sel)) {
                        if (seen.has(el)) continue;
                        seen.add(el);
                        const rect = el.getBoundingClientRect();
                        const isIframe = el.tagName === 'IFRAME';
                        const hasFill = isIframe
                          || el.querySelector('iframe') != null
                          || el.querySelector('img') != null
                          || (el.textContent || '').trim().length > 20
                          || el.children.length > 0;
                        containers.push({
                          selector: sel,
                          w: Math.round(rect.width),
                          h: Math.round(rect.height),
                          filled: hasFill,
                        });
                      }
                    } catch (e) {}
                  }
                  // Loose selectors — only count if sized
                  for (const sel of looseSelectors) {
                    try {
                      for (const el of document.querySelectorAll(sel)) {
                        if (seen.has(el)) continue;
                        seen.add(el);
                        const rect = el.getBoundingClientRect();
                        if (rect.width < 30 || rect.height < 30) continue;
                        const isIframe = el.tagName === 'IFRAME';
                        const hasFill = isIframe
                          || el.querySelector('iframe') != null
                          || el.querySelector('img') != null
                          || (el.textContent || '').trim().length > 20
                          || el.children.length > 0;
                        containers.push({
                          selector: sel,
                          w: Math.round(rect.width),
                          h: Math.round(rect.height),
                          filled: hasFill,
                        });
                      }
                    } catch (e) {}
                  }

                  // v102: Robust iframe-based ad detection — ANY
                  // iframe whose src touches a known ad network
                  // counts as a rendered ad, regardless of parent.
                  const AD_HOSTS = /bauval|abscloud|adsterra|doubleclick|googlesyn|googleadservices|googletagservices|revenuecpmgate|highperformanceformat|media\\.net|taboola|outbrain|revcontent/i;
                  let adIframes = 0;
                  const iframes = document.querySelectorAll('iframe');
                  for (const f of iframes) {
                    try {
                      if (f.src && AD_HOSTS.test(f.src)) {
                        adIframes++;
                        containers.push({
                          selector: 'iframe[ad-network]',
                          w: Math.round(f.getBoundingClientRect().width),
                          h: Math.round(f.getBoundingClientRect().height),
                          filled: true,
                        });
                      }
                    } catch (e) {}
                  }

                  // v102: count scripts loaded from ad networks — if
                  // 0 containers AND 0 ad scripts, chef didn't install
                  // the ad tag. If scripts > 0 but containers = 0,
                  // ad tags fired but didn't inject (chef installed
                  // the <script> but ad server returned empty).
                  let adScripts = 0;
                  const scripts = document.querySelectorAll('script[src]');
                  for (const s of scripts) {
                    try {
                      if (s.src && AD_HOSTS.test(s.src)) adScripts++;
                    } catch (e) {}
                  }

                  // v103 — Veloz theme specific: ads live INSIDE
                  // <iframe srcdoc=...> injected by main.js. The ad
                  // network's own iframe is a CHILD of that srcdoc
                  // iframe. Recursively enter each srcdoc iframe
                  // and check if its body has real content.
                  let velozSlots = 0;
                  let velozFilled = 0;
                  let velozPending = 0;
                  let srcdocIframes = 0;
                  let srcdocWithAds = 0;
                  try {
                    velozSlots = document.querySelectorAll(
                      '[data-slot], .slot').length;
                    velozPending = document.querySelectorAll(
                      'template[data-for]').length;
                  } catch (e) {}
                  try {
                    const allIframes2 = document.querySelectorAll('iframe');
                    for (const f of allIframes2) {
                      try {
                        if (f.srcdoc && f.srcdoc.length > 20) {
                          srcdocIframes++;
                          // Same-origin srcdoc — we CAN read contents
                          const idoc = f.contentDocument;
                          if (idoc && idoc.body) {
                            const html = idoc.body.innerHTML;
                            // Real ad rendered if nested iframe or
                            // body > 50 chars (not just a stub)
                            const hasNested = idoc.querySelectorAll(
                              'iframe, img, a, div').length > 0;
                            if (html.length > 100 && hasNested) {
                              srcdocWithAds++;
                              velozFilled++;
                            }
                          }
                        }
                      } catch (e) {}
                    }
                  } catch (e) {}

                  return {
                    containers,
                    hasAds: adIframes,
                    adScripts,
                    pageUrl: location.href,
                    pageTitle: document.title.substring(0, 80),
                    // v103 Veloz-specific counts:
                    velozSlots,
                    velozFilled,
                    velozPending,
                    srcdocIframes,
                    srcdocWithAds,
                  };
                }
                """
            )
        except Exception as e:
            log.debug("monitor summarize failed: %r", e)
            summary = {"containers": [], "hasAds": 0, "adScripts": 0}

        containers = summary.get("containers", [])
        filled = sum(1 for c in containers if c.get("filled"))
        empty = len(containers) - filled

        ad_scripts_loaded = summary.get("adScripts", 0)
        iframe_ads = summary.get("hasAds", 0)
        veloz_slots = summary.get("velozSlots", 0)
        veloz_filled = summary.get("velozFilled", 0)
        veloz_pending = summary.get("velozPending", 0)
        srcdoc_iframes = summary.get("srcdocIframes", 0)
        srcdoc_with_ads = summary.get("srcdocWithAds", 0)

        # v104 — Veloz theme supplemental signals
        veloz_info = {}
        try:
            from ghosttraffic.behavior.veloz_theme import get_veloz_summary
            veloz_info = await get_veloz_summary(page)
        except Exception:
            pass

        result = {
            "ad_requests_fired": len(self.ad_requests),
            "ad_responses_ok": sum(
                1 for r in self.ad_responses if r["status"] == 200),
            "ad_responses_err": sum(
                1 for r in self.ad_responses if r["status"] >= 400),
            "ad_requests_failed": len(self.ad_failures),
            "containers_total": len(containers),
            "containers_filled": filled,
            "containers_empty": empty,
            "iframe_ads": iframe_ads,
            "ad_scripts_in_page": ad_scripts_loaded,
            "page_url": summary.get("pageUrl", "?"),
            "console_errors": self.console_errors[:3],
            # v103 Veloz theme signals
            "veloz_slots": veloz_slots,
            "veloz_filled": veloz_filled,
            "veloz_pending": veloz_pending,
            "srcdoc_iframes": srcdoc_iframes,
            "srcdoc_with_ads": srcdoc_with_ads,
            # v104 — richer Veloz theme fingerprint
            "veloz_is_veloz": veloz_info.get("isVeloz", False),
            "veloz_slot_ids": veloz_info.get("slotIds", []),
            "veloz_smartlinks": veloz_info.get("smartlinks", 0),
            "veloz_cards": veloz_info.get("cards", 0),
            "veloz_anchor_bar": veloz_info.get("anchorBar", False),
            "veloz_template_count": veloz_info.get("templateCount", 0),
        }

        # v102: better verdict — distinguish between 4 situations:
        # 1. Ads loaded and filled                → "rendered"
        # 2. Ad scripts in page but no containers → "ads_not_installed"
        #    (chef put <script> but no slot div, or site CSS hid them)
        # 3. Fired requests but all empty         → "requested_but_empty"
        #    (ad server no-fill)
        # 4. No ad script on page                 → "no_ad_script_fired"
        # 5. Everything failed                    → "blocked_or_failed"
        # v103: Veloz-aware verdict. If Veloz slots exist, prioritize
        # that over generic container detection.
        verdict = "no_ad_calls"
        if veloz_slots > 0:
            if veloz_filled > 0 or srcdoc_with_ads > 0:
                verdict = "rendered"
            elif srcdoc_iframes > 0 and veloz_filled == 0:
                # iframe created but ad server returned empty creative
                verdict = "requested_but_empty"
            elif srcdoc_iframes == 0 and len(self.ad_requests) > 0:
                # ad script fired but iframe injection didn't happen
                # — likely intersection observer never triggered
                verdict = "intersection_not_triggered"
            elif srcdoc_iframes == 0 and len(self.ad_requests) == 0:
                verdict = "intersection_not_triggered"
            else:
                verdict = "veloz_partial"
        elif iframe_ads > 0 or filled > 0:
            verdict = "rendered"
        elif len(self.ad_requests) > 0 and ad_scripts_loaded > 0 and \
                len(containers) == 0:
            verdict = "ads_not_installed"
        elif len(self.ad_requests) > 0 and empty > 0:
            verdict = "requested_but_empty"
        elif len(self.ad_failures) > 0 and len(self.ad_requests) == 0:
            verdict = "blocked_or_failed"
        elif len(self.ad_failures) > 0 and len(self.ad_requests) > 0 \
                and iframe_ads == 0:
            verdict = "partial_failure"
        elif empty > 0 and len(self.ad_requests) == 0:
            verdict = "no_ad_script_fired"

        result["verdict"] = verdict

        # Example error details for debugging
        if self.ad_failures:
            result["first_failure"] = self.ad_failures[0]
        if self.ad_responses:
            bad = [r for r in self.ad_responses if r["status"] >= 400]
            if bad:
                result["first_bad_status"] = bad[0]

        # Publish to debug sink
        try:
            from ghosttraffic.obs.debug import record
            level = "warning" if verdict in (
                "requested_but_empty", "blocked_or_failed",
                "no_ad_script_fired") else "info"
            record(
                source="ad.render",
                level=level,
                kind="verdict",
                message=f"ads verdict={verdict} fired={len(self.ad_requests)}"
                        f" filled={filled}/{len(containers)}",
                detail=result,
            )
        except Exception as e:
            log.debug("publish ad.render failed: %r", e)

        return result
