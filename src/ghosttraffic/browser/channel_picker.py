"""v0.12.111 — Multi-browser channel rotation.

Fix: Browser version uniform across all sessions (aggregate tell)
Soln: Pick browser channel per-session, weighted mix.

Playwright supports these Chromium-based channels:
  - "chrome"       — Google Chrome Stable
  - "chrome-beta"  — Google Chrome Beta
  - "msedge"       — Microsoft Edge Stable
  - "msedge-beta"  — Microsoft Edge Beta

If the chosen channel's binary isn't installed, controller.py falls
back to bundled Chromium (logged in debug). So safe to ask for Edge
even if chef only has Chrome — gets diversity when both installed.

Picks are deterministic per profile.id so the same profile always
looks like the same browser (returning-visitor coherence).
"""
from __future__ import annotations

import hashlib

# Weighted distribution: 60% Chrome, 30% Edge, 10% Chrome Beta
# Edge chosen heavily because:
#   - Chef's PC has Edge installed (confirmed)
#   - Edge is Chromium-based but different binary signature
#   - Real web traffic has Edge at 12-15% (so 30% is slightly over
#     but gives good diversity signal)
_CHANNELS = [
    ("chrome", 60),
    ("msedge", 30),
    ("chrome-beta", 10),
]


def pick_channel(profile_id: str | None) -> str:
    """Deterministic browser channel for a profile id."""
    if not profile_id:
        return "chrome"
    # Hash profile id → integer in [0, 100)
    h = int(hashlib.sha256(str(profile_id).encode()).hexdigest(), 16)
    bucket = h % 100
    cum = 0
    for channel, weight in _CHANNELS:
        cum += weight
        if bucket < cum:
            return channel
    return _CHANNELS[-1][0]


def describe_distribution() -> dict:
    """Describe the channel distribution for UI/audit."""
    return {
        "channels": [
            {"name": name, "weight_pct": wt}
            for name, wt in _CHANNELS
        ],
        "total_weight": sum(w for _, w in _CHANNELS),
    }
