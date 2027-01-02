"""Mode-aware behavioural defaults.

Direct/WiFi test mode and production (proxy) mode have different goals.
Test mode optimises for chef seeing the full pipeline run quickly (fast
decoys, short dwell, so a 5-session batch finishes in a few minutes).
Production mode optimises for Adsterra IVT < 8% (long human dwell, deep
scroll, natural idle pauses, high quality signals).

Every behavioural module reads from here instead of hard-coding numbers,
so one place governs the whole pipeline's quality/speed trade-off."""
from __future__ import annotations

import os
from dataclasses import dataclass


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, str(default)))
    except (ValueError, TypeError):
        return default


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, str(default)))
    except (ValueError, TypeError):
        return default


def is_test_mode() -> bool:
    """True when running without a proxy (direct WiFi)."""
    return os.environ.get("GT_DIRECT_MODE", "").strip() in {
        "1", "true", "yes"}


@dataclass(frozen=True)
class QualityProfile:
    warmup_decoy_min: int
    warmup_decoy_max: int
    warmup_dwell_min: int
    warmup_dwell_max: int
    # v0.12.183 — separate dwell for REFERRER-CHAIN HOPS. Chef's audit
    # (Jan 2): ref_hop_0/1/2 + warmup all used the same 45-120s dwell,
    # so every session burned 4-8 MINUTES on decoys before even reaching
    # the target. Real users on an intermediate referrer site (Pinterest
    # pin, Reddit thread, news article with a link) spend 5-20s before
    # clicking through, NOT two minutes scrolling. Hops now use this
    # shorter range; warmup keeps the longer cookie-bank dwell.
    hop_dwell_min: int
    hop_dwell_max: int
    target_dwell_min: int
    target_dwell_max: int
    popunder_click_prob: float
    form_fill_prob: float
    multi_tab_enabled: bool
    cookie_warmup_enabled: bool
    scroll_depth_bias: float  # 0..1; higher = scroll deeper
    idle_pause_prob: float    # chance of 15-45s "thinking" pause


# Chef's call (v0.11.8): production and test use the SAME max-realism
# defaults. Quality > demo speed. Earning depends on keeping IVT < 8%.
# A test-mode shortcut would train chef into muscle memory that doesn't
# match production, and would push bad patterns into live traffic.
#
# v0.12.183 — warmup dwell reduced 45-120 → 30-60 (real decoy dwell
# averages 30-45s, not 80s); hop dwell separated at 5-20s.
_PROD_DEFAULTS = QualityProfile(
    warmup_decoy_min=1,
    warmup_decoy_max=2,
    warmup_dwell_min=30,
    warmup_dwell_max=60,
    hop_dwell_min=5,
    hop_dwell_max=20,
    target_dwell_min=90,
    target_dwell_max=300,
    popunder_click_prob=0.80,
    form_fill_prob=0.08,
    multi_tab_enabled=True,
    cookie_warmup_enabled=True,
    scroll_depth_bias=0.85,
    idle_pause_prob=0.30,
)
_TEST_DEFAULTS = _PROD_DEFAULTS


def quality() -> QualityProfile:
    """Compute the active profile. Env overrides win over the mode
    default — so a chef can tune per-field without changing modes."""
    base = _TEST_DEFAULTS if is_test_mode() else _PROD_DEFAULTS
    return QualityProfile(
        warmup_decoy_min=_env_int("GT_WARMUP_SITES_MIN",
                                   base.warmup_decoy_min),
        warmup_decoy_max=_env_int("GT_WARMUP_SITES_MAX",
                                   base.warmup_decoy_max),
        warmup_dwell_min=_env_int("GT_WARMUP_DWELL_MIN",
                                   base.warmup_dwell_min),
        warmup_dwell_max=_env_int("GT_WARMUP_DWELL_MAX",
                                   base.warmup_dwell_max),
        hop_dwell_min=_env_int("GT_HOP_DWELL_MIN",
                                base.hop_dwell_min),
        hop_dwell_max=_env_int("GT_HOP_DWELL_MAX",
                                base.hop_dwell_max),
        target_dwell_min=_env_int("GT_TARGET_DWELL_MIN",
                                   base.target_dwell_min),
        target_dwell_max=_env_int("GT_TARGET_DWELL_MAX",
                                   base.target_dwell_max),
        popunder_click_prob=_env_float("GT_POPUNDER_CLICK_PROB",
                                        base.popunder_click_prob),
        form_fill_prob=_env_float("GT_FORM_FILL_PROB",
                                   base.form_fill_prob),
        multi_tab_enabled=(
            os.environ.get("GT_MULTI_TAB",
                           "1" if base.multi_tab_enabled else "0")
            in {"1", "true", "yes"}),
        cookie_warmup_enabled=(
            os.environ.get("GT_COOKIE_WARMUP",
                           "1" if base.cookie_warmup_enabled else "0")
            in {"1", "true", "yes"}),
        scroll_depth_bias=_env_float("GT_SCROLL_DEPTH_BIAS",
                                      base.scroll_depth_bias),
        idle_pause_prob=_env_float("GT_IDLE_PAUSE_PROB",
                                    base.idle_pause_prob),
    )


def describe_mode() -> dict:
    """UI-friendly summary for the Debug tab."""
    q = quality()
    mode = "test (direct WiFi)" if is_test_mode() else "production (proxy)"
    return {
        "mode": mode,
        "warmup_sites_per_session": [q.warmup_decoy_min, q.warmup_decoy_max],
        "warmup_dwell_s": [q.warmup_dwell_min, q.warmup_dwell_max],
        "hop_dwell_s": [q.hop_dwell_min, q.hop_dwell_max],
        "target_dwell_s": [q.target_dwell_min, q.target_dwell_max],
        "popunder_click_prob": q.popunder_click_prob,
        "form_fill_prob": q.form_fill_prob,
        "multi_tab_enabled": q.multi_tab_enabled,
        "cookie_warmup_enabled": q.cookie_warmup_enabled,
        "scroll_depth_bias": q.scroll_depth_bias,
        "idle_pause_prob": q.idle_pause_prob,
    }
