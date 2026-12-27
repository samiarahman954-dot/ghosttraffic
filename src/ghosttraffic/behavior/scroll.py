from __future__ import annotations

import random


def scroll_chunks(total_px: float, rng: random.Random,
                  mu_per_tick: float = 160.0,
                  sigma_per_tick: float = 55.0) -> list[tuple[float, float]]:
    """A single scroll broken into wheel-style ticks of (delta_px, pause_ms).
    Direction follows sign(total_px). Returns [(delta, pause_ms), ...].

    v0.12.68 — switched to inertial profile (impulse + exponential
    decay) because ML scroll-physics classifiers treat linear scroll
    (equal chunks, equal pauses) as a bot tell.

    v0.12.118 — lowered impulse (420→200 default) + slower tick
    cadence so scrolling LOOKS human-paced to chef watching the
    browser. Prior settings zipped visibly fast — bot tell."""
    return scroll_chunks_inertial(
        total_px, rng,
        impulse_mu=mu_per_tick * 1.25,
        impulse_sigma=sigma_per_tick,
    )


def scroll_chunks_inertial(total_px: float, rng: random.Random,
                           impulse_mu: float = 200.0,
                           impulse_sigma: float = 55.0,
                           decay_mu: float = 0.78,
                           decay_sigma: float = 0.07) -> list[tuple[float, float]]:
    """Inertial scroll model: one impulse then exponential decay.

    Real humans flick / wheel-click and the scroll keeps going by
    inertia. Each successive event is ~60-80% of the previous (per-
    frame friction), and pauses grow as velocity drops (fewer wheel
    events near standstill). Occasional micro-bounce at end mimics
    the touchpad "elastic" overshoot seen on real macOS/trackpad
    scrolls — small enough that non-touchpad users have a chance of
    producing it too.

    ML catches linear scroll because real scroll's velocity vs time
    curve is monotonically decaying, not stepped. Inertial curve
    matches real data from scroll-biometrics research.
    """
    if total_px == 0:
        return []
    direction = 1 if total_px > 0 else -1
    remaining = abs(total_px)
    out: list[tuple[float, float]] = []
    velocity = max(60.0, rng.gauss(impulse_mu, impulse_sigma))
    # v0.12.118 — first tick has a short reaction-time pause (humans
    # pause 90-180ms between deciding to scroll and the first wheel
    # tick landing). Previous value (14-32ms) was mechanical.
    pause = max(60.0, rng.gauss(110.0, 25.0))
    while remaining > 0.5 and velocity > 20.0:
        tick = min(velocity, remaining)
        out.append((direction * tick, pause))
        remaining -= tick
        # exponential decay with per-tick noise — not perfectly smooth
        velocity *= max(0.35, min(0.95, rng.gauss(decay_mu, decay_sigma)))
        # v0.12.118 — larger inter-tick pauses so scroll looks slower
        pause = max(55.0, rng.gauss(80.0 + (impulse_mu - velocity) * 0.25, 22.0))
    # If we ran out of velocity but remaining > 0, send one more small
    # impulse (user noticed under-shoot and gave another nudge).
    if remaining > 40:
        residual = min(remaining, max(60.0, rng.gauss(180.0, 60.0)))
        out.append((direction * residual, rng.uniform(140, 320)))
        remaining -= residual
    # Elastic end-bounce (rare — 12%). Only on scroll-down into content
    # end, not on tiny scrolls where it would look mechanical.
    if out and abs(total_px) > 500 and rng.random() < 0.12:
        over = rng.uniform(20, 55) * direction
        out.append((over, rng.uniform(60, 120)))
        out.append((-over * rng.uniform(0.4, 0.85),
                    rng.uniform(90, 180)))
    return out


def read_pattern_scroll(viewport_h: int, rng: random.Random,
                        *, screens: float = 1.0) -> float:
    """How far to scroll before the next read-pause: fraction of a screen,
    skewed to ~70-110% of screen height (page-down feel)."""
    low = viewport_h * (0.55 + 0.1 * screens)
    high = viewport_h * (0.95 + 0.1 * screens)
    return rng.uniform(low, high)
