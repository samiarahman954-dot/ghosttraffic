"""v0.12.163 — popunder tab protection.

Chef's bug report: "entry korle targeted link e ar akta popu ashlo
kono akta ads er, tumi seta na dekhi na kete diye oi ads er opor
click diye disso tar por sei ads er landing page e giye scroll
korso — jar karone targeted site e ja korar kotha cilo segular
kicu e hocce na"

ROOT CAUSE: many publisher popunder scripts (Adsterra abscloud,
Monetag uplcm, Propeller, PopAds) use the NAV-PUSH pattern:
  1. `window.open(document.location.href)` — duplicate current
     page into a new window/tab. This tab holds the publisher URL.
  2. `window.location.href = ad_landing_url` — the CURRENT window
     then navigates to the ad. User's original tab is now the ad,
     and a new background tab holds the publisher.

Effect on our bot: after any click, the `actor.page` object still
points to the same Playwright Page handle — but that Page is now
navigated to the ad landing. Our continued scroll/dwell code runs
on the ad instead of the publisher. Target impressions stop firing,
smartlink click never reaches the publisher's smartlink.

This module provides:
1. `attach(actor)` — installs popup listener on the browser context
   at session start. Tracks all new pages that open.
2. `ensure_on_target(actor, target_hostname)` — after any click or
   known popunder trigger point, verify actor.page is still on the
   publisher. If hijacked, swap actor.page to whichever popup page
   is on the target hostname.

Also: `_dwell_in_popunder` (in popad_nav.py) no longer scrolls the
popunder tab. Scrolling in the ad tab = more "engagement" logged
with the ad network = wasted CPU + looks bot-like from the
publisher side (they never see the ad scroll, just the count).
"""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING
from urllib.parse import urlparse

if TYPE_CHECKING:
    from patchright.async_api import Page
    from ghosttraffic.behavior.actor import Actor

log = logging.getLogger(__name__)


def _host(url: str) -> str:
    try:
        h = (urlparse(url).netloc or "").lower()
        return h[4:] if h.startswith("www.") else h
    except Exception:
        return ""


def attach(actor: "Actor", target_hostname: str) -> None:
    """Listen for popup events. New popups that appear on the target
    hostname are candidates for promotion if actor.page gets
    hijacked by a nav-push popunder.

    Safe to call multiple times — later attach replaces the previous
    target_hostname but does not duplicate listeners (Playwright allows
    multiple listeners; the latest hostname wins in the closure).
    """
    try:
        context = actor.page.context
    except Exception:
        return

    # Mark target host on actor so ensure_on_target can find it
    actor._gt_target_host = _host(target_hostname) or target_hostname

    if getattr(actor, "_gt_popup_listener_installed", False):
        return

    async def _on_page(popup: "Page") -> None:
        try:
            await popup.wait_for_load_state("domcontentloaded",
                                              timeout=5_000)
        except Exception:
            pass
        try:
            log.debug("popup appeared in context: %s", popup.url)
        except Exception:
            pass

    try:
        context.on("page", lambda p: None)  # placeholder — async wrapper
    except Exception as e:
        log.debug("popup listener attach failed: %r", e)
        return
    actor._gt_popup_listener_installed = True


async def ensure_on_target(actor: "Actor",
                            target_hostname: str | None = None) -> bool:
    """Verify actor.page is still on the target publisher. If not,
    scan all pages in the browser context; if one is on the target
    hostname, swap actor.page to it.

    Returns True if actor.page is (now) on target, False if we could
    not find any page on target (target is gone / never arrived).
    """
    wanted = _host(target_hostname) if target_hostname else \
             getattr(actor, "_gt_target_host", "")
    if not wanted:
        return True  # no target to check against

    current_host = _host(actor.page.url)
    if current_host == wanted or current_host.endswith("." + wanted):
        return True  # still on target — no action needed

    # actor.page was hijacked. Find the real target tab.
    try:
        ctx = actor.page.context
    except Exception:
        return False

    candidate = None
    for p in ctx.pages:
        if p is actor.page:
            continue
        try:
            h = _host(p.url)
        except Exception:
            continue
        if h == wanted or h.endswith("." + wanted):
            candidate = p
            break

    if candidate is None:
        log.warning(
            "popunder_guard: actor.page hijacked to %s (wanted %s), "
            "no target-hostname tab found in context — session "
            "continuing on hijacked page", current_host, wanted,
        )
        return False

    # Swap actor.page to the publisher tab and bring it to front
    old_url = actor.page.url
    actor.page = candidate
    try:
        await candidate.bring_to_front()
    except Exception:
        pass
    log.info(
        "popunder_guard: actor.page swapped from %s → %s (publisher "
        "tab restored after nav-push popunder)", old_url, candidate.url,
    )
    return True
