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
    # v0.12.148 — Adsterra TOP MAINSTREAM GEOs week of Dec 28-Jan 3
    # (Source: https://t.me/adsterratopgeos). Weights tuned to match
    # paying-advertiser demand on Adsterra's current rotation.
    "US": 0.28,  # top: android/ios/mac (NOT windows)
    "GB": 0.08,  # kept — chef's UK audience already proven (BT, Vodafone)
    "CA": 0.09,  # mac primary
    "AU": 0.07,  # mac primary
    "DE": 0.05,  # kept for chef's existing audience (small weight)
    "BG": 0.08,  # android
    "DJ": 0.07,  # android — scarce geo, premium bid
    "CH": 0.06,  # android
    "FI": 0.05,  # android
    "NO": 0.05,  # android (new — Adsterra top this week)
    "SE": 0.05,  # mac (new — Adsterra top this week)
    "JP": 0.04,  # windows (new — Adsterra top this week)
    "PK": 0.01,  # ios (new — Adsterra top this week)
    "PH": 0.01,  # android/ios (new)
    "SA": 0.01,  # ios (new)
}
DEFAULT_MOBILE_BROWSERS: dict[str, float] = {
    # v0.12.121 — chef target (of 100 total profiles):
    #   80 iOS Safari, 10 Android Chrome, 5 Samsung/other, 5 Desktop
    # Within the 95% mobile share, that means:
    #   iOS 80/95 = 0.842, Android 10/95 = 0.105, Other 5/95 = 0.053
    "safari_ios": 0.842, "chrome_android": 0.105, "samsung_internet": 0.053,
}
DEFAULT_DESKTOP_BROWSERS: dict[str, float] = {
    "chrome": 0.70, "safari": 0.15, "edge": 0.10, "firefox": 0.05,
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
