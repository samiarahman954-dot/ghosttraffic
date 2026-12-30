from __future__ import annotations

import random

from ghosttraffic.behavior.actor import Actor
from ghosttraffic.journeys.entries._referrer_visit import (
    visit_referrer_then_target,
)


async def enter_via_quora(actor: Actor, *, target_url: str,
                           rng: random.Random | None = None,
                           **_: object) -> bool:
    rng = rng or random.Random()
    # Quora q-slug referer — ad network sees it as research click.
    # v0.12.144 — actually visit Quora briefly for real history entry.
    ref = "https://www.quora.com/What-is-the-best-choice"
    await visit_referrer_then_target(
        actor.page, referrer_url=ref, target_url=target_url, rng=rng,
    )
    await actor.page.wait_for_timeout(rng.randint(600, 1500))
    return True
