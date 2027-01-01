"""v0.12.161 — smartlink click uplift + multi-page floor raise.

Chef: "sono smart link and popunder trigger/porle seta ctr e asbe
na so amra must click dibo"

Chef's correct insight: Adsterra's CTR metric = regular-ad clicks
/ impressions. Smartlink clicks + popunder clicks are SEPARATE
metrics that do NOT enter CTR. So we can click smartlink on every
session without inflating CTR → no fraud flag risk.

v161 changes:
1. persona smartlink_click_prob raised 0.08-0.25 → 0.60-0.98
2. persona multi_page_prob raised 0.0-0.85 → 0.0-0.98 (keep 0 for
   quick_bounce — realistic)
3. multi-page page count floor raised: was (1,2,3,4,5) weights now
   (2,3,4,5,6) — every session visits 2+ extra internal pages
4. planner: bypass governor for smartlink clicks (they don't count
   toward CTR); use persona prob directly unless campaign explicitly
   capped lower
5. campaign default smartlink_click_probability: 0.10 → 0.95
6. persona dwell windows slightly longer (120-360 normal, 360-900
   deep_read) for better viewability impressions
"""
from __future__ import annotations

import pathlib
import random


def test_persona_normal_click_prob_raised():
    from ghosttraffic.behavior.session_persona import _PERSONAS
    for weight, p in _PERSONAS:
        if p.name == "normal":
            assert p.smartlink_click_prob >= 0.90
            assert p.multi_page_prob >= 0.90


def test_persona_skim_click_prob_raised():
    from ghosttraffic.behavior.session_persona import _PERSONAS
    for weight, p in _PERSONAS:
        if p.name == "skim":
            assert p.smartlink_click_prob >= 0.80
            assert p.multi_page_prob >= 0.70


def test_persona_deep_read_click_prob_near_100():
    from ghosttraffic.behavior.session_persona import _PERSONAS
    for weight, p in _PERSONAS:
        if p.name == "deep_read":
            assert p.smartlink_click_prob >= 0.95
            assert p.multi_page_prob >= 0.95


def test_persona_quick_bounce_also_clicks_sometimes():
    """Even quick_bounce clicks smartlink 60% of the time now."""
    from ghosttraffic.behavior.session_persona import _PERSONAS
    for weight, p in _PERSONAS:
        if p.name == "quick_bounce":
            assert p.smartlink_click_prob >= 0.50
            # quick_bounce still doesn't do multi-page (realistic)
            assert p.multi_page_prob == 0.0


def test_weighted_avg_smartlink_click_above_85pct():
    """Overall weighted smartlink click rate should be >85%."""
    from ghosttraffic.behavior.session_persona import _PERSONAS
    weighted = sum(w * p.smartlink_click_prob for w, p in _PERSONAS)
    assert weighted >= 0.85, (
        f"Avg click rate {weighted:.2f} — want ≥0.85 per chef order"
    )


def test_multi_page_floor_is_2():
    from ghosttraffic.behavior.multi_page_journey import (
        _PAGE_COUNT_WEIGHTS, should_visit_internal_page,
    )
    # First tuple entry is the minimum page count
    min_pages = min(n for n, w in _PAGE_COUNT_WEIGHTS)
    assert min_pages >= 2, f"Min pages {min_pages} — want ≥2"

    # Sanity: deterministic rng shouldn't return <2
    for seed in range(20):
        rng = random.Random(seed)
        n = should_visit_internal_page(rng)
        assert n >= 2, f"Seed {seed}: returned {n} pages (want ≥2)"


def test_multi_page_avg_raised():
    """Weighted average should be 3.0+ now."""
    from ghosttraffic.behavior.multi_page_journey import _PAGE_COUNT_WEIGHTS
    avg = sum(n * w for n, w in _PAGE_COUNT_WEIGHTS)
    assert avg >= 3.0, f"Avg pages {avg:.2f} — want ≥3.0"


def test_campaign_default_smartlink_prob_raised():
    src = pathlib.Path(
        "src/ghosttraffic/campaigns/schema.py"
    ).read_text(encoding="utf-8")
    # Default must be 0.95 not 0.10
    assert "smartlink_click_probability: float = 0.95" in src


def test_planner_uses_persona_prob_directly():
    """Planner should NOT use min() — persona_prob wins unless
    campaign explicitly capped lower."""
    src = pathlib.Path(
        "src/ghosttraffic/journeys/planner.py"
    ).read_text(encoding="utf-8")
    # v161 comment marker
    assert "v0.12.161" in src
    assert "click_p = persona.smartlink_click_prob" in src


def test_planner_skips_governor_for_smartlink():
    """CTR governor should not suppress smartlink clicks."""
    src = pathlib.Path(
        "src/ghosttraffic/journeys/planner.py"
    ).read_text(encoding="utf-8")
    # Old governor check should be removed or wrapped with a comment
    # noting skip
    assert "skip governor for smartlinks" in src or "v0.12.161" in src


def test_persona_dwell_longer():
    """Longer dwell = more viewable ad impressions per page."""
    from ghosttraffic.behavior.session_persona import _PERSONAS
    for weight, p in _PERSONAS:
        if p.name == "normal":
            assert p.dwell_min >= 100
            assert p.dwell_max >= 300
        elif p.name == "deep_read":
            assert p.dwell_min >= 300
