from __future__ import annotations

import random

from ghosttraffic.campaigns.schema import Campaign
from ghosttraffic.db.models import Profile
from ghosttraffic.journeys.registry import sample_entry
from ghosttraffic.journeys.types import JourneyPlan, Step, StepKind

# Multi-hop referrer seeds: used when campaign.referrer_chain_depth > 0.
# The planner emits that many "warmup" steps before the main entry, each
# visiting one of these so the final target lands with a real-looking chain.
REFERRER_CHAIN_SEEDS = (
    "https://www.google.com/",
    "https://duckduckgo.com/",
    "https://www.wikipedia.org/",
    "https://news.ycombinator.com/",
    "https://www.pinterest.com/",
)


def _pick_weighted(weights: dict[str, float], rng: random.Random) -> str:
    items = [(k, v) for k, v in weights.items() if v > 0]
    if not items:
        return ""
    total = sum(v for _, v in items)
    r = rng.random() * total
    acc = 0.0
    for k, v in items:
        acc += v
        if r <= acc:
            return k
    return items[-1][0]


def _pick_target_url(campaign: Campaign, rng: random.Random) -> str:
    pool = [campaign.target_url] + list(campaign.target_urls_extra or [])
    return rng.choice(pool) if pool else campaign.target_url


def build_plan(campaign: Campaign, profile: Profile,
               rng: random.Random | None = None) -> JourneyPlan:
    rng = rng or random.Random()

    # Pick a session persona — defeats the "every session dwells the
    # same" fixed-pattern tell. Each persona owns its own dwell band,
    # click probability and multi-page likelihood, so the aggregate
    # distribution is a mixture (power-law), not a single uniform band.
    from ghosttraffic.behavior.session_persona import pick_persona
    persona = pick_persona(rng)

    # Full v0.5.0 registry sampler — honors geo/device gates and uses
    # campaign.entry_weights as the override map. Legacy 4-source weights
    # remain valid; new source ids (yandex, tiktok, whatsapp, ...) just slot in.
    has_kw = bool(campaign.target_keywords)
    entry = sample_entry(
        profile_geo=profile.geo_country,
        profile_device=profile.device_type.value,
        has_keyword=has_kw,
        override=campaign.entry_weights or None,
        rng=rng,
    )
    target_url = _pick_target_url(campaign, rng)

    kws = campaign.target_keywords or ["random"]
    profile_kws = profile.search_keywords or []
    matched = [k for k in kws if any(pk.lower() in k.lower() for pk in profile_kws)]
    keyword = rng.choice(matched or kws)

    steps: list[Step] = []
    est = 0.0

    # Optional deeper referrer chain — happens BEFORE entry so the
    # chain goes: referrer hops → entry source → target. Running them
    # after entry would make the bot leave the target and come back,
    # which (a) looks unnatural to detectors and (b) makes chef see
    # "target → source → target" flashing as the real target page
    # gets abandoned mid-dwell. Keep warmup upstream of entry.
    #
    # v0.12.123 — chef requested auto-weighted hop count favoring 3:
    #   3 hops: 50% (natural research-journey trail)
    #   2 hops: 30%
    #   1 hop:  15%
    #   0 hops:  5% (rare direct arrival)
    # Only triggered when campaign.referrer_chain_depth >= 1 (chef
    # opted in). When set to 0, no chain. Setting 1-3 enables the
    # weighted random pool and the value acts as MAX cap.
    _max_depth = max(0, min(3, campaign.referrer_chain_depth))
    if _max_depth >= 1:
        _choices = [0, 1, 2, 3]
        _weights = [5, 15, 30, 50]
        # Clamp by the max the campaign chose (e.g., max=2 → no 3s)
        _choices = [c for c in _choices if c <= _max_depth]
        _weights = _weights[:len(_choices)]
        chosen_depth = rng.choices(_choices, weights=_weights, k=1)[0]
    else:
        chosen_depth = 0
    for i in range(chosen_depth):
        seed = rng.choice(REFERRER_CHAIN_SEEDS)
        steps.append(Step(kind=StepKind.warmup,
                          label=f"ref_hop_{i}",
                          payload={"n": 1, "fixed_url": seed}))
        est += 25

    # General warmup — decoy browsing BEFORE entry to seed the cookie
    # bank and make the profile look like it's been browsing before
    # arriving at chef's target. Was previously AFTER entry, which
    # abandoned the target mid-dwell.
    if campaign.warmup_enabled:
        n = rng.randint(campaign.warmup_sites_min, campaign.warmup_sites_max)
        if n > 0:
            steps.append(Step(kind=StepKind.warmup,
                              label=f"warmup:{n}sites", payload={"n": n}))
            est += n * 30

    steps.append(Step(
        kind=StepKind.entry, label=f"entry:{entry}",
        payload={"method": entry, "keyword": keyword,
                 "target_url": target_url,
                 "target_hostname": campaign.target_hostname,
                 "find_by_hostname": campaign.serp_find_by_hostname},
    ))
    est += 45

    # Blend persona bounds with campaign bounds — the inner range
    # (max of mins, min of maxes) keeps chef's campaign limits as a
    # safety floor/ceiling while persona varies within them. A quick
    # bounce still never dwells 300s on a chef-set 90-300s campaign.
    dwell_min = max(campaign.target_dwell_seconds_min, persona.dwell_min)
    dwell_max = min(campaign.target_dwell_seconds_max, persona.dwell_max)
    if dwell_min > dwell_max:
        dwell_min, dwell_max = (
            campaign.target_dwell_seconds_min,
            campaign.target_dwell_seconds_max,
        )
    steps.append(Step(
        kind=StepKind.target, label="target_dwell",
        payload={"min_seconds": dwell_min, "max_seconds": dwell_max,
                 "persona": persona.name},
    ))
    est += (dwell_min + dwell_max) / 2

    # v0.12.161 — chef order: smartlink + popunder clicks are SEPARATE
    # from regular ad clicks in Adsterra. They do NOT count toward CTR
    # (which is clicks/impressions on display-ad units). So we can click
    # smartlink on EVERY session without fraud flag. Use persona's
    # probability directly (persona values now 0.85-0.98). Campaign
    # ceiling only respected if explicitly set BELOW persona's floor —
    # otherwise persona wins.
    click_p = persona.smartlink_click_prob
    if campaign.smartlink_click_probability > 0 \
       and campaign.smartlink_click_probability < click_p:
        # Chef explicitly asked for less — respect it
        click_p = campaign.smartlink_click_probability

    # v0.12.89 — CTR governor can suppress clicks when rolling CTR
    # exceeds configured cap. v0.12.161: skip governor for smartlinks
    # since they don't enter CTR calculation anyway.
    # (governor still runs for display-ad clicks elsewhere)

    if rng.random() < click_p:
        steps.append(Step(kind=StepKind.smartlink, label="smartlink_click",
                          payload={"selector": campaign.smartlink_selector,
                                   "url": campaign.smartlink_url}))
        steps.append(Step(kind=StepKind.offer_dwell, label="offer_dwell",
                          payload={"min_seconds": 20, "max_seconds": 60}))
        est += 40

    steps.append(Step(kind=StepKind.exit, label="exit", payload={}))

    return JourneyPlan(campaign_id=campaign.id, profile_id=str(profile.id),
                       steps=steps, estimated_duration_seconds=est)
