"""v0.12.109 — Layer 2 (behavioral) variance enhancements.

Adsterra Layer 2 is aggregate statistics + behavior pattern analysis.
Beating it needs MORE variance between sessions, not more stealth.

This module adds the specific variance signals that ML pattern
detection looks for:

  1. Session-level scroll velocity curves (not linear)
  2. Reading-pause distribution (power law, not uniform)
  3. Tab-switch simulation (visibilitychange fires naturally)
  4. Occasional "mis-click + correction" pattern
  5. Variable zoom per session (90%, 100%, 110%)
  6. Mouse drift during idle (not frozen cursor)
  7. Scroll-up corrections (humans scroll back, bots don't)
"""
from __future__ import annotations

import asyncio
import random
from typing import Any


class Layer2Variance:
    """Applies behavior variance tuning per session.

    Create one instance per worker session. The rng is seeded per
    profile so the SAME profile has consistent behavioral baseline
    across visits, but DIFFERENT profiles look different.
    """

    def __init__(self, rng: random.Random):
        self.rng = rng
        # Session-level style picks (fixed for the whole session)
        self.scroll_style = rng.choices(
            ["fast_reader", "slow_reader", "skim", "scanner"],
            weights=[25, 30, 25, 20], k=1)[0]
        self.zoom_level = rng.choices(
            [90, 100, 110], weights=[15, 70, 15], k=1)[0]
        self.misclick_rate = rng.uniform(0.02, 0.08)
        self.scrollback_rate = rng.uniform(0.10, 0.25)
        self.idle_drift_rate = rng.uniform(0.3, 0.6)

    def dwell_distribution(self) -> float:
        """Reading pause between scroll events, in seconds.
        Power-law distribution — most pauses short, few long."""
        base = {
            "fast_reader": 0.4,
            "slow_reader": 1.2,
            "skim":        0.2,
            "scanner":     0.6,
        }[self.scroll_style]
        # Long tail: 90% < 2 base, 10% very long
        if self.rng.random() < 0.9:
            return self.rng.uniform(base * 0.5, base * 2.0)
        return self.rng.uniform(base * 3.0, base * 8.0)

    def should_scroll_back(self) -> bool:
        """Should this scroll be a correction (scroll up)?
        Humans scroll back when they missed something."""
        return self.rng.random() < self.scrollback_rate

    def should_misclick(self) -> bool:
        """Should this click be a near-miss + correction?
        Humans sometimes click near but miss, then correct."""
        return self.rng.random() < self.misclick_rate

    async def apply_zoom(self, page: Any) -> None:
        """Set browser zoom level for this session.
        Real users have varying zoom — some 90%, some 110%."""
        if self.zoom_level == 100:
            return
        try:
            await page.evaluate(
                f"document.body.style.zoom = '{self.zoom_level}%'")
        except Exception:
            pass

    async def simulate_tab_switch(self, page: Any) -> None:
        """Dispatch visibilitychange event to simulate user
        switching tabs briefly. Ad networks check for this signal
        — pure bots never leave the tab."""
        try:
            # Short "away" period
            away_ms = self.rng.randint(400, 2500)
            await page.evaluate(f"""
                Object.defineProperty(document, 'visibilityState',
                  {{ get: () => 'hidden', configurable: true }});
                document.dispatchEvent(new Event('visibilitychange'));
                setTimeout(() => {{
                  Object.defineProperty(document, 'visibilityState',
                    {{ get: () => 'visible', configurable: true }});
                  document.dispatchEvent(new Event('visibilitychange'));
                }}, {away_ms});
            """)
            await asyncio.sleep(away_ms / 1000.0 + 0.1)
        except Exception:
            pass

    async def idle_mouse_drift(self, page: Any, duration_s: float) -> None:
        """During reading pauses, drift the cursor slightly.
        A frozen cursor for 30+ seconds is a bot tell."""
        if self.rng.random() > self.idle_drift_rate:
            await asyncio.sleep(duration_s)
            return
        try:
            start = asyncio.get_event_loop().time()
            vp = page.viewport_size or {"width": 1280, "height": 720}
            x = self.rng.uniform(100, vp["width"] - 100)
            y = self.rng.uniform(100, vp["height"] - 100)
            while asyncio.get_event_loop().time() - start < duration_s:
                dx = self.rng.gauss(0, 3)
                dy = self.rng.gauss(0, 3)
                x = max(50, min(vp["width"] - 50, x + dx))
                y = max(50, min(vp["height"] - 50, y + dy))
                try:
                    await page.mouse.move(x, y, steps=2)
                except Exception:
                    pass
                await asyncio.sleep(self.rng.uniform(1.2, 3.5))
        except Exception:
            await asyncio.sleep(duration_s)

    def describe(self) -> dict:
        """For debug: what this session's behavior fingerprint looks like."""
        return {
            "scroll_style": self.scroll_style,
            "zoom_level": self.zoom_level,
            "misclick_rate": round(self.misclick_rate, 3),
            "scrollback_rate": round(self.scrollback_rate, 3),
            "idle_drift_rate": round(self.idle_drift_rate, 3),
        }
