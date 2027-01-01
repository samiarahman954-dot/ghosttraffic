"""Handle the two-click popad pattern that affiliate/content sites use.

Many monetized sites intercept the first click on a link with a JS popad
(pop-under ad) handler, then let the second click through. Our earlier
nav primitive called `page.goto(href)` which skipped the click entirely,
so the popad never fired — chef lost that impression.

Flow this module implements:
  1. Click the element (real click, same as a human).
  2. Watch for a new page/popup in the context (the popunder).
  3. If one opened, keep it (counts as impression), scroll briefly in
     the popunder tab so it looks organic, then move on.
  4. Check whether the original page's URL changed.
  5. If not changed, click the element again — this time the popad
     handler is saturated and the navigation goes through.
  6. If still not changed, fall back to page.goto(href).

All the waits have short timeouts so a missing popad never stalls the
session, and any popup already open is closed cleanly on session end.
"""
from __future__ import annotations

import asyncio
import logging
import random
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from patchright.async_api import ElementHandle, Page
    from ghosttraffic.behavior.actor import Actor

log = logging.getLogger(__name__)


async def _dwell_in_popunder(popup: "Page", rng: random.Random) -> None:
    """v0.12.163 — NO LONGER SCROLLS the popunder tab.

    Chef's report: bot was scrolling inside the ad landing page
    instead of the publisher. Scrolling in the ad tab = wasted
    engagement logged with the wrong party (ad network, not chef's
    publisher). Popunder networks count impression on LOAD, not on
    scroll, so scrolling the ad does nothing useful and telegraphs
    bot activity.

    New behavior: just wait for the popunder to finish loading
    (so the impression registers with the popunder network), then
    return immediately. The popup stays open as a background tab
    and the browser closes it on session end."""
    try:
        await popup.wait_for_load_state("domcontentloaded",
                                          timeout=8_000)
        # Brief settle so impression beacon fires (popunder networks
        # usually require ~500ms between load and first impression
        # beacon post). No scroll, no mouse, no click inside popup.
        await popup.wait_for_timeout(rng.uniform(600, 1200))
    except Exception as e:
        log.debug("popunder dwell: %r", e)


async def click_through_popad(actor: "Actor", element: "ElementHandle", *,
                                href_fallback: str | None = None,
                                rng: random.Random | None = None) -> bool:
    """Click an element, catching the double-click popad pattern.

    Returns True if the original page actually navigated (or at least
    the click resolved cleanly), False if we had to give up.
    """
    rng = rng or random.Random()
    page = actor.page
    context = page.context
    url_before = page.url

    async def _one_click() -> "Page | None":
        """Click and return any popup that opened in the context."""
        popup_task = asyncio.create_task(context.wait_for_event(
            "page", timeout=4_000))
        try:
            # v0.12.69 — hover-settle before click. Real browsers paint
            # :hover CSS state (background change, border, cursor-shift)
            # over 50-200ms before the user commits. Click without that
            # hover-settle interval = bot "saw it, clicked, 0ms gap".
            try:
                await element.hover(timeout=1_200)
                await page.wait_for_timeout(rng.uniform(60, 200))
            except Exception:
                pass
            # v0.12.136 — bumped delay floor from 40 to 90 ms. Akamai
            # Behavioral Analytics flags < 70ms clicks as bot.
            await element.click(timeout=4_000, delay=rng.uniform(90, 240))
        except Exception as e:
            log.debug("popad click raised: %r", e)
        try:
            popup = await popup_task
            return popup
        except Exception:
            # No popup — either nav happened or click was silently blocked.
            return None

    # Click #1 — expect popad to appear here.
    popup1 = await _one_click()
    if popup1:
        await _dwell_in_popunder(popup1, rng)

    # Give the page a moment to decide if it's navigating.
    await page.wait_for_timeout(rng.uniform(1200, 2000))

    if page.url != url_before:
        return True   # first click already navigated (no popad site)

    # Click #2 — popad handler is spent, this one should go through.
    popup2 = await _one_click()
    if popup2:
        # Extra popad on the second click — unusual but not an error.
        await _dwell_in_popunder(popup2, rng)
    await page.wait_for_timeout(rng.uniform(1500, 2500))

    if page.url != url_before:
        return True

    # Neither click navigated. Fall back to direct goto so the session
    # still makes progress and we don't lose the article visit.
    if href_fallback:
        try:
            await page.goto(href_fallback, wait_until="domcontentloaded",
                             timeout=20_000)
            return page.url != url_before
        except Exception as e:
            log.info("popad: goto fallback %s failed: %r",
                     href_fallback, e)
    return False


async def click_anchor_by_href(actor: "Actor", href: str, *,
                                rng: random.Random | None = None) -> bool:
    """Convenience: find an <a href="..."> matching `href` on the current
    page and click-through-popad it. Falls back to page.goto(href) if the
    element isn't visible."""
    rng = rng or random.Random()
    page = actor.page
    try:
        # Escape double-quotes in href for the selector.
        safe = href.replace('"', '\\"')
        el = await page.query_selector(f'a[href="{safe}"]')
        if el is None:
            # Try partial-match for query strings sites tack on.
            el = await page.query_selector(
                f'a[href*="{safe.rsplit("?", 1)[0]}"]')
        if el is None:
            # No anchor → straight nav; no popad to catch.
            await page.goto(href, wait_until="domcontentloaded",
                             timeout=20_000)
            return True
        return await click_through_popad(
            actor, el, href_fallback=href, rng=rng)
    except Exception as e:
        log.debug("click_anchor_by_href(%s): %r", href, e)
        return False
