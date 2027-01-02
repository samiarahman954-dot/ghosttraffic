from __future__ import annotations

import logging
import random
from urllib.parse import urlparse

from ghosttraffic.behavior.actor import Actor
from ghosttraffic.behavior.timing import micro_pause_ms

log = logging.getLogger(__name__)


async def click_smartlink(actor: Actor, *, selector: str | None,
                           url: str | None,
                           rng: random.Random | None = None) -> bool:
    """Click a smartlink. Returns True on success, False on failure.
    Failure reasons are logged + exposed via actor.last_smartlink_error
    so the runner trace can record them (previously silent returns
    hid the failure from the Flow Check tab)."""
    rng = rng or random.Random()
    actor.last_smartlink_error = None  # cleared on each call

    # v0.12.167 — smartlink opens in new background tab via Ctrl+Click
    # or window.open. Current tab stays on target.

    # v0.12.167 — chef order: smartlink MUST open in new background
    # tab, never navigate current tab. Ctrl+Click (Cmd+Click on Mac)
    # forces new background tab for any <a> element, even if it has
    # no target="_blank". Original target tab stays fully intact.
    async def _open_in_background(element) -> bool:
        """Ctrl+Click the element, or fallback to window.open via JS.
        Returns True on success."""
        try:
            await element.scroll_into_view_if_needed(timeout=5_000)
            await actor.page.wait_for_timeout(rng.uniform(700, 1800))
            # Hover first for human-like behavior (v0.12.136 floor)
            try:
                await element.hover(timeout=1_200)
                await actor.page.wait_for_timeout(rng.uniform(60, 200))
            except Exception:
                pass
            # Ctrl+Click = open link in new background tab, current
            # tab stays. Akamai-safe click delay (>70 ms).
            await element.click(
                modifiers=["ControlOrMeta"],
                timeout=4_000,
                delay=rng.uniform(90, 240),
            )
            return True
        except Exception as e:
            log.debug("Ctrl+Click failed: %r — falling back to window.open", e)
            # Fallback: grab href, open via window.open (definitely
            # new tab). Smartlink fires on load either way.
            try:
                href = await element.get_attribute("href")
                if href:
                    await actor.page.evaluate(
                        "(u) => window.open(u, '_blank', 'noopener')",
                        href,
                    )
                    return True
            except Exception as e2:
                log.debug("window.open fallback failed: %r", e2)
            return False

    if selector:
        try:
            el = await actor.page.query_selector(selector)
            if not el:
                actor.last_smartlink_error = f"selector_no_match:{selector}"
                log.info("smartlink: selector did not match any element (%s)",
                         selector)
                return False
            ok = await _open_in_background(el)
            if not ok:
                actor.last_smartlink_error = "open_in_background_failed"
                log.info("smartlink: Ctrl+Click + window.open both failed")
                return False
        except Exception as e:
            actor.last_smartlink_error = f"exception:{type(e).__name__}:{e!r}"
            log.warning("smartlink selector flow crashed: %r", e)
            return False
    elif url:
        try:
            parsed = urlparse(url)
            links = await actor.page.query_selector_all("a[href]")
            matched = False
            for link in links:
                href = await link.get_attribute("href")
                if not href:
                    continue
                if parsed.hostname and parsed.hostname in href:
                    if await _open_in_background(link):
                        matched = True
                        break
            if not matched:
                # No anchor found with URL; try direct window.open
                try:
                    await actor.page.evaluate(
                        "(u) => window.open(u, '_blank', 'noopener')", url)
                    matched = True
                except Exception:
                    pass
            if not matched:
                actor.last_smartlink_error = f"url_not_found_on_page:{url}"
                log.info("smartlink: url %s could not be opened in new tab",
                         url)
                return False
        except Exception as e:
            actor.last_smartlink_error = f"exception:{type(e).__name__}:{e!r}"
            log.warning("smartlink url flow crashed: %r", e)
            return False
    else:
        # v0.12.181 — chef order: smartlink click MUST fire even when
        # the campaign has no selector/url configured. Try a list of
        # common smartlink patterns on the page. Covers AnkFlix
        # (.smartlink a, a.button[rel~="sponsored"]), Adsterra Direct
        # Link defaults (a[rel~="sponsored"], a[href*="smartlink"]),
        # and generic affiliate anchors (rel="sponsored nofollow").
        try:
            fallback_selectors = [
                '.smartlink a[rel~="sponsored"]',
                'a.smartlink[rel~="sponsored"]',
                'a.button[rel~="sponsored"]',
                'a[rel~="sponsored"][target="_blank"]',
                'a[rel~="sponsored"]',
                'a[href*="smartlink"]',
                'a[href*="adsterra"]',
            ]
            picked = None
            which = None
            for sel in fallback_selectors:
                try:
                    el = await actor.page.query_selector(sel)
                except Exception:
                    continue
                if el:
                    picked, which = el, sel
                    break
            if not picked:
                actor.last_smartlink_error = "no_smartlink_found_on_page"
                log.info(
                    "smartlink: no selector/url set and no sponsored "
                    "anchor matched on %s — skipping",
                    (actor.page.url or "")[:80],
                )
                return False
            log.info("smartlink: fallback matched %s", which)
            ok = await _open_in_background(picked)
            if not ok:
                actor.last_smartlink_error = "fallback_open_failed"
                return False
        except Exception as e:
            actor.last_smartlink_error = f"fallback_exception:{e!r}"
            log.warning("smartlink fallback flow crashed: %r", e)
            return False

    # v0.12.167 — new-tab smartlink: we do NOT wait for the popup's
    # load state here. The popup is a background tab; the impression /
    # click beacon fires on its own. Our session stays focused on the
    # publisher and continues immediately. This avoids the old bug
    # where we dwelled inside the smartlink landing page.
    await actor.page.wait_for_timeout(rng.uniform(600, 1400))
    return True


async def dwell_on_offer(actor: Actor, *,
                          min_seconds: int = 20,
                          max_seconds: int = 60,
                          rng: random.Random | None = None) -> float:
    rng = rng or random.Random()
    ctx = actor.page.context
    pages = ctx.pages
    if len(pages) > 1:
        offer_page = pages[-1]
    else:
        offer_page = actor.page

    duration = rng.uniform(min_seconds, max_seconds)
    elapsed = 0.0
    while elapsed < duration:
        chunk = min(duration - elapsed, rng.uniform(3.0, 8.0))
        try:
            await offer_page.mouse.wheel(0, rng.uniform(150, 400))
        except Exception:
            pass
        await offer_page.wait_for_timeout(chunk * 1000)
        elapsed += chunk
    return elapsed
