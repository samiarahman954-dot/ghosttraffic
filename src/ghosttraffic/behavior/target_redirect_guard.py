"""v0.12.174 — block main-frame redirects away from target.

Chef's bug: "targated site e land howar sathe sathe redirect hocce"
+ the exact hijack URL seen: https://qemow.com/go/1740870?click_id=...

This is the "direct redirect" ad pattern. Some ad zones on
Adsterra / Monetag / PropellerAds fire a bare
`window.location.href = ad_landing_url` in the main frame, which
replaces the publisher page entirely (the user's original tab IS
now the ad, no new tab was opened). Popunder_guard only catches
the "NAV-PUSH" pattern where a new tab is also created; it cannot
recover from pure main-tab replacement because there is no other
tab to swap to.

This guard sits at the NETWORK layer via page.route. Every
main-frame document request is checked:
  - same host (or subdomain)  → allow
  - cross-host                → abort with BLOCKEDBYCLIENT

Sub-frame requests (iframes) and resource requests (script, xhr,
image, etc.) are NEVER touched — the ad iframe still loads, the
ad impression still counts, smartlink clicks still open in new
tabs. Only the malicious "REPLACE CURRENT TAB" redirect dies.

We install this guard AT target landing, not before — the entry
step (google → target) would otherwise be blocked as "cross-host
main-frame navigation". We do NOT uninstall during smartlink
clicks because Ctrl+Click opens in a new tab (which goes through
a different page object and bypasses this route).

Safe to call install() multiple times — the existing handler is
looked up by a flag on the page and only installed once.
"""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING
from urllib.parse import urlparse

if TYPE_CHECKING:
    from patchright.async_api import Page, Route, Request

log = logging.getLogger(__name__)

_FLAG_ATTR = "_gt_target_redirect_guard"
_HOST_ATTR = "_gt_target_redirect_guard_host"
# How many hijacks we have blocked on this page — exposed via
# page._gt_redirect_blocks for the debug ring buffer.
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


async def install(page, target_url: str) -> None:
    """Install the main-frame cross-host abort on `page`.

    Idempotent — multiple installs just update the target host. No
    duplicate route handlers.
    """
    target_host = _host(target_url)
    if not target_host:
        return

    # Update host pointer even on re-install so the guard tracks
    # the current target if it changes between sessions reusing the
    # same page (rare, but keep the semantics clean).
    setattr(page, _HOST_ATTR, target_host)
    if getattr(page, _FLAG_ATTR, False):
        return  # handler already registered

    async def _on_route(route, request=None) -> None:
        req = request or route.request
        try:
            # Only guard the main frame. Sub-frames (iframes) host
            # ad creatives and MUST load freely; blocking them kills
            # the ad impression we want to count.
            if req.frame is not page.main_frame:
                return await route.continue_()
            # Only document navigations trigger top-level redirects.
            # Script, XHR, image, font, etc. must continue untouched
            # so the ad scripts + smartlink trackers keep firing.
            if req.resource_type != "document":
                return await route.continue_()
            # Same-host navigations are legit: multi_page_journey
            # clicks internal links, which are same-host by design.
            want = getattr(page, _HOST_ATTR, "") or ""
            req_host = _host(req.url)
            if _is_same_site(req_host, want):
                return await route.continue_()
            # Cross-host main-frame doc nav — kill it.
            setattr(page, _BLOCKS_ATTR,
                    int(getattr(page, _BLOCKS_ATTR, 0)) + 1)
            try:
                log.info(
                    "target_redirect_guard: blocked main-frame "
                    "redirect %s → %s (keeping publisher tab alive)",
                    want, req.url,
                )
            except Exception:
                pass
            try:
                from ghosttraffic.obs.debug import activity as _act
                _act("target_redirect_guard.block",
                     target_host=want, to_url=req.url[:180])
            except Exception:
                pass
            return await route.abort("blockedbyclient")
        except Exception as e:
            # Never fail the session because the guard misfired; if
            # route inspection throws, let the nav through.
            log.debug("target_redirect_guard route error: %r", e)
            try:
                return await route.continue_()
            except Exception:
                return

    try:
        await page.route("**/*", _on_route)
        setattr(page, _FLAG_ATTR, True)
        log.debug(
            "target_redirect_guard installed on page for host=%s",
            target_host,
        )
    except Exception as e:
        log.debug("target_redirect_guard install failed: %r", e)


async def uninstall(page) -> None:
    """Remove the route. Safe to call when not installed."""
    if not getattr(page, _FLAG_ATTR, False):
        return
    try:
        await page.unroute("**/*")
    except Exception:
        pass
    setattr(page, _FLAG_ATTR, False)


def blocks(page) -> int:
    """How many cross-host main-frame redirects we have killed on
    this page so far."""
    return int(getattr(page, _BLOCKS_ATTR, 0))
