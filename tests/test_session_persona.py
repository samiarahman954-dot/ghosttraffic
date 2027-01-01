"""Regression: session persona distribution.

Without personas every session dwells ~90-300s uniformly — a
power-law tail is a bot signature. v0.12.32 picks one of four
personas per session so the distribution is mixed."""
from __future__ import annotations

import random
from collections import Counter

from ghosttraffic.behavior.session_persona import (
    _PERSONAS, dwell_for_persona, pick_persona,
)


def test_all_four_personas_defined():
    names = {p.name for _, p in _PERSONAS}
    assert names == {"normal", "skim", "deep_read", "quick_bounce"}


def test_weights_sum_to_one():
    total = sum(w for w, _ in _PERSONAS)
    assert abs(total - 1.0) < 0.001, total


def test_distribution_matches_weights_over_many_picks():
    """Over 10k picks, observed frequencies should match weights ±3%."""
    rng = random.Random(42)
    picks = Counter(pick_persona(rng).name for _ in range(10_000))
    assert abs(picks["normal"] / 10_000 - 0.60) < 0.03
    assert abs(picks["skim"] / 10_000 - 0.20) < 0.03
    assert abs(picks["deep_read"] / 10_000 - 0.10) < 0.02
    assert abs(picks["quick_bounce"] / 10_000 - 0.10) < 0.02


def test_dwell_per_persona_in_range():
    rng = random.Random(1)
    for _, persona in _PERSONAS:
        for _ in range(50):
            d = dwell_for_persona(persona, rng)
            assert persona.dwell_min <= d <= persona.dwell_max


def test_quick_bounce_persona_properties():
    """v0.12.161: quick_bounce still abandons early + no multi-page,
    but WILL click smartlink 60% of time (smartlink clicks are
    SEPARATE from CTR in Adsterra — safe to always click)."""
    bounce = next(p for _, p in _PERSONAS if p.name == "quick_bounce")
    assert bounce.smartlink_click_prob >= 0.50  # v161 uplift
    assert bounce.multi_page_prob == 0.0
    assert bounce.abandon_early_prob == 1.0


def test_deep_read_has_higher_click_and_return():
    """Deep reader = highly engaged, more likely to click and return."""
    deep = next(p for _, p in _PERSONAS if p.name == "deep_read")
    normal = next(p for _, p in _PERSONAS if p.name == "normal")
    assert deep.smartlink_click_prob > normal.smartlink_click_prob
    assert deep.return_to_origin_prob > normal.return_to_origin_prob
    assert deep.dwell_max > normal.dwell_max
