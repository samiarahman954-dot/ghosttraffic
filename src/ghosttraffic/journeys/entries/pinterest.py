from __future__ import annotations

import random

from ghosttraffic.behavior.actor import Actor
from ghosttraffic.journeys.entries._referrer_visit import (
    visit_referrer_then_target,
)


async def enter_via_pinterest(actor: Actor, *, target_url: str,
                               rng: random.Random | None = None,
                               **_: object) -> bool:
    rng = rng or random.Random()
    pin_id = rng.randint(10_000_000_000, 999_999_999_999)
    ref = f"https://www.pinterest.com/pin/{pin_id}/"
    # v0.12.144 — actually visit Pinterest briefly so browser history
    # + performance timeline show two-step navigation (defeats Traffic
    # Sentinel check #15 "referrer claim no click" = 35 pts).
    await visit_referrer_then_target(
        actor.page, referrer_url=ref, target_url=target_url, rng=rng,
    )
    await actor.page.wait_for_timeout(rng.randint(500, 1400))
    return True
