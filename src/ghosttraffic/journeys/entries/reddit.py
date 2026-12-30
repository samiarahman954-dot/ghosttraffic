from __future__ import annotations

import random

from ghosttraffic.behavior.actor import Actor
from ghosttraffic.journeys.entries._referrer_visit import (
    visit_referrer_then_target,
)


_SUBS = ["technology", "gadgets", "frugal", "deals", "buildapc",
         "marketingresearch", "AskReddit", "LifeProTips"]


async def enter_via_reddit(actor: Actor, *, target_url: str,
                            rng: random.Random | None = None,
                            **_: object) -> bool:
    rng = rng or random.Random()
    sub = rng.choice(_SUBS)
    # Use old.reddit.com — lower JS burden, less bot detection,
    # still a valid Reddit referrer.
    ref = f"https://old.reddit.com/r/{sub}/"
    await visit_referrer_then_target(
        actor.page, referrer_url=ref, target_url=target_url, rng=rng,
    )
    await actor.page.wait_for_timeout(rng.randint(400, 1200))
    return True
