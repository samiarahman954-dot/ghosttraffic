"""Per-request resource blocker. Attached as a Playwright `route` on the
context, it kills high-cost resource types that an ad network doesn't need
to see loaded for the view/click to register.

RAM/bandwidth savings per session with mode="balanced":
  images:  ~40-120 MB per ad-heavy page
  fonts:   ~5-15 MB
  media:   ~30-200 MB (if any video/audio on the target)
  stylesheets: ~2-5 MB — but blocking these breaks visual target checks, so
               we leave them on in every mode.

Tradeoff: some ad scripts probe `document.images[*].naturalWidth > 0` or
similar — the blocker flips image response to a 1x1 PNG rather than aborting,
so the DOM still has the <img> but it occupies zero decode memory."""
from __future__ import annotations

import logging
from typing import Iterable

log = logging.getLogger(__name__)

# 1x1 transparent PNG
_PIXEL = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\rIDAT\x08\x99c\xf8\x0f"
    b"\x00\x00\x01\x01\x00\x01\xf1\xa0\xa2{\x00\x00\x00\x00IEND\xaeB`\x82"
)

MODES: dict[str, set[str]] = {
    "off":      set(),
    "balanced": {"image", "media", "font"},
    "aggressive": {"image", "media", "font", "stylesheet", "other"},
}


# v0.12.97: known ad-network / analytics / tag-manager domains that
# chef's monetized sites MUST load to render ads and count impressions.
# These are ALWAYS allowed through the resource blocker — otherwise
# the ad slot stays empty (chef saw "Advertisement" grey placeholder
# with no ad filled on cyberanowar.xyz).
AD_NETWORK_HOSTS = frozenset({
    # Adsterra core
    "adsterra.com", "adsterratools.com", "highperformanceformat.com",
    "revenuecpmgate.com", "topcreativeformat.com",
    "profitabledisplaynetwork.com", "displayverification.com",
    "superauctions.pro", "bebi.com", "adscpmproftrkr.com",
    "pubna.net", "addroplet.com", "adcrfix.com",
    # Adsterra ROTATING serving domains (chef's actual ad code uses
    # these — they rotate frequently to defeat adblockers). Keep
    # expanded over time as chef or community reports new ones.
    "abscloud.org", "bauval.org", "vizorsoft.com", "adtng.com",
    "plzadn.com", "tsyndicate.com", "doubleverify.com",
    "revcontent.com", "zergnet.com", "onclasrv.com",
    # Common Adsterra share-link / smartlink hosts
    "boost-pages.com", "monolithictrend.com", "targetingbroker.com",
    # PropellerAds / Monetag (same backend, rebranded for publishers)
    "propellerads.com", "monetag.com", "propu.sh",
    "onclickperformance.com", "onclkds.com", "eluxer.net",
    "quasarturnedinboard.com",
    # Monetag ROTATING serving + smartlink hosts
    "quge5.com", "uplcm.com", "moutsamsamin.com",
    "disorderstatus.ru", "kardmanav.com", "srvtrck.com",
    "paxoben.com", "geviphone.com", "clcktrck.me",
    # v0.12.117 — more Monetag/PropellerAds rotating hosts
    "rimkitpu.com", "jelliatme.com", "toglazmoxu.com",
    "bxsx.com", "vzlx11.com", "addyrat.com", "trkbbq.com",
    "sync.monetag.com", "sync.propellerads.com",
    "ck.monetag.com", "track.propellerads.com",
    "a-ads.com", "monopush.net", "ad-maven.com",
    "revcpm.com", "onemobileads.com", "mkt-aviation.com",
    "ynotads.com", "hvtxt.com", "gbyszu.com",
    "hqwindowshost.com", "vulptexulf.com",
    # HilltopAds
    "hilltopads.net", "sprintservesrv.com",
    # AdMaven / AdCash / common popunder networks
    "admaven.com", "adcash.com", "aclsrv.com", "zedo.com",
    "clickaine.com", "popmyads.com", "popcash.net",
    # Google Ads (if publisher uses hybrid AdSense + Adsterra)
    "doubleclick.net", "googlesyndication.com", "googleadservices.com",
    "adtrafficquality.google", "googletagservices.com",
    "googletagmanager.com", "google-analytics.com", "g.doubleclick.net",
    # Media.net, Taboola, Outbrain (common publisher alternatives)
    "media.net", "contextual.media.net", "taboola.com",
    "outbrain.com", "zemanta.com",
    # Common CDN/trackers ad scripts depend on
    "cloudfront.net", "jsdelivr.net", "unpkg.com", "cdnjs.cloudflare.com",
    # Analytics (so publisher-side JS doesn't throw on missing)
    "hotjar.com", "mixpanel.com", "segment.io",
    # Fingerprint collectors ad networks use
    "px-cloud.net", "perimeterx.net", "captcha-delivery.com",
})


