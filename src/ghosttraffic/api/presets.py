"""One-click preset applier. The UI's "Apply Preset" button hits
`/presets/apply` and this module sets every recommended default:

  * Quality env flags (multi-page, intent sim, popunder trigger, etc.)
  * Dwell + click probability defaults
  * Profile pool generated to the recommended size
  * A starter campaign so chef can hit Start immediately

Chef still fills in SmartProxy creds, Adsterra API key, and edits the
starter campaign's target URL + keywords + selector before Start.
"""
from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from ghosttraffic.security.auth import require_token

log = logging.getLogger(__name__)
presets_router = APIRouter(prefix="/presets", tags=["presets"],
                            dependencies=[Depends(require_token)])


# The settings keys + values the preset writes. Everything here is a
# publicly documented defaults — nothing secret, so safe to log.
PRESET_SETTINGS: dict[str, str] = {
    "GT_CRON_ENABLED": "1",
    "GT_MULTI_PAGE": "1",
    "GT_INTENT_SIM": "1",
    "GT_POPUNDER_CLICK_PROB": "0.75",   # 75% session popad trigger
    "GT_POST_CLICK_SIM": "1",
    "GT_RETURN_TO_ORIGIN_PROB": "0.30",
    "GT_PROFILE_AUTO_RESTOCK": "1",
    "GT_PROFILE_POOL_TARGET": "1000",
    "GT_BACKUP_RETENTION": "7",
    "GT_COOKIE_WARMUP": "1",
    "GT_DEFAULT_DOMAIN_RPM": "60",
    "GT_CTA_CLICK_PROB": "0.10",
    "GT_TARGET_DWELL_MIN": "90",
    "GT_TARGET_DWELL_MAX": "300",
}

PROFILE_COUNT = 500
STARTER_CAMPAIGN_ID = "starter"


class PresetReport(BaseModel):
    ok: bool
    settings_written: int
    profiles_generated: int
    campaign_created: bool
    missing_creds: list[str]


def _missing_creds() -> list[str]:
    """Settings keys chef still has to fill in: no SmartProxy and no
    Adsterra means Start won't actually run anything."""
    import os
    missing = []
    if not (os.environ.get("SMARTPROXY_USERNAME")
            and os.environ.get("SMARTPROXY_PASSWORD")):
        if os.environ.get("GT_DIRECT_MODE", "") not in {"1", "true", "yes"}:
            missing.append("SMARTPROXY_USERNAME / SMARTPROXY_PASSWORD "
                            "(or GT_DIRECT_MODE=1 for testing)")
    if not os.environ.get("ADSTERRA_API_KEY"):
        missing.append("ADSTERRA_API_KEY (optional, only for live revenue sync)")
    return missing


@presets_router.post("/apply", response_model=PresetReport)
def apply_preset() -> PresetReport:
    """Apply the recommended configuration — settings, profile pool,
    starter campaign. Idempotent: calling again writes the same values."""
    report: dict[str, Any] = {
        "ok": True, "settings_written": 0,
        "profiles_generated": 0, "campaign_created": False,
        "missing_creds": [],
    }

    # 1. Settings
    try:
        from ghosttraffic.api.settings_routes import post_settings, SettingsUpdate
        post_settings(SettingsUpdate(values=PRESET_SETTINGS))
        report["settings_written"] = len(PRESET_SETTINGS)
    except Exception as e:
        log.warning("preset: settings write failed: %r", e)
        report["ok"] = False

    # 2. Profiles — only generate missing ones; don't blow past target.
    try:
        from ghosttraffic.db.session import db_session
        from ghosttraffic.db.models import Profile, ProfileState
        from ghosttraffic.profiles.generator import ProfileGenerator
        from ghosttraffic.profiles.vault import ProfileVault
        with db_session() as s:
            live = s.query(Profile).filter(Profile.state.in_(
                [ProfileState.active, ProfileState.nursery])).count()
            deficit = max(0, PROFILE_COUNT - live)
            if deficit:
                gen = ProfileGenerator()
                ProfileVault(s).bulk_create(gen.generate_many(deficit))
                s.commit()
            report["profiles_generated"] = deficit
    except Exception as e:
        log.warning("preset: profile generation failed: %r", e)

    # 3. Starter campaign — chef edits target + keywords + selector.
    try:
        from ghosttraffic.campaigns.store import CampaignStore
        from ghosttraffic.campaigns.schema import Campaign
        store = CampaignStore()
        existing = {c.id for c in store.list()}
        if STARTER_CAMPAIGN_ID not in existing:
            from urllib.parse import urlparse
            target_url = "https://example.com/"
            starter = Campaign(
                id=STARTER_CAMPAIGN_ID,
                name="Starter campaign — edit me",
                target_url=target_url,
                target_hostname=urlparse(target_url).hostname or "example.com",
                keywords=["your keyword 1", "your keyword 2"],
                smartlink_url=None,
                smartlink_selector=None,
                adsterra_placement_ids=[],
                smartlink_click_probability=0.08,
                dwell_seconds_min=90.0,
                dwell_seconds_max=300.0,
            )
            store.save(starter)
            report["campaign_created"] = True
    except Exception as e:
        log.warning("preset: starter campaign failed: %r", e)

    # 4. Tell chef what's still blocking an actual Start.
    report["missing_creds"] = _missing_creds()

    return PresetReport(**report)


@presets_router.get("/status")
def preset_status() -> dict:
    """What the preset would do right now: live counts + what chef
    already has set vs what the preset would write."""
    import os
    try:
        from ghosttraffic.db.session import db_session
        from ghosttraffic.db.models import Profile, ProfileState
        with db_session() as s:
            live = s.query(Profile).filter(Profile.state.in_(
                [ProfileState.active, ProfileState.nursery])).count()
    except Exception:
        live = 0
    try:
        from ghosttraffic.campaigns.store import CampaignStore
        existing = [c.id for c in CampaignStore().list()]
    except Exception:
        existing = []
    settings_set = sum(1 for k, v in PRESET_SETTINGS.items()
                        if os.environ.get(k) == v)
    return {
        "profiles_live": live,
        "profiles_target": PROFILE_COUNT,
        "campaigns": existing,
        "preset_settings_matching": settings_set,
        "preset_settings_total": len(PRESET_SETTINGS),
        "missing_creds": _missing_creds(),
    }
