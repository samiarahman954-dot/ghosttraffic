"""v0.12.131 — campaign geo_allowlist expansion.

Chef's CSV showed 100% US traffic even after adding countries to
YAML geo_distribution. Root cause: campaign.geo_allowlist defaulted
to 5 countries and the UI had NO editor for geo_allowlist, so chef
couldn't add the 4 extra countries he wanted.

Fix:
- Default geo_allowlist on CampaignIn route schema: 9 countries
- Default geo_allowlist on CampaignBase pydantic: 9 countries
- Added TIP + Field in Campaigns.tsx for 'Countries (comma-sep ISO-2)'
- GEO_TZ dict expanded with 18 countries (was 5)
"""
import sys
sys.path.insert(0, "src")


def test_campaign_default_geo_allowlist_9_countries():
    from ghosttraffic.api.routes import CampaignIn
    c = CampaignIn(id="t", name="t", target_url="https://example.com")
    assert len(c.geo_allowlist) == 9
    required = {"US", "GB", "CA", "AU", "DE", "CH", "FI", "BG", "DJ"}
    assert set(c.geo_allowlist) == required


def test_campaign_schema_default_geo_allowlist():
    """The pydantic schema (used by storage) also defaults to 9."""
    from ghosttraffic.campaigns.schema import Campaign
    c = Campaign(id="t", name="t", target_url="https://example.com",
                 target_hostname="example.com")
    required = {"US", "GB", "CA", "AU", "DE", "CH", "FI", "BG", "DJ"}
    assert set(c.geo_allowlist) == required


def test_geo_tz_covers_all_default_countries():
    """Planner's GEO_TZ dict must cover every country in the default
    geo_allowlist — else timezone resolution falls back to UTC which
    produces unnatural session timing."""
    from ghosttraffic.scheduler.planner import GEO_TZ
    for cc in ["US", "GB", "CA", "AU", "DE", "CH", "FI", "BG", "DJ"]:
        assert cc in GEO_TZ, f"GEO_TZ missing {cc} — jobs would UTC-default"


def test_planner_distributes_across_countries():
    """Planner must emit jobs for each country in geo_allowlist."""
    from ghosttraffic.scheduler.planner import plan_day
    from ghosttraffic.campaigns.schema import Campaign
    import datetime as dt
    camp = Campaign(
        id="t", name="t", target_url="https://example.com",
        target_hostname="example.com",
        geo_allowlist=["US", "DE", "CH"],
    )
    jobs = plan_day(camp, target_sessions=90, date=dt.date(2026, 12, 28))
    countries = {j["country"] for j in jobs}
    assert countries == {"US", "DE", "CH"}, (
        f"planner dropped countries, got {countries}"
    )


def test_ui_campaign_has_geo_field():
    """Campaigns.tsx must now expose a geo_allowlist editor."""
    body = open("ui/renderer/components/Campaigns.tsx",
                 encoding="utf-8").read()
    assert "geo_allowlist" in body
    assert "Countries (comma-sep ISO-2)" in body
    assert "TIP.geo_allowlist" in body


def test_campaign_normalizes_lowercase_country():
    """Chef typing 'us, gb' in UI must be uppercased before storage —
    else planner emits 'us' jobs that NEVER match profiles.geo_country
    (always uppercase).
    """
    from ghosttraffic.api.routes import CampaignIn
    c = CampaignIn(id="t", name="t", target_url="https://e.com",
                     geo_allowlist=["us", "gb", "de"])
    assert c.geo_allowlist == ["US", "GB", "DE"]


def test_campaign_normalizes_whitespace_country():
    """Comma-separated ' US , GB ,, DE' from UI → uppercase + stripped."""
    from ghosttraffic.api.routes import CampaignIn
    c = CampaignIn(id="t", name="t", target_url="https://e.com",
                     geo_allowlist=[" us ", "", " gb ", "DE"])
    assert c.geo_allowlist == ["US", "GB", "DE"]


def test_campaign_schema_also_uppercases():
    """The internal Campaign model also normalizes (for direct YAML/DB
    paths that bypass the API layer).
    """
    from ghosttraffic.campaigns.schema import Campaign
    c = Campaign(id="t", name="t", target_url="https://e.com",
                   target_hostname="e.com",
                   geo_allowlist=["us", "ch"])
    assert c.geo_allowlist == ["US", "CH"]
