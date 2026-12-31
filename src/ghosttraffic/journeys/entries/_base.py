"""Shared helpers for entry implementations: referrer-set navigation,
consent dismissers, SERP click position sampler."""
from __future__ import annotations

import random
from typing import Awaitable, Callable
from urllib.parse import urlparse

from patchright.async_api import Page


async def goto_with_referrer(page: Page, url: str, referrer: str,
                              timeout_ms: int = 45_000) -> None:
    """Navigate with Playwright's `referer` kwarg so the page sees the exact
    Referer header + `document.referrer` value we want.

    v0.12.147 — chef caught on "Forged referrer" flag (+35 pt) by
    Traffic Sentinel. Root cause: Playwright sets Referer header but
    leaves Sec-Fetch-Site: "none" (no navigation context). Real
    browsers following an external link send Sec-Fetch-Site:
    "cross-site" (or "same-site" if referrer host matches).
    Fix: install a one-shot route handler that patches Sec-Fetch-Site
    on the main navigation request, then uninstalls itself.
    """
    await _goto_with_sec_fetch_spoof(
        page, url, referrer=referrer, timeout_ms=timeout_ms,
    )


async def _goto_with_sec_fetch_spoof(page: Page, url: str, *,
                                      referrer: str,
                                      timeout_ms: int = 45_000) -> bool:
    """Set correct Sec-Fetch-Site header before goto so forged Referer
    doesn't contradict it. Handler uninstalls after the first match."""
    from urllib.parse import urlparse
    ref_host = (urlparse(referrer).hostname or "").lower()
    tgt_host = (urlparse(url).hostname or "").lower()
    if ref_host and tgt_host:
        # same registrable domain → same-site, else cross-site
        ref_root = ".".join(ref_host.split(".")[-2:]) if "." in ref_host else ref_host
        tgt_root = ".".join(tgt_host.split(".")[-2:]) if "." in tgt_host else tgt_host
        sec_fetch_site = "same-site" if ref_root == tgt_root else "cross-site"
    else:
        sec_fetch_site = "cross-site"
    handled = {"done": False}

    async def _patch(route):
        try:
            req = route.request
            # v0.12.150 — chef's Twitter sessions still flagged "forged
            # referrer" because strict URL match (req.url == url) failed
            # when Chromium normalized the URL (trailing slash removed,
            # percent-encoding, port stripping, etc.). Switched to:
            # patch the FIRST top-level document request through this
            # handler, whatever its URL — the handler scope is this
            # single goto call, so the first doc IS the target nav.
            if handled["done"]:
                await route.continue_()
                return
            if req.resource_type != "document":
                await route.continue_()
                return
            # Only patch the MAIN frame navigation, not iframes
            if req.frame and req.frame != page.main_frame:
                await route.continue_()
                return
            headers = dict(req.headers)
            headers["Sec-Fetch-Site"] = sec_fetch_site
            headers["Sec-Fetch-Mode"] = "navigate"
            headers["Sec-Fetch-Dest"] = "document"
            headers["Sec-Fetch-User"] = "?1"
            handled["done"] = True
            await route.continue_(headers=headers)
        except Exception:
            try:
                await route.continue_()
            except Exception:
                pass

    try:
        await page.route("**/*", _patch)
    except Exception:
        pass
    try:
        return await safe_goto(page, url, timeout_ms=timeout_ms,
                                referer=referrer)
    finally:
        try:
            await page.unroute("**/*", _patch)
        except Exception:
            pass


