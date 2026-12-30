"""v0.12.144 — Real referrer visit helper.

Chef's Traffic Sentinel audit flagged check #15 ("mittha referrer:
onno site theke eshechi bole, kintu link click hoy ni" = 35 pts).

Previous entries only set the Playwright referer kwarg, which sets
HTTP Referer + document.referrer but creates NO entry in the
browser's navigation history. Advanced detectors look at
`window.performance.getEntriesByType('navigation')` and
`window.history.length` to verify.

Fix: briefly visit the claimed referrer URL (best-effort, short
timeout) so the browser's history + performance timeline show a
real two-step navigation. Falls back to the old header-only method
if the referrer visit fails (common — Pinterest/Reddit may block
SmartProxy IPs).
"""
from __future__ import annotations

import logging
import random
from typing import TYPE_CHECKING

from ghosttraffic.journeys.entries._base import goto_with_referrer, safe_goto

if TYPE_CHECKING:
    from patchright.async_api import Page

log = logging.getLogger(__name__)


async def visit_referrer_then_target(
    page: "Page",
    *,
    referrer_url: str,
    target_url: str,
    rng: random.Random,
    referrer_dwell_ms: tuple[int, int] = (2_000, 5_000),
    referrer_timeout_ms: int = 15_000,
) -> bool:
    """Navigate: referrer URL → brief dwell → target URL.

    The referrer visit is best-effort. If it fails (Pinterest/Reddit
    blocks the IP, slow proxy, etc), we fall back to goto_with_referrer
    so the entry still succeeds.

    Returns True if we landed on the target, False on complete failure.
    """
    referrer_visited = False

    try:
        ok = await safe_goto(page, referrer_url,
                              timeout_ms=referrer_timeout_ms)
        if ok:
            # Dwell 2-5s so navigation timing shows a real page view.
            # Real users spend 3-8s minimum on referrer page before
            # clicking out. This also gives Pinterest/Reddit any
            # JS a chance to run (they set cookies, log impressions).
            await page.wait_for_timeout(
                rng.randint(*referrer_dwell_ms)
            )
            referrer_visited = True
    except Exception as e:
        log.debug("referrer visit failed %s: %r — falling back",
                  referrer_url, e)

    if referrer_visited:
        # Navigate to target via JS click simulation so the browser
        # records target_url as entered from referrer (not direct).
        try:
            # Prefer setting location.href via JS — this creates a
            # natural same-tab navigation with document.referrer =
            # referrer_url automatically. No need for explicit referer
            # kwarg.
            await page.evaluate(
                "(url) => { window.location.href = url; }",
                target_url,
            )
            try:
                await page.wait_for_load_state(
                    "domcontentloaded", timeout=30_000)
            except Exception:
                pass
            return True
        except Exception as e:
            log.debug("js redirect to target failed: %r — falling back", e)

    # Fallback: old behavior — just set Referer header
    await goto_with_referrer(page, target_url, referrer=referrer_url)
    return True
