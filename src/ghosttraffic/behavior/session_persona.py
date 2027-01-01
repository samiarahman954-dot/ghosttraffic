"""Session persona — per-session randomization to defeat fixed-pattern
detection. Instead of every session dwelling 90-300s uniformly,
real-user distribution is power-law:
  60% = normal read (90-300s)
  20% = skim (30-90s)
  10% = deep read (300-900s)
  10% = quick bounce (5-20s)

Each persona also varies scroll depth, click probability,
multi-page likelihood. The result: no two sessions look the same,
no distributional pattern a detector can lock onto."""
from __future__ import annotations

import random
from dataclasses import dataclass


@dataclass(frozen=True)
class SessionPersona:
    """One session's behavioral envelope."""
    name: str
    dwell_min: float
    dwell_max: float
    scroll_depth_min: float
    scroll_depth_max: float
    smartlink_click_prob: float
    multi_page_prob: float
    return_to_origin_prob: float
    abandon_early_prob: float  # chance of just leaving quickly


# Weighted persona pool matching real web analytics distributions.
# Weights sum to 1.0 — power-law favoring "normal" visitor.
# v0.12.161 — chef order: smartlink + popunder clicks are SEPARATE
# metrics in Adsterra; they do NOT inflate CTR (which is regular-ad-
# clicks / impressions). So clicking smartlink on EVERY session is
# safe and maximizes revenue. Also: raise multi_page_prob so more
# pages → more impressions per session.
_PERSONAS = [
    (0.60, SessionPersona(
        name="normal",
        dwell_min=120.0, dwell_max=360.0,
        scroll_depth_min=0.50, scroll_depth_max=0.85,
        smartlink_click_prob=0.95,  # v161: was 0.15 — always click
        multi_page_prob=0.95,       # v161: was 0.60
        return_to_origin_prob=0.30,
        abandon_early_prob=0.0,
    )),
    (0.20, SessionPersona(
        name="skim",
        dwell_min=45.0, dwell_max=120.0,
        scroll_depth_min=0.25, scroll_depth_max=0.55,
        smartlink_click_prob=0.85,  # v161: was 0.08
        multi_page_prob=0.80,       # v161: was 0.25
        return_to_origin_prob=0.10,
        abandon_early_prob=0.0,
    )),
    (0.10, SessionPersona(
        name="deep_read",
        dwell_min=360.0, dwell_max=900.0,
        scroll_depth_min=0.80, scroll_depth_max=1.0,
        smartlink_click_prob=0.98,  # v161: was 0.25
        multi_page_prob=0.98,       # v161: was 0.85
        return_to_origin_prob=0.55,
        abandon_early_prob=0.0,
    )),
    (0.10, SessionPersona(
        name="quick_bounce",
        dwell_min=8.0, dwell_max=25.0,
        scroll_depth_min=0.0, scroll_depth_max=0.15,
        smartlink_click_prob=0.60,  # v161: was 0.0 — even bounces click
        multi_page_prob=0.0,
        return_to_origin_prob=0.0,
        abandon_early_prob=1.0,
    )),
]


def pick_persona(rng: random.Random | None = None) -> SessionPersona:
    """Return a random persona weighted by real-user distribution."""
    r = rng or random.Random()
    pick = r.random()
    cum = 0.0
    for weight, persona in _PERSONAS:
        cum += weight
        if pick <= cum:
            return persona
    return _PERSONAS[0][1]


def dwell_for_persona(persona: SessionPersona,
                      rng: random.Random | None = None) -> float:
    """Pick a dwell time within the persona's range — uniform within
    the band, but the band itself varies per persona so the overall
    distribution is a mixture (power-law), not uniform."""
    r = rng or random.Random()
    return r.uniform(persona.dwell_min, persona.dwell_max)
