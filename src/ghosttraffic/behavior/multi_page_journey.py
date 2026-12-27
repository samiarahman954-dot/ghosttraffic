"""v0.12.111 — Multi-page site journey simulation.

Fix: Bot lands on target URL, dwells, clicks smartlink, leaves.
Real sites have 1.8 avg pageviews per session — our 1.0 is a tell.

Soln: After target URL dwell, occasionally click an internal link
to visit another page on the same site before smartlink click.
"""
from __future__ import annotations

import logging
import random
from typing import TYPE_CHECKING
from urllib.parse import urlparse

if TYPE_CHECKING:
    from playwright.async_api import Page

log = logging.getLogger(__name__)

# 60% of sessions visit a second internal page
# 25% visit a third page
# 15% stay on target page only (bounce-ish)
_SECOND_PAGE_PROB = 0.60
_THIRD_PAGE_PROB = 0.25

# v0.12.114 — home-first flow probability
# 70% of sessions: land on home page FIRST, browse, click a blog post,
#   THEN visit target URL. More natural than "direct to post → leave".
# 30% of sessions: land directly on target URL (Google/Direct entry).
_HOME_FIRST_PROB = 0.70


def should_visit_internal_page(rng: random.Random) -> int:
    """Return number of extra internal pages to visit (0, 1, or 2)."""
    r = rng.random()
    if r < _THIRD_PAGE_PROB:
        return 2
    if r < _SECOND_PAGE_PROB:
        return 1
    return 0


def should_home_first(rng: random.Random) -> bool:
    """70% of sessions: start on home page, browse, then click into target."""
    return rng.random() < _HOME_FIRST_PROB


def home_url_for(target_url: str) -> str | None:
    """Extract the site's home URL from a target URL."""
    try:
        p = urlparse(target_url)
        if p.scheme and p.netloc:
            return f"{p.scheme}://{p.netloc}/"
    except Exception:
        pass
    return None


async def browse_home_and_click_into_post(page, rng: random.Random,
                                            home_url: str,
                                            target_url: str) -> bool:
    """Visit home page, dwell, find link to target post, click.

    Returns True if we navigated to target via home. False if home
    page failed or no link to target found — caller should fall back
    to direct target navigation.
    """
    try:
        await page.goto(home_url, wait_until="domcontentloaded",
                        timeout=30000)
    except Exception as e:
        log.debug("home_first: home nav failed %s: %r", home_url, e)
        return False
    # Dwell on home: scroll, read 20-40s
    try:
        await page.evaluate(
            "window.scrollBy(0, window.innerHeight * 0.3)")
        await page.wait_for_timeout(rng.uniform(5_000, 10_000))
        await page.evaluate(
            "window.scrollBy(0, window.innerHeight * 0.4)")
        await page.wait_for_timeout(rng.uniform(5_000, 10_000))
    except Exception:
        pass
    # Find link to target post on home
    try:
        # Prefer link that matches the target URL slug
        target_slug = urlparse(target_url).path.rstrip("/").split("/")[-1]
        selector_tried = False
        if target_slug:
            try:
                sel = f'a[href*="{target_slug}"]'
                btn = await page.query_selector(sel)
                if btn and await btn.is_visible():
                    await btn.click(timeout=5_000)
                    await page.wait_for_load_state(
                        "domcontentloaded", timeout=15_000)
                    return True
                selector_tried = True
            except Exception as e:
                log.debug("home_first: target-slug click failed: %r", e)
        # Fallback: pick any post-like link
        try:
            links = await find_internal_links(
                page, urlparse(target_url).netloc.lower(),
                exclude_hrefs={home_url})
        except Exception:
            links = []
        if links:
            next_url = rng.choice(links)
            try:
                await page.goto(next_url, wait_until="domcontentloaded",
                                timeout=20_000)
                # Dwell briefly then navigate to actual target
                await page.wait_for_timeout(rng.uniform(5_000, 12_000))
                await page.goto(target_url, wait_until="domcontentloaded",
                                timeout=30_000)
                return True
            except Exception as e:
                log.debug("home_first: fallback post nav failed: %r", e)
    except Exception as e:
        log.debug("home_first: inner nav error: %r", e)
    # Could not find link to target — navigate directly
    try:
        await page.goto(target_url, wait_until="domcontentloaded",
                        timeout=30_000)
        return True
    except Exception:
        return False


async def find_internal_links(page, same_domain: str,
                                exclude_hrefs: set[str] | None = None) -> list[str]:
    """Find internal links on current page, same domain only.

    Returns up to 20 candidate URLs.
    """
    exclude_hrefs = exclude_hrefs or set()
    try:
        links = await page.evaluate("""() => {
            const anchors = Array.from(document.querySelectorAll('a[href]'));
            return anchors.map(a => a.href).filter(h => h && h !== '#');
        }""")
    except Exception as e:
        log.debug("find_internal_links page eval failed: %r", e)
        return []
    internal = []
    for href in links or []:
        if href in exclude_hrefs:
            continue
        try:
            parsed = urlparse(href)
        except Exception:
            continue
        # Same domain (or subdomain)
        host = (parsed.netloc or "").lower()
        if host and (host == same_domain or host.endswith("." + same_domain)):
            # Skip common non-article paths
            path = parsed.path.lower()
            if any(path.startswith(p) for p in (
                    "/wp-admin", "/wp-login", "/feed", "/rss", "/sitemap",
                    "/privacy", "/terms", "/contact", "/about")):
                continue
            # Skip query/fragment-only links
            if not path or path == "/":
                continue
            internal.append(href)
    return internal[:20]


async def visit_internal_pages(page, rng: random.Random,
                                 initial_url: str,
                                 count: int = 1) -> int:
    """Visit `count` internal pages on same domain, dwelling on each.

    Returns number of pages actually visited.
    """
    if count <= 0:
        return 0
    try:
        host = (urlparse(initial_url).netloc or "").lower()
    except Exception:
        return 0
    if not host:
        return 0
    base_domain = host[4:] if host.startswith("www.") else host

    visited = 0
    seen = {initial_url}

    for i in range(count):
        try:
            links = await find_internal_links(page, base_domain, seen)
        except Exception:
            break
        if not links:
            break
        # Pick a random internal link
        next_url = rng.choice(links)
        seen.add(next_url)
        try:
            # Navigate with reasonable timeout
            await page.goto(next_url, wait_until="domcontentloaded",
                            timeout=30000)
        except Exception as e:
            log.debug("multi-page nav failed %s: %r", next_url, e)
            continue
        # Dwell 10-30s reading the page
        dwell_s = rng.uniform(10.0, 30.0)
        try:
            # Light scroll during dwell
            await page.evaluate(
                "window.scrollBy(0, window.innerHeight * 0.4)")
            await page.wait_for_timeout(dwell_s * 1000)
        except Exception:
            pass
        visited += 1

    return visited
