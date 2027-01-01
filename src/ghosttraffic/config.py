from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, Field


# Sensible out-of-the-box weights — so the generator works without a
# config/default.yaml. Override by shipping one next to the package or at
# the path named by $GT_CONFIG_PATH.
DEFAULT_GEO_WEIGHTS: dict[str, float] = {
    # v0.12.155 — Adsterra support (Jamie) confirmed Tier-1 list for
    # ORGANIC traffic (highest CPM): Norway, New Zealand, Australia,
    # Sweden, USA, Canada, Switzerland, Germany, UK. Only these 9
    # countries. Dropped non-Tier-1 (BG, DJ, FI, JP, PK, PH, SA) to
    # 0 since their sub-$0.50 CPM dilutes chef's RPM. Chef can still
    # manually add them in Settings → geo_distribution if needed.
    #
    # Weight rationale — heavier on highest-CPM markets:
    #   NO, CH = $4-7 CPM → 10% each
    #   AU, NZ, SE, DE, GB = $2.50-5 CPM → 7-10% each
    #   US, CA = $1.50-4 CPM but highest volume → 25%, 10%
    "US": 0.25,  # top: android/ios/mac (highest volume Tier-1)
    "GB": 0.10,  # Tier-1 ios — BT, Sky, Virgin Media
    "CA": 0.10,  # Tier-1 mac — Rogers, Bell, Telus
    "AU": 0.10,  # Tier-1 mac — Telstra, Optus, TPG
    "CH": 0.10,  # Tier-1 ios/android — Swisscom, Sunrise, Salt
    "NO": 0.10,  # Tier-1 android — Telenor, Telia, Get
    "SE": 0.08,  # Tier-1 mac — Telia, Com Hem, Telenor
    "DE": 0.08,  # Tier-1 mix — Deutsche Telekom, Vodafone, 1&1
    "NZ": 0.07,  # Tier-1 NEW — Spark NZ, Vodafone NZ, 2degrees
    "DJ": 0.02,  # kept small — rare geo, premium bid
    # Dropped: BG, FI, JP, PK, PH, SA (not Adsterra Tier-1)
    # Total: 1.00
}
DEFAULT_MOBILE_BROWSERS: dict[str, float] = {
    # v0.12.171 — Safari iOS REMOVED. Sentinel 2027-01-01 report
    # showed every Safari profile as Bot 100 ("Browser engine does
    # not match the claimed browser or version +50"). We serve
    # Chromium, but Safari has a WebKit engine with different CSS
    # prefixes, JS features (window.safari, ApplePay APIs), and
    # navigator properties that Chromium cannot credibly fake.
    # Chromium-only mobile profiles (Chrome Android + Samsung
    # Internet, both Chromium-based) pass Sentinel's engine check.
    "chrome_android": 0.85, "samsung_internet": 0.15,
}
DEFAULT_DESKTOP_BROWSERS: dict[str, float] = {
    # v0.12.171 — Safari macOS also removed for the same reason.
    # Firefox removed too (Gecko engine vs Chromium — same issue).
    # Edge (Chromium-based) kept. All three remaining are Chromium
    # engines, which is what we actually serve.
    "chrome": 0.85, "edge": 0.15,
}

# v0.12.112 — Chef requested mostly mobile (iOS/Android), few desktop.
# Env vars override config values so chef can adjust in Settings UI.
def _env_mobile_share() -> float:
    try:
        # v0.12.120 — default bumped to 0.95 (chef: "desktop onek kom")
        v = float(os.environ.get("GT_MOBILE_SHARE", "0.95"))
        return max(0.0, min(1.0, v))
    except Exception:
        return 0.95