def _is_ad_network(host: str) -> bool:
    if not host:
        return False
    for h in AD_NETWORK_HOSTS:
        if host == h or host.endswith("." + h):
            return True
    return False


async def install(context, mode: str = "balanced",
                  allow_hosts: Iterable[str] | None = None) -> None:
    """Attach the blocker to a BrowserContext. Idempotent on repeated calls
    for the same context — Playwright deduplicates routes internally.

    v0.12.117: Ad-script-origin pass-through. If a request is initiated
    BY a page that was loaded from an ad network (initiator), we trust
    the whole request chain — ad networks frequently redirect to fresh
    rotating hosts not in our static allowlist. Also log what we
    block that might be an ad to help chef debug missing ads.
    """
    blocked = MODES.get(mode, MODES["balanced"])
    if not blocked:
        return
    allow_set = set(allow_hosts or ())

    async def _route(route):
        req = route.request
        try:
            from urllib.parse import urlparse
            host = urlparse(req.url).hostname or ""

            # 1. Always allow ad networks (chef's money flow)
            if _is_ad_network(host):
                await route.continue_()
                return

            # 2. v0.12.117 — ad-script-origin pass-through.
            # If this request was triggered by a frame or sub-resource
            # loaded from an ad network, trust its entire request chain.
            # Catches rotating hosts not in our static allowlist.
            try:
                frame = req.frame
                if frame:
                    frame_host = urlparse(frame.url).hostname or ""
                    if _is_ad_network(frame_host):
                        await route.continue_()
                        return
                initiator_header = (
                    req.headers.get("referer")
                    or req.headers.get("Referer")
                    or ""
                )
                if initiator_header:
                    ref_host = urlparse(initiator_header).hostname or ""
                    if _is_ad_network(ref_host):
                        await route.continue_()
                        return
            except Exception:
                pass

            # 3. Always allow the target host (full assets)
            if allow_set:
                if any(host.endswith(h) for h in allow_set):
                    await route.continue_()
                    return

            if req.resource_type in blocked:
                # v0.12.117 — diagnostic: if the URL path LOOKS like an
                # ad (common Monetag / Adsterra URL patterns), log it so
                # chef can see which host should be added to allowlist.
                try:
                    path = (urlparse(req.url).path or "").lower()
                    ad_hints = ("/tag.min.js", "/88/", "/4/", "/invoke.js",
                                "/sw-check-permissions", "/show.js",
                                "/ntfc.js", "/ads", "/zone", "/popu")
                    if any(h in path for h in ad_hints) or \
                       any(h in host for h in ("ads", "pop", "track",
                                                "ad.")):
                        log.info(
                            "resource_blocker: candidate ad host "
                            "blocked — host=%s path=%s type=%s. "
                            "Add to AD_NETWORK_HOSTS if confirmed.",
                            host, path[:80], req.resource_type,
                        )
                except Exception:
                    pass
                if req.resource_type == "image":
                    await route.fulfill(status=200, content_type="image/png",
                                         body=_PIXEL)
                else:
                    await route.abort()
                return
            await route.continue_()
        except Exception as e:  # pragma: no cover
            log.debug("resource blocker error: %r", e)
            try:
                await route.continue_()
            except Exception:
                pass

    await context.route("**/*", _route)