async def safe_goto(page: Page, url: str, *, timeout_ms: int = 75_000,
                     referer: str | None = None) -> bool:
    """Robust goto that handles slow residential proxies without failing
    the whole session on the first hiccup. Strategy:
      1. Try wait_until="domcontentloaded" with the caller's timeout.
      2. On timeout, if the page committed ANY URL (not about:blank),
         assume the HTML started arriving and proceed — the entry
         function's own scroll / click will wait for selectors as needed.
      3. Otherwise retry once with wait_until="commit" which only waits
         for the first byte, then give the page a brief settle window.
      4. v0.12.92: "Navigation interrupted by another navigation" = a
         prior load is still pending. Wait for it to settle, then retry.
    Returns True on success, False if both attempts failed. Entry
    functions should treat False as "pick another entry source"."""
    import asyncio as _aio
    from patchright.async_api import TimeoutError as PwTimeout
    kwargs = {"wait_until": "domcontentloaded", "timeout": timeout_ms}
    if referer:
        kwargs["referer"] = referer
    try:
        await page.goto(url, **kwargs)
        return True
    except PwTimeout:
        # Did the navigation at least commit?
        try:
            if page.url and page.url != "about:blank" \
                       and not page.url.startswith("chrome-error:"):
                return True
        except Exception:
            pass
    except Exception as e:
        err_str = str(e)
        # v0.12.92: wait for pending nav to settle, then retry.
        if "interrupted by another navigation" in err_str:
            try:
                await page.wait_for_load_state("domcontentloaded",
                                                timeout=10_000)
            except Exception:
                pass
            await _aio.sleep(0.5)
            try:
                await page.goto(url, **kwargs)
                return True
            except Exception:
                pass
        # v0.12.98: transient proxy / network errors — SmartProxy
        # occasionally refuses CONNECT tunnels mid-rotation. Retry
        # 2 times with growing backoff; usually succeeds on #2 or #3.
        TRANSIENT_NET = (
            "ERR_TUNNEL_CONNECTION_FAILED",
            "ERR_PROXY_CONNECTION_FAILED",
            "ERR_CONNECTION_RESET",
            "ERR_CONNECTION_CLOSED",
            "ERR_EMPTY_RESPONSE",
            "ERR_SOCKS_CONNECTION_FAILED",
            "ERR_NETWORK_CHANGED",
            "ERR_NAME_NOT_RESOLVED",
            "ERR_TIMED_OUT",
        )
        if any(code in err_str for code in TRANSIENT_NET):
            for attempt in (1, 2):
                try:
                    await _aio.sleep(0.8 * attempt)
                    await page.goto(url, **kwargs)
                    return True
                except Exception:
                    continue
    # One retry with the loosest wait so SmartProxy's slow handshake
    # doesn't kill the whole session.
    try:
        kwargs["wait_until"] = "commit"
        kwargs["timeout"] = max(timeout_ms, 30_000)
        await page.goto(url, **kwargs)
        await _aio.sleep(2.0)   # let the first chunk of HTML paint
        return True
    except Exception:
        return False


async def dismiss_consent(page: Page, extra_text: list[str] | None = None) -> bool:
    """Click the first visible consent/cookie-banner button we can find.
    Returns True if something was clicked."""
    texts = [
        "Accept all", "Accept All", "I agree", "I Agree", "Allow all",
        "Got it", "OK", "Alle akzeptieren", "Tout accepter",
        "Aceptar todo", "Accetta tutto", "Принять все", "同意",
        "全部接受", "모두 동의", "すべて受け入れる",
    ] + (extra_text or [])
    selectors = ",".join(f'button:has-text("{t}")' for t in texts)
    try:
        btn = await page.query_selector(selectors)
        if btn and await btn.is_visible():
            await btn.click(timeout=3_000)
            await page.wait_for_load_state("domcontentloaded", timeout=5_000)
            return True
    except Exception:
        pass
    return False


def sample_click_rank(rng: random.Random) -> int:
    """Return 0-indexed SERP rank to click. Realistic distribution: most
    clicks go to #1-#3, long tail out to #8. Never below #0."""
    r = rng.random()
    if r < 0.40:
        return 0
    if r < 0.60:
        return 1
    if r < 0.72:
        return 2
    if r < 0.82:
        return 3
    if r < 0.90:
        return 4
    if r < 0.95:
        return 5
    return rng.randint(6, 8)


