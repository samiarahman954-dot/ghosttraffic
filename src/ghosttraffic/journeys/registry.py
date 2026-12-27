"""Traffic-source registry: geo-gate, device-gate, trust-weight, and the mix
sampler. Planners call `sample_entry()` with a profile and a campaign-level
weight override; the sampler returns the id of the next entry to run."""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Mapping


@dataclass(frozen=True)
class SourceSpec:
    """Metadata for one entry source."""
    id: str
    default_weight: float
    device_filter: frozenset[str] = frozenset({"mobile", "desktop"})
    geo_allow: frozenset[str] | None = None   # None = every country
    geo_block: frozenset[str] = frozenset()
    needs_keyword: bool = False               # search engines need one
    trust_tier: str = "A"                     # S/A/B/C/D/F


# Compact per-source metadata. Weights are the DEFAULT recommended mix;
# each campaign can override via `entry_mix`.
SOURCES: dict[str, SourceSpec] = {
    # S-tier: search
    # v0.12.112 — Google weight 28→12. SmartProxy residential IPs often
    # trigger Google's "unusual traffic" bot wall on first query. When
    # Google blocks ~30-50% of sessions, the retry chain cascades through
    # Bing/Yahoo which block the same IP. Lower weight → fewer cascades →
    # higher success rate. Direct-type sources (short_url/bookmark) now
    # share the weight so overall referrer mix stays natural.
    "google":           SourceSpec("google",          12.0, trust_tier="S", needs_keyword=True),
    "bing":             SourceSpec("bing",             8.0, trust_tier="S", needs_keyword=True),
    "duckduckgo":       SourceSpec("duckduckgo",       3.0, trust_tier="S", needs_keyword=True),
    "yahoo":            SourceSpec("yahoo",            3.0, trust_tier="S", needs_keyword=True),
    "yandex":           SourceSpec("yandex",           5.0, trust_tier="S", needs_keyword=True,
                                   geo_allow=frozenset({"RU", "BY", "KZ", "UZ", "KG", "AM"})),
    "baidu":            SourceSpec("baidu",            5.0, trust_tier="S", needs_keyword=True,
                                   geo_allow=frozenset({"CN", "HK"})),
    "naver":            SourceSpec("naver",            4.0, trust_tier="S", needs_keyword=True,
                                   geo_allow=frozenset({"KR"})),
    "google_news":      SourceSpec("google_news",      3.0, trust_tier="S"),
    "google_discover":  SourceSpec("google_discover",  3.0, trust_tier="S",
                                   device_filter=frozenset({"mobile"})),
    # A-tier: social
    "facebook":         SourceSpec("facebook",         8.0, trust_tier="A"),
    "instagram":        SourceSpec("instagram",        7.0, trust_tier="A",
                                   device_filter=frozenset({"mobile"})),
    "tiktok":           SourceSpec("tiktok",           6.0, trust_tier="A",
                                   device_filter=frozenset({"mobile"})),
    "twitter":          SourceSpec("twitter",          4.0, trust_tier="A"),
    # Reddit has strict Cloudflare bot detection — most residential
    # proxy IPs trigger the "blocked by network security" page.
    # Weight dropped from 4.0 to 1.0 so it's rarely picked; still
    # kept non-zero in case a profile IP happens to pass its check.
    "reddit":           SourceSpec("reddit",           1.0, trust_tier="A"),
    "pinterest":        SourceSpec("pinterest",        2.5, trust_tier="A"),
    # B-tier: messaging / dark social
    "whatsapp":         SourceSpec("whatsapp",         2.5, trust_tier="B"),
    "telegram":         SourceSpec("telegram",         2.0, trust_tier="B"),
    "discord":          SourceSpec("discord",          1.5, trust_tier="B"),
    # C-tier: content
    "quora":            SourceSpec("quora",            2.0, trust_tier="C"),
    "medium":           SourceSpec("medium",           1.5, trust_tier="C"),
    "news_aggregator":  SourceSpec("news_aggregator",  3.0, trust_tier="C"),
    # D-tier: utility — bookmark / short_url bumped up so they
    # dominate the "no referrer / direct-looking" slot in sitepulse.
    # Real users mostly RE-visit via bookmark, not type URL.
    # v0.12.112 — bumped to absorb Google weight reduction (was 5/2/3.5)
    "short_url":        SourceSpec("short_url",       10.0, trust_tier="D"),
    "push":             SourceSpec("push",             4.0, trust_tier="D"),
    "bookmark":         SourceSpec("bookmark",         7.5, trust_tier="D"),
    # F-tier: raw direct — dropped from 1.0 to 0.3 in v0.12.91.
    # Chef's CSV showed ~33% direct traffic (should be ~10-15% real
    # organic max). Direct is a bot signature when over-represented
    # because real users type URLs rarely. Keep 0.3 so it's still in
    # the mix (some direct IS realistic) but it's now a background
    # trickle instead of a visible cluster.
    "direct":           SourceSpec("direct",           0.3, trust_tier="F"),
    # legacy "social" bucket (dispatches to a social sub-source)
    "social":           SourceSpec("social",           0.0, trust_tier="A"),
}


def eligible_for(profile_geo: str, profile_device: str,
                 has_keyword: bool) -> dict[str, float]:
    """Return {source_id: default_weight} for every source that is valid for
    this profile right now. Sources that need a keyword and have none are
    dropped. Geo and device gates are applied."""
    out: dict[str, float] = {}
    for sid, spec in SOURCES.items():
        if sid == "social":
            continue  # not a direct target of sampling
        if spec.needs_keyword and not has_keyword:
            continue
        if profile_device not in spec.device_filter:
            continue
        if spec.geo_allow is not None and profile_geo not in spec.geo_allow:
            continue
        if profile_geo in spec.geo_block:
            continue
        out[sid] = spec.default_weight
    return out


def sample_entry(profile_geo: str, profile_device: str,
                 has_keyword: bool,
                 override: Mapping[str, float] | None = None,
                 rng: random.Random | None = None) -> str:
    """Weighted pick of a source id. `override` wins per-key over defaults;
    unknown ids in override are ignored. If the eligible set collapses to
    empty (impossible unless caller passed restricting overrides), fall back
    to 'direct' which is always valid."""
    rng = rng or random.Random()
    eligible = eligible_for(profile_geo, profile_device, has_keyword)
    if override:
        # Keep only keys that are both in override AND still eligible.
        merged = {k: float(override[k]) for k in override
                  if k in eligible and override[k] > 0}
        # If override empty after filtering, fall back to defaults.
        if merged:
            eligible = merged

    # Per-pick ±20% jitter on each weight so the aggregate distribution
    # over many sessions never hits the exact same ratio — a fixed
    # "35% Google / 15% Bing" mix is a learnable pattern. Variance
    # keeps the mean roughly in the default distribution, but no two
    # sampling bursts land identical.
    jittered = {sid: max(0.01, w * (1.0 + rng.uniform(-0.2, 0.2)))
                for sid, w in eligible.items()}

    total = sum(jittered.values())
    if total <= 0:
        return "direct"

    x = rng.random() * total
    acc = 0.0
    for sid, w in jittered.items():
        acc += w
        if x <= acc:
            return sid
    return list(jittered.keys())[-1]
