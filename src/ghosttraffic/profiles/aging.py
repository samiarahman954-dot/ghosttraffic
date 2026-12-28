"""Nursery profile aging simulator.

Fresh profiles historically just sat in the nursery for 7 days doing
nothing — "aged" by clock only. A smarter model: give each nursery
profile a sparse synthetic "pre-launch browsing history" so when they
graduate to active, their state (cookies for X sites, localStorage for
Y, bookmark hints) looks lived-in.

This module records hypothetical browsing events into the profile row's
`seed_history` JSON column. The browser launcher reads this at session
start and seeds cookies/localStorage before the real session begins.

Called by the cron runner once an hour: for each nursery profile aged
>= 24h without a seed, generate 20-50 synthetic history items spread
over the profile's would-be previous week."""
from __future__ import annotations

import logging
import random
import time
from datetime import datetime, timedelta, timezone
from typing import Any

log = logging.getLogger(__name__)


# Pools by interest tag — real-feeling site lists per vertical. Keep
# small, high-trust. Selected so mixing across profiles looks like
# different real people with different interests.
# v0.12.86: removed sites that block residential-proxy automation
# on sight (amazon, ebay, etsy, imdb, reddit, pinterest, linkedin,
# quora). Replaced shopping/entertainment/social with low-detection
# alternatives from the same categories.
_INTEREST_SITES: dict[str, list[str]] = {
    "tech":          ["news.ycombinator.com", "arstechnica.com",
                      "theverge.com", "techcrunch.com"],
    "finance":       ["bloomberg.com", "cnbc.com", "investopedia.com",
                      "reuters.com/markets"],
    "shopping":      ["target.com", "walmart.com", "costco.com"],
    "entertainment": ["youtube.com", "rottentomatoes.com", "metacritic.com"],
    "sports":        ["bbc.com/sport", "skysports.com"],
    "news":          ["cnn.com", "bbc.com", "reuters.com", "nytimes.com"],
    "social":        ["medium.com"],  # was reddit/twitter/facebook — all block
    "weather":       ["weather.com", "accuweather.com"],
}


def synthesize_history(interests: list[str], *,
                        count: int | None = None) -> list[dict[str, Any]]:
    """Return a list of `{site, visited_at, duration_s}` items, spread
    across the past 7 days, weighted by the profile's interests plus
    some random "everybody browses these" sites."""
    count = count or random.randint(20, 50)
    pool: list[str] = []
    for tag in interests:
        pool.extend(_INTEREST_SITES.get(tag, []))
    # Always a chunk of general-population sites
    pool.extend(_INTEREST_SITES["news"])
    pool.extend(_INTEREST_SITES["weather"])
    if not pool:
        pool = _INTEREST_SITES["news"]
    # v0.12.131 — timezone-aware so later comparisons with DB
    # (which stores aware datetime) don't raise TypeError.
    now = datetime.now(timezone.utc)
    out = []
    for _ in range(count):
        days_ago = random.uniform(0.5, 7.0)
        when = now - timedelta(days=days_ago)
        out.append({
            "site":        random.choice(pool),
            "visited_at":  when.isoformat(),
            "duration_s":  random.randint(8, 240),
        })
    out.sort(key=lambda e: e["visited_at"])
    return out


def seed_if_needed(profile: Any) -> bool:
    """If this nursery profile has no seed history and was created > 24h
    ago, write one. Returns True if we seeded.

    `profile` is a SQLAlchemy Profile row with a .seed_history column
    (JSON) and .interests, .created_at, .state."""
    if getattr(profile, "seed_history", None):
        return False
    created = getattr(profile, "created_at", None)
    if created:
        # v0.12.131 — DB stores created_at as timezone-aware; compare
        # against tz-aware now to avoid TypeError.
        now_tz = datetime.now(timezone.utc)
        # Defensive: if some legacy row is naive, coerce it.
        if created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)
        if (now_tz - created).total_seconds() < 86400:
            return False
    interests = getattr(profile, "interests", []) or []
    profile.seed_history = synthesize_history(interests)
    log.info("aging: seeded %d history events into profile %s",
             len(profile.seed_history), str(profile.id)[:8])
    return True