class GeneratorCfg(BaseModel):
    total_profiles: int = 100
    # v0.12.120 — mobile 95%, desktop 5%. Within mobile: iPhone Safari
    # majority, Android Chrome minority, per chef's request.
    # Mobile is already 60%+ of real web traffic. Override via
    # GT_MOBILE_SHARE env var (0.0-1.0) in Settings.
    mobile_share: float = Field(default_factory=_env_mobile_share)
    desktop_share: float = 0.05
    tablet_share: float = 0.00
    geo_distribution: dict[str, float] = Field(
        default_factory=lambda: dict(DEFAULT_GEO_WEIGHTS)
    )
    mobile_browsers: dict[str, float] = Field(
        default_factory=lambda: dict(DEFAULT_MOBILE_BROWSERS)
    )
    desktop_browsers: dict[str, float] = Field(
        default_factory=lambda: dict(DEFAULT_DESKTOP_BROWSERS)
    )
    nursery_days: int = 7
    max_sessions_per_day: int = 2
    rest_hours_between_sessions: int = 8
    retire_after_sessions: int = 90


class VaultCfg(BaseModel):
    lock_ttl_seconds: int = 900


class BehaviorCfg(BaseModel):
    reading_wpm_range: tuple[int, int] = (180, 320)
    mouse_speed_px_sec_range: tuple[int, int] = (600, 1400)
    click_precision_sigma_range: tuple[float, float] = (1.5, 6.0)
    typing_wpm_range: tuple[int, int] = (28, 65)


def _default_database_url() -> str:
    """Pick a writable sqlite path. The frozen build's CWD is Program Files
    (read-only), so a relative sqlite:///./ghosttraffic.db fails with
    'unable to open database file'. Prefer GT_HOME → user home."""
    for candidate in (os.environ.get("GT_HOME"),
                      os.environ.get("GT_DATA_HOME"),
                      str(Path.home() / ".ghosttraffic")):
        if candidate:
            root = Path(candidate)
            try:
                root.mkdir(parents=True, exist_ok=True)
                return f"sqlite:///{(root / 'ghosttraffic.db').as_posix()}"
            except Exception:
                continue
    return "sqlite:///./ghosttraffic.db"


class Settings(BaseModel):
    database_url: str = Field(default_factory=_default_database_url)
    redis_url: str = "redis://localhost:6379/0"
    env: str = "prod"
    log_level: str = "INFO"
    generator: GeneratorCfg = Field(default_factory=GeneratorCfg)
    vault: VaultCfg = Field(default_factory=VaultCfg)
    behavior: BehaviorCfg = Field(default_factory=BehaviorCfg)


def _load_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def _default_config_path() -> Path:
    env_path = os.environ.get("GT_CONFIG_PATH")
    if env_path:
        return Path(env_path)
    here = Path(__file__).resolve()
    for parent in [here.parent, *here.parents]:
        candidate = parent / "config" / "default.yaml"
        if candidate.exists():
            return candidate
    return Path("config/default.yaml")


def _merge_weights(default: dict[str, float],
                   override: dict[str, float] | None) -> dict[str, float]:
    """A yaml override with any keys replaces the defaults entirely — otherwise
    the defaults stand. Prevents the 'empty dict wipes the pool' bug."""
    if not override:
        return dict(default)
    return dict(override)


def load_settings() -> Settings:
    load_dotenv()
    raw = _load_yaml(_default_config_path())
    gen_raw = raw.get("generator") or {}
    gen_cfg = GeneratorCfg(**gen_raw)

    gen_cfg.geo_distribution = _merge_weights(
        DEFAULT_GEO_WEIGHTS, gen_raw.get("geo_distribution")
    )
    gen_cfg.mobile_browsers = _merge_weights(
        DEFAULT_MOBILE_BROWSERS, gen_raw.get("mobile_browsers")
    )
    gen_cfg.desktop_browsers = _merge_weights(
        DEFAULT_DESKTOP_BROWSERS, gen_raw.get("desktop_browsers")
    )

    return Settings(
        database_url=os.environ.get("DATABASE_URL",
                                    _default_database_url()),
        redis_url=os.environ.get("REDIS_URL",
                                 "redis://localhost:6379/0"),
        env=os.environ.get("GT_ENV", "prod"),
        log_level=os.environ.get("GT_LOG_LEVEL", "INFO"),
        generator=gen_cfg,
        vault=VaultCfg(**(raw.get("vault") or {})),
        behavior=BehaviorCfg(**(raw.get("behavior") or {})),
    )


settings = load_settings()
