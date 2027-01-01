from __future__ import annotations

import random

from ghosttraffic.behavior.actor import Actor
from ghosttraffic.journeys.entries._referrer_visit import (
    visit_referrer_then_target,
)


async def enter_via_google_news(actor: Actor, *, target_url: str,
                                 rng: random.Random | None = None,
                                 **_: object) -> bool:
    """v0.12.178 — use the two-hop referrer visit instead of the
    header-only goto. Chef's Sentinel visit 2 (2027-01-01 13:50)
    flagged "Forged referrer +35" with "Referrer: news.google.com,
    Sec-Fetch-Site: none". The one-shot goto sets the Referer header
    but Chromium re-writes Sec-Fetch-Site based on actual initiator
    context (which is 'none' for a bare goto). visit_referrer_then_
    target performs a real news.google.com dwell, then window.
    location.href to target — Chromium sees a real initiator and
    writes Sec-Fetch-Site: cross-site naturally.
    """
    rng = rng or random.Random()
    await visit_referrer_then_target(
        actor.page,
        referrer_url="https://news.google.com/",
        target_url=target_url,
        rng=rng,
    )
    await actor.page.wait_for_timeout(rng.randint(500, 1300))
    return True
