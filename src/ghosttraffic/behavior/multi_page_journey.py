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

# v0.12.135 — chef order: every session MUST visit extra internal
# pages (no 0-page sessions), but the NUMBER varies widely so profiles
# don't share a pattern. Weighted range 1-5 pages:
#   1 page  → 35%  (quick skim)
#   2 pages → 30%  (typical reader)
#   3 pages → 20%  (engaged reader)
#   4 pages → 10%  (deep dive)
#   5 pages → 5%   (binge)
# Distribution is session-level random — no hardcoded persona-page
# mapping, so two sessions of the same profile get different counts.
# v0.12.161 — chef order: impressions low, raise floor to 2 extra
# pages. Avg rises from 2.2 → 3.1 pages/session = more impressions.
_PAGE_COUNT_WEIGHTS = ((2, 0.35), (3, 0.30), (4, 0.20), (5, 0.10), (6, 0.05))

# v0.12.114 — home-first flow probability
# 70% of sessions: land on home page FIRST, browse, click a blog post,
#   THEN visit target URL. More natural than "direct to post → leave".
# 30% of sessions: land directly on target URL (Google/Direct entry).
_HOME_FIRST_PROB = 0.70


def should_visit_internal_page(rng: random.Random) -> int:
    """Return number of extra internal pages to visit (guaranteed ≥1).

    v0.12.135 — chef order: every session visits at least 1 extra
    page. Pattern diversity preserved via weighted random 1-5.
    """
    r = rng.random()
    cum = 0.0
    for n, w in _PAGE_COUNT_WEIGHTS:
        cum += w
        if r < cum:
            return n
    return 1  # safety floor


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
    # v0.12.118 — human-paced home browsing. Previously used two big
    # window.scrollBy jumps which looked bot-fast to chef watching.
    # Now: arrival pause, smaller scroll bites, variable read pauses,
    # occasional cursor hover over a heading.
    try:
        # Arrival: eye adjusts to the home page 3-7s.
        await page.wait_for_timeout(rng.uniform(3_000, 7_000))
        # 3-5 small scroll bites over ~20-35s.
        n_scrolls = rng.randint(3, 5)
        for _ in range(n_scrolls):
            # Small bite: 20-45% of viewport.
            await page.evaluate(
                f"window.scrollBy({{top: {rng.randint(140, 420)},"
                f" left: 0, behavior: 'smooth'}})"
            )
            # Variable read pause 4-9s between bites.
            await page.wait_for_timeout(rng.uniform(4_000, 9_000))
            # Rare short cursor drift (humans move the mouse while reading).
            if rng.random() < 0.35:
                try:
                    await page.mouse.move(
                        rng.uniform(100, 700),
                        rng.uniform(150, 600),
                        steps=rng.randint(4, 10),
                    )
                except Exception:
                    pass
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
                    # v0.12.118 — pre-click human delay: scroll link
                    # into view, hover 400-900ms (eye reads title, cursor
                    # settles), then click.
                    try:
                        await btn.scroll_into_view_if_needed(timeout=3_000)
                    except Exception:
                        pass
                    try:
                        box = await btn.bounding_box()
                        if box:
                            await page.mouse.move(
                                box["x"] + box["width"] * rng.uniform(0.3, 0.7),
                                box["y"] + box["height"] * rng.uniform(0.3, 0.7),
                                steps=rng.randint(10, 20),
                            )
                    except Exception:
                        pass
                    await page.wait_for_timeout(rng.uniform(400, 900))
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
    v0.12.146: added visibility logging + lazy-link fallback.
    """
    exclude_hrefs = exclude_hrefs or set()
    # v0.12.147 — chef caught by Traffic Sentinel trap (+90 pt) when
    # multi-page journey clicked an invisible honeypot link
    # (/?tsn_trap=1). Real users don't see or click display:none,
    # visibility:hidden, aria-hidden, zero-size, off-screen links.
    # Filter in JS so we never surface these to the Python picker.
    # v0.12.150 — chef hit "ZERO internal links" on cyberanowar home
    # page. Previous filter (v147) rejected anchors with tiny bounding
    # boxes OR off-screen positions, which killed legitimate below-
    # fold article cards and lazy-loaded images. Loosened: now only
    # rejects REAL honeypot signals — display:none, visibility:hidden,
    # explicit aria-hidden=true, opacity:0, and known trap URL patterns.
    # Size/offset checks removed — real article cards below fold have
    # valid bounds, our strict r.width/r.height check was wrong.
    try:
        links = await page.evaluate("""() => {
            const visible = (el) => {
                try {
                    if (el.getAttribute('aria-hidden') === 'true') return false;
                    if (el.hidden) return false;
                    const cs = window.getComputedStyle(el);
                    if (cs.display === 'none' || cs.visibility === 'hidden'
                        || cs.visibility === 'collapse'
                        || parseFloat(cs.opacity) === 0)
                        return false;
                    // Reject links positioned by CSS to be invisible —
                    // common honeypot pattern: top:-9999px, left:-9999px.
                    const r = el.getBoundingClientRect();
                    if (r.left < -5000 || r.top < -10000) return false;
                    return true;
                } catch(e) { return false; }
            };
            const anchors = Array.from(document.querySelectorAll('a[href]'));
            return anchors
                .filter(visible)
                .map(a => a.href)
                .filter(h => h && h !== '#' && !h.includes('tsn_trap')
                             && !h.includes('honeypot')
                             && !h.includes('__trap__'));
        }""")
    except Exception as e:
        log.warning("find_internal_links page eval FAILED: %r", e)
        return []
    total_anchors = len(links or [])
    internal = []
    rejected_by_domain = 0
    rejected_by_path = 0
    rejected_as_home = 0
    # v0.12.168 — remove www. prefix for comparison (multi_page was
    # rejecting www.cyberanowar.xyz when same_domain was just
    # cyberanowar.xyz; now normalized on both sides)
    want = same_domain[4:] if same_domain.startswith("www.") else same_domain
    for href in links or []:
        if href in exclude_hrefs:
            continue
        try:
            parsed = urlparse(href)
        except Exception:
            continue
        # Same domain (or subdomain)
        host = (parsed.netloc or "").lower()
        if host.startswith("www."):
            host = host[4:]
        if not host or (host != want and not host.endswith("." + want)):
            rejected_by_domain += 1
            continue
        path = parsed.path.lower()
        # Skip common non-article paths
        if any(path.startswith(p) for p in (
                "/wp-admin", "/wp-login", "/feed", "/rss", "/sitemap",
                "/privacy", "/terms")):
            rejected_by_path += 1
            continue
        # v0.12.168 — home page is fine for tag/archive pages (they
        # are a browse target in themselves). Only reject literal
        # bare "/" when we're currently ON "/".
        if not path:
            rejected_as_home += 1
            continue
        if path == "/" and page.url.rstrip("/").endswith(want):
            rejected_as_home += 1
            continue
        internal.append(href)
    log.info(
        "find_internal_links: domain=%s total_anchors=%d accepted=%d "
        "rejected(domain=%d path=%d home=%d)",
        same_domain, total_anchors, len(internal),
        rejected_by_domain, rejected_by_path, rejected_as_home,
    )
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
        except Exception as e:
            log.warning("multi-page: link fetch failed step=%d: %r", i, e)
            break
        if not links:
            log.warning(
                "multi-page: step %d/%d — ZERO internal links found "
                "on %s (domain=%s). Stopping multi-page here.",
                i + 1, count, page.url, base_domain,
            )
            break
        # Pick a random internal link
        next_url = rng.choice(links)
        seen.add(next_url)
        log.info("multi-page: step %d/%d navigating to %s",
                 i + 1, count, next_url)
        try:
            # Navigate with reasonable timeout
            await page.goto(next_url, wait_until="domcontentloaded",
                            timeout=30000)
        except Exception as e:
            log.warning("multi-page nav FAILED %s: %r", next_url, e)
            continue
        # v0.12.185 — dismiss scam popups on the new internal page
        # before dwelling/clicking. Same page that appeared on Jan 3
        # ("Phone Storage is Full") can load on every internal page
        # via persistent ad zone.
        try:
            from ghosttraffic.behavior.popup_dismisser import dismiss_popups
            await dismiss_popups(page)
        except Exception as e:
            log.debug("multi-page: popup_dismisser failed: %r", e)
        # v0.12.118 — Dwell 12-30s with 2-3 small human-paced scrolls.
        # Previous one big 0.4-viewport jump looked bot-fast.
        dwell_s = rng.uniform(12.0, 30.0)
        try:
            n_scrolls = rng.randint(2, 3)
            per_scroll_dwell = dwell_s / (n_scrolls + 1)
            await page.wait_for_timeout(per_scroll_dwell * 1000)
            for _ in range(n_scrolls):
                await page.evaluate(
                    f"window.scrollBy({{top: {rng.randint(140, 360)},"
                    f" left: 0, behavior: 'smooth'}})"
                )
                await page.wait_for_timeout(per_scroll_dwell * 1000)
        except Exception:
            pass

        # v0.12.143 — chef order: EVERY internal page MUST get 1 safe
        # click to trigger popunder. Chef's site has popunder ad network
        # (Monetag quge5/uplcm) that hooks into page click listener.
        # Each internal page = another popunder impression + potential
        # smartlink click. Click lands on safe background (not ad, not
        # link) so visitor stays on page, popunder fires in new tab,
        # closes in background after short dwell.
        try:
            from ghosttraffic.behavior.safe_click import safe_background_click
            # 500-1500ms pre-click settle — visitor finishes reading,
            # cursor settles, then click.
            await page.wait_for_timeout(rng.uniform(500, 1500))
            # v0.12.163 — record which page/hostname we expect to remain
            # on after this click. Nav-push popunders can hijack the
            # current Page reference to the ad landing; we check after
            # the wait and if needed find + switch to the publisher tab.
            from urllib.parse import urlparse
            expected_host = (urlparse(page.url).netloc or "").lower()
            if expected_host.startswith("www."):
                expected_host = expected_host[4:]
            clicked = await safe_background_click(page, attempts=8)
            if clicked:
                # Short pause after click so popunder script has time
                # to open + close its tab. Chef's popunder ~1.5-3s to
                # open + 2s auto-close = 4-5s total.
                await page.wait_for_timeout(rng.uniform(2_000, 4_500))
                # v0.12.163 — if nav-push popunder hijacked `page`
                # to the ad landing, the current tab is no longer on
                # our publisher. Check + if needed switch `page` to
                # the publisher's duplicated tab in the context.
                cur_host = (urlparse(page.url).netloc or "").lower()
                if cur_host.startswith("www."):
                    cur_host = cur_host[4:]
                if (expected_host and cur_host
                        and cur_host != expected_host
                        and not cur_host.endswith("." + expected_host)):
                    # Hijacked — find the publisher tab in context
                    try:
                        publisher_tab = None
                        for p in page.context.pages:
                            if p is page:
                                continue
                            try:
                                h = (urlparse(p.url).netloc or "").lower()
                                if h.startswith("www."):
                                    h = h[4:]
                            except Exception:
                                continue
                            if (h == expected_host
                                    or h.endswith("." + expected_host)):
                                publisher_tab = p
                                break
                        if publisher_tab is not None:
                            log.info(
                                "multi-page popunder hijack recovered: "
                                "%s → %s",
                                page.url[:60], publisher_tab.url[:60],
                            )
                            try:
                                await publisher_tab.bring_to_front()
                            except Exception:
                                pass
                            page = publisher_tab
                        else:
                            log.warning(
                                "multi-page popunder hijacked page but "
                                "no publisher tab found in context — "
                                "aborting further internal pages"
                            )
                            break
                    except Exception as e:
                        log.debug("hijack recovery failed: %r", e)
            else:
                log.debug("multi-page: no safe click point on %s", next_url)
        except Exception as e:
            log.debug("multi-page popunder click failed: %r", e)

        visited += 1

    return visited
