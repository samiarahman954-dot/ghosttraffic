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

    # v0.12.166 — pause FIM during smartlink click. Smartlink opens
    # a new tab / navigates off-target legitimately; we don't want
    # FIM to fight it.
    fim = getattr(actor, "_gt_fim", None)
    if fim is not None:
        try:
            fim.expect_offsite(True)
        except Exception:
            pass

    if selector:
        try:
            el = await actor.page.query_selector(selector)
            if not el:
                actor.last_smartlink_error = f"selector_no_match:{selector}"
                log.info("smartlink: selector did not match any element (%s)",
                         selector)
                return False
            await el.scroll_into_view_if_needed(timeout=5_000)
            await actor.page.wait_for_timeout(rng.uniform(700, 1800))
            # Sponsor/smartlink buttons on monetized sites are a prime
            # popad trigger — the first click fires the popunder, only
            # the second click actually navigates. click_through_popad
            # catches the popup (counts as impression) and retries.
            from ghosttraffic.behavior.popad_nav import click_through_popad
            ok = await click_through_popad(actor, el,
                                             href_fallback=url, rng=rng)
            if not ok:
                actor.last_smartlink_error = "popad_click_failed"
                log.info("smartlink: popad click chain failed")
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
                    await link.scroll_into_view_if_needed(timeout=5_000)
                    box = await link.bounding_box()
                    if not box:
                        continue
                    await actor.move_to(box["x"] + box["width"] / 2,
                                         box["y"] + box["height"] / 2,
                                         target_w=box["width"])
                    await actor.page.wait_for_timeout(micro_pause_ms(rng))
                    await link.click()
                    matched = True
                    break
            if not matched:
                actor.last_smartlink_error = f"url_not_found_on_page:{url}"
                log.info("smartlink: url %s not found as any <a href> on page",
                         url)
                return False
        except Exception as e:
            actor.last_smartlink_error = f"exception:{type(e).__name__}:{e!r}"
            log.warning("smartlink url flow crashed: %r", e)
            return False
    else:
        actor.last_smartlink_error = "no_selector_or_url_configured"
        log.info("smartlink: neither selector nor url provided — skipping")
        # v0.12.166 — resume FIM even on skip
        if fim is not None:
            try:
                fim.expect_offsite(False)
            except Exception:
                pass
        return False

    await actor.page.wait_for_timeout(rng.uniform(2500, 5000))
    try:
        await actor.page.wait_for_load_state("domcontentloaded", timeout=30_000)
    except Exception:
        pass
    # v0.12.166 — resume FIM hijack detection after smartlink flow.
    if fim is not None:
        try:
            fim.expect_offsite(False)
        except Exception:
            pass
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
