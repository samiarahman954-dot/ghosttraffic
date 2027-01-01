from __future__ import annotations

from pydantic import BaseModel, Field, field_validator


class Campaign(BaseModel):
    id: str
    name: str
    target_url: str
    target_hostname: str
    # 0.3.0: multi-URL rotation — target_url is kept as the primary, these
    # are added to the rotation pool when non-empty.
    target_urls_extra: list[str] = Field(default_factory=list)

    smartlink_selector: str | None = None
    smartlink_url: str | None = None
    target_keywords: list[str] = Field(default_factory=list)
    serp_find_by_hostname: bool = True
    # entry_weights accepts any v0.5.0 registry id (google, bing, yandex,
    # baidu, naver, duckduckgo, yahoo, google_news, google_discover,
    # facebook, instagram, tiktok, twitter, reddit, pinterest, quora,
    # medium, whatsapp, telegram, discord, short_url, push, bookmark,
    # news_aggregator, direct). Unknown ids are ignored. Weights are
    # relative; no normalization required.
    entry_weights: dict[str, float] = Field(default_factory=dict)
    # If a social entry fires on a mobile profile, swap the UA to the
    # app's in-app browser flavor with this probability.
    in_app_ua_probability: float = 0.60
    warmup_enabled: bool = True
    warmup_sites_min: int = 1
    warmup_sites_max: int = 1
    target_dwell_seconds_min: int = 90
    target_dwell_seconds_max: int = 300
    # v0.12.161 — 0.95 default. Smartlink clicks are NOT in CTR so no
    # fraud risk. Chef can lower per campaign if needed.
    smartlink_click_probability: float = 0.95
    max_sessions_per_day: int = 1000
    geo_allowlist: list[str] = Field(
        # v0.12.131 — expanded to cover all 9 countries chef uses, matching
        # YAML geo_distribution. Chef's CSV showed ALL traffic coming from
        # US because campaign.geo_allowlist defaulted to 5 countries and
        # chef hadn't explicitly added CH/FI/BG/DJ.
        default_factory=lambda: ["US", "GB", "CA", "AU", "DE",
                                   "CH", "FI", "BG", "DJ"]
    )
    device_allowlist: list[str] = Field(
        default_factory=lambda: ["mobile", "desktop"]
    )
    active_hours_utc: list[int] = Field(
        default_factory=lambda: list(range(6, 24))
    )
    adsterra_placement_ids: list[str] = Field(default_factory=list)

    # 0.3.0: budget caps
    daily_session_cap: int | None = None       # hard daily stop
    daily_revenue_cap: float | None = None     # pause when est. revenue reached
    daily_impression_cap: int | None = None

    # 0.3.0: failure cooldown
    cooldown_fail_threshold: int = 10          # consecutive worker failures
    cooldown_minutes: int = 30

    # 0.3.0: funnel + behaviour mode
    funnel_steps: list[dict] = Field(default_factory=list)
    view_only_mode: bool = False               # no CTAs, no hovers over links
    tab_switch_probability: float = 0.15       # mid-session tab-switch sim
    revisit_schedule_days: list[int] = Field(default_factory=list)  # e.g. [3,7]

    # 0.3.0: referrer chain depth (0..3 extra hops before entering target)
    # v0.12.123 — default 3 (chef wants mostly 3 hops, weighted random
    # per session: 3→50%, 2→30%, 1→15%, 0→5%). This field acts as the
    # MAX cap; 0 disables entirely, 3 enables full weighted distribution.
    referrer_chain_depth: int = 3

    enabled: bool = True

    @field_validator("geo_allowlist", mode="before")
    @classmethod
    def _uppercase_geo(cls, v):
        """v0.12.131 — normalize country codes to uppercase so planner
        jobs match profile.geo_country (always uppercase).
        """
        if isinstance(v, list):
            return [str(x).strip().upper() for x in v if str(x).strip()]
        return v
