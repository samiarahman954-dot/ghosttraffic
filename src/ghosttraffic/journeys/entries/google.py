from __future__ import annotations

import logging
import random
from urllib.parse import urlparse

from ghosttraffic.behavior.actor import Actor
from ghosttraffic.journeys.entries._base import safe_goto, sample_click_rank
from ghosttraffic.behavior.timing import micro_pause_ms

log = logging.getLogger(__name__)


async def _dismiss_google_consent(page, rng: random.Random) -> bool:
    """v0.12.93: Google consent handling is now multi-layered — main
    page button, iframe button, or redirect to consent.google.com.
    Loop up to 3 times to handle each layer."""
    consent_texts = [
        "Accept all", "I agree", "Alle akzeptieren", "Tout accepter",
        "Aceptar todo", "Reject all", "Rechazar todo", "Ablehnen",
        "Tout refuser", "Se mostly all", "すべて同意する",
    ]
    for attempt in range(3):
        # Check if we got redirected to consent.google.com
        if "consent.google" in (page.url or ""):
            # Full-page consent
            for text in consent_texts:
                try:
                    btn = await page.query_selector(f'button:has-text("{text}")')
                    if btn and await btn.is_visible():
                        await page.wait_for_timeout(micro_pause_ms(rng))
                        await btn.click(timeout=4_000)
                        try:
                            await page.wait_for_url(
                                lambda u: "consent.google" not in u,
                                timeout=10_000,
                            )
                        except Exception:
                            await page.wait_for_timeout(2_000)
                        return True
                except Exception:
                    continue
        # In-page consent (overlay)
        for text in consent_texts:
            try:
                btn = await page.query_selector(f'button:has-text("{text}")')
                if btn and await btn.is_visible():
                    await page.wait_for_timeout(micro_pause_ms(rng))
                    await btn.click(timeout=4_000)
                    await page.wait_for_timeout(1_200)
                    return True
            except Exception:
                continue
        await page.wait_for_timeout(600)
    return False


async def enter_via_google(actor: Actor, *, keyword: str,
                            target_hostname: str,
                            find_by_hostname: bool = True,
                            rng: random.Random | None = None,
                            **_: object) -> bool:
    rng = rng or random.Random()
    tld_by_country = {"US": "com", "GB": "co.uk", "CA": "ca",
                      "AU": "com.au", "DE": "de"}
    tld = tld_by_country.get(actor.profile.geo_country, "com")
    hl = actor.profile.languages[0] if actor.profile.languages else "en"
    url = f"https://www.google.{tld}/?hl={hl}"
    ok = await safe_goto(actor.page, url, timeout_ms=75_000)
    if not ok:
        log.info("google: safe_goto failed, abort")
        return False

    # v93: robust consent handling — try up to 3 times
    await _dismiss_google_consent(actor.page, rng)

    # v0.12.118 — human arrival on Google home: look at logo / page,
    # cursor drifts naturally before deciding to type. 1.5-4s.
    try:
        await actor.page.mouse.move(
            rng.uniform(300, 900),
            rng.uniform(150, 400),
            steps=rng.randint(8, 18),
        )
    except Exception:
        pass
    await actor.page.wait_for_timeout(rng.uniform(1500, 4000))

    # Try search box with retries (consent may be still dismissing)
    typed = await actor.type_into(
        'textarea[name="q"], input[name="q"]', keyword, timeout_ms=10_000
    )
    if not typed:
        # Second chance — consent may have appeared after initial load
        await _dismiss_google_consent(actor.page, rng)
        typed = await actor.type_into(
            'textarea[name="q"], input[name="q"]', keyword, timeout_ms=8_000
        )
    if not typed:
        log.info("google: search box not found after keyword=%r", keyword[:40])
        return False

    await actor.page.wait_for_timeout(micro_pause_ms(rng) + rng.uniform(200, 800))
    await actor.page.keyboard.press("Enter")
    try:
        await actor.page.wait_for_load_state("domcontentloaded", timeout=30_000)
    except Exception:
        pass
    await actor.page.wait_for_timeout(rng.uniform(1500, 3500))

    await actor.scroll(rng.uniform(150, 450))
    await actor.page.wait_for_timeout(rng.uniform(800, 2200))

    # v93: collect all result links first, then decide what to click.
    # If target_hostname matches → click it (organic match).
    # If NOT matched → sample a realistic click position (real users
    # don't always click the exact site we want). This stops the entry
    # from returning False and falling back to short_url/direct when
    # the keyword simply didn't rank the target on page 1.
    try:
        links = await actor.page.query_selector_all('div#search a, a[jsname]')
    except Exception:
        links = []

    valid_links = []
    matched_idx = None
    for i, link in enumerate(links[:30]):
        try:
            href = await link.get_attribute("href")
            if not href or not href.startswith("http"):
                continue
            host = urlparse(href).hostname or ""
            # Skip google-internal, image, etc
            if "google." in host or "/search?" in href:
                continue
            valid_links.append(link)
            if find_by_hostname and target_hostname and \
               target_hostname in host and matched_idx is None:
                matched_idx = len(valid_links) - 1
        except Exception:
            continue

    if not valid_links:
        log.info("google: no clickable results — aborting")
        return False

    if matched_idx is not None:
        idx = matched_idx
    else:
        # Realistic click position fallback
        idx = min(sample_click_rank(rng), len(valid_links) - 1)

    link = valid_links[idx]
    # v0.12.118 — human SERP behavior: eye scans result titles 2-5s,
    # then cursor moves to chosen result and hovers before click.
    await actor.page.wait_for_timeout(rng.uniform(2000, 5000))
    try:
        box = await link.bounding_box()
        if box:
            await actor.move_to(box["x"] + box["width"] / 2,
                                 box["y"] + box["height"] / 2,
                                 target_w=box["width"])
        # Hover 400-900ms (eye confirms correct link, hand steadies).
        await actor.page.wait_for_timeout(rng.uniform(400, 900))
        await link.click()
        try:
            await actor.page.wait_for_load_state(
                "domcontentloaded", timeout=30_000
            )
        except Exception:
            pass
        return True
    except Exception as e:
        log.info("google: result click failed: %r", e)
        return False
