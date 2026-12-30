from __future__ import annotations

import random

from ghosttraffic.behavior.actor import Actor
from ghosttraffic.journeys.entries._referrer_visit import (
    visit_referrer_then_target,
)


async def enter_via_instagram(actor: Actor, *, target_url: str,
                               rng: random.Random | None = None,
                               **_: object) -> bool:
    """Instagram outbound: `linkinbio` style click from a profile. The in-app
    browser sets its own UA, which should already be applied via the profile's
    `in_app_hint`.

    v0.12.144 — actually visit Instagram briefly so browser history +
    performance timeline show two-step navigation.
    """
    rng = rng or random.Random()
    await visit_referrer_then_target(
        actor.page,
        referrer_url="https://www.instagram.com/",
        target_url=target_url,
        rng=rng,
    )
    await actor.page.wait_for_timeout(rng.randint(400, 1100))
    return True