async def click_first_matching_link(page: Page, selector: str,
                                     hostname: str,
                                     rng: random.Random,
                                     max_scan: int = 25) -> bool:
    """Scan up to max_scan links; click the first whose href host == hostname.
    If none match, pick a reasonable rank (SERP click-noise) and click that."""
    links = await page.query_selector_all(selector)
    target_hits: list[int] = []
    for i, link in enumerate(links[:max_scan]):
        try:
            href = await link.get_attribute("href")
            if not href:
                continue
            # Precedence matters: `urlparse(x).hostname` is None for malformed
            # URLs, and `str in None` raises TypeError. The old form
            # `href and hostname in urlparse(href).hostname or ""` bound as
            # `(href and (hostname in None)) or ""` and threw silently.
            host = urlparse(href).hostname or ""
            if hostname and hostname in host:
                target_hits.append(i)
        except Exception:
            continue

    if target_hits:
        idx = target_hits[0]
    elif links:
        idx = min(sample_click_rank(rng), len(links) - 1)
    else:
        return False

    try:
        await links[idx].scroll_into_view_if_needed(timeout=3_000)
        await page.wait_for_timeout(rng.randint(300, 900))
        await links[idx].click()
        return True
    except Exception:
        return False


async def click_rank_or_match(page: Page, selector: str,
                               target_hostname: str,
                               rng: random.Random,
                               max_scan: int = 30,
                               skip_hosts: tuple[str, ...] = (),
                               skip_patterns: tuple[str, ...] = ()) -> bool:
    """v0.12.93: Preferred SERP click logic — the same shape every search
    engine entry needs. Scan links, filter out search-engine-internal
    URLs, prefer target_hostname matches, otherwise fall back to a
    realistic click rank (0-8). Logs failures so the Debug tab shows
    *why* a search didn't produce a target click."""
    try:
        links = await page.query_selector_all(selector)
    except Exception:
        return False

    valid: list = []
    matched_idx: int | None = None
    for link in links[:max_scan]:
        try:
            href = await link.get_attribute("href")
            if not href or not href.startswith("http"):
                continue
            host = urlparse(href).hostname or ""
            if any(h in host for h in skip_hosts):
                continue
            if any(p in href for p in skip_patterns):
                continue
            valid.append(link)
            if target_hostname and target_hostname in host and matched_idx is None:
                matched_idx = len(valid) - 1
        except Exception:
            continue

    if not valid:
        return False

    idx = matched_idx if matched_idx is not None \
          else min(sample_click_rank(rng), len(valid) - 1)
    link = valid[idx]
    try:
        box = await link.bounding_box()
        if box:
            # page.mouse — SERP has no Actor dependency in this helper
            try:
                await page.mouse.move(
                    box["x"] + box["width"] / 2,
                    box["y"] + box["height"] / 2,
                )
            except Exception:
                pass
        await page.wait_for_timeout(rng.randint(250, 700))
        await link.click()
        try:
            await page.wait_for_load_state("domcontentloaded", timeout=30_000)
        except Exception:
            pass
        return True
    except Exception:
        return False


async def dismiss_consent_loop(page: Page, rng: random.Random,
                                attempts: int = 3) -> bool:
    """v0.12.93: Loop-based consent dismissal — handles multi-layer
    consent walls (overlay → reload → iframe)."""
    texts = [
        "Accept all", "Accept", "I agree", "Agree",
        "Alle akzeptieren", "Tout accepter", "Aceptar todo",
        "Accetta tutto", "Reject all", "すべて同意する",
        "同意", "모두 동의", "Принять все",
    ]
    hit = False
    for _ in range(attempts):
        clicked = False
        for text in texts:
            try:
                btn = await page.query_selector(f'button:has-text("{text}")')
                if btn and await btn.is_visible():
                    await page.wait_for_timeout(rng.randint(200, 600))
                    await btn.click(timeout=4_000)
                    await page.wait_for_timeout(1_200)
                    hit = True
                    clicked = True
                    break
            except Exception:
                continue
        if not clicked:
            break
    return hit
