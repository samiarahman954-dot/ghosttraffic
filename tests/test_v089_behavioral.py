"""v0.12.89 — behavioral authenticity: CTR governor, country weights."""
import os
import pathlib


def _reset_governor():
    # Clear singleton so each test gets fresh state
    import ghosttraffic.behavior.ctr_governor as g
    g._governor = None


def test_governor_module_exists():
    from ghosttraffic.behavior.ctr_governor import governor, CTRGovernor
    assert callable(governor)
    assert governor() is governor()  # singleton


def test_governor_starts_unsuppressed():
    _reset_governor()
    from ghosttraffic.behavior.ctr_governor import governor
    assert not governor().should_suppress_click()
    assert governor().current_ctr() == 0.0


def test_governor_suppresses_above_cap():
    _reset_governor()
    os.environ["GT_CTR_MAX"] = "0.35"
    os.environ["GT_CTR_TARGET"] = "0.20"
    _reset_governor()  # re-read env
    from ghosttraffic.behavior.ctr_governor import governor
    g = governor()
    # Feed 100% CTR — exceeds 35% cap immediately after window fills
    for _ in range(50):
        g.record(True)
    assert g.should_suppress_click(), \
        f"Governor should suppress at CTR={g.current_ctr()}"


def test_governor_recovers_below_target():
    _reset_governor()
    os.environ["GT_CTR_MAX"] = "0.35"
    os.environ["GT_CTR_TARGET"] = "0.20"
    _reset_governor()
    from ghosttraffic.behavior.ctr_governor import governor
    g = governor()
    # First climb above cap
    for _ in range(50):
        g.record(True)
    assert g.should_suppress_click()
    # Then feed zeros until CTR drops below target
    for _ in range(100):
        g.record(False)
    assert not g.should_suppress_click()


def test_governor_stats_format():
    _reset_governor()
    from ghosttraffic.behavior.ctr_governor import governor
    g = governor()
    g.record(True)
    s = g.stats()
    assert "window_size" in s
    assert "ctr_observed" in s
    assert "ctr_target" in s
    assert "ctr_max" in s
    assert "suppressing" in s
    assert s["window_size"] == 1


def test_planner_skips_governor_for_smartlinks_v161():
    """v0.12.161: governor no longer gates smartlink clicks in planner
    (smartlinks are SEPARATE from CTR in Adsterra; governor still runs
    on display-ad clicks elsewhere). Chef order after confirming
    Adsterra CTR excludes smartlink/popunder clicks."""
    body = pathlib.Path("src/ghosttraffic/journeys/planner.py").read_text(encoding="utf-8")
    # Comment explaining the bypass must be present
    assert "v0.12.161" in body
    assert "separate" in body.lower() or "SEPARATE" in body
    # Old governor-suppression block removed from planner
    assert "should_suppress_click()" not in body


def test_worker_records_outcome():
    body = pathlib.Path("src/ghosttraffic/scheduler/worker.py").read_text(encoding="utf-8")
    assert "from ghosttraffic.behavior.ctr_governor import governor" in body
    assert "governor().record(bool(result.smartlink_clicks))" in body


def _make_campaign(geos):
    import uuid
    from ghosttraffic.campaigns.schema import Campaign
    return Campaign(
        id=str(uuid.uuid4()),
        name="t", target_url="https://x.com",
        target_hostname="x.com",
        geo_allowlist=geos,
        device_allowlist=["mobile"],
    )


def test_country_weights_env_parses():
    os.environ["GT_COUNTRY_WEIGHTS"] = "US:70,GB:15,CA:10,AU:5"
    try:
        from ghosttraffic.scheduler.planner import plan_day
        import random
        c = _make_campaign(["US", "GB", "CA", "AU"])
        jobs = plan_day(c, target_sessions=100, rng=random.Random(42))
        by_geo = {}
        for j in jobs:
            by_geo[j["country"]] = by_geo.get(j["country"], 0) + 1
        # US should be ~70%, strongly dominant
        assert by_geo.get("US", 0) >= 60, \
            f"US expected >60%, got {by_geo}"
        assert by_geo.get("GB", 0) < by_geo.get("US", 0)
        assert by_geo.get("AU", 0) < by_geo.get("GB", 0)
    finally:
        os.environ.pop("GT_COUNTRY_WEIGHTS", None)


def test_country_weights_default_tier1_distribution():
    """v0.12.137 — when env is unset, planner now uses _TIER1_DEFAULTS
    table so Tier-1 countries get appropriate share and minor countries
    still fire (previously flat split gave Djibouti equal weight to US,
    canary failed, fallback → only Tier-1 showed). US:25, GB:12 in
    defaults → US gets ~67% share, GB ~32% share of 100 sessions."""
    os.environ.pop("GT_COUNTRY_WEIGHTS", None)
    from ghosttraffic.scheduler.planner import plan_day
    import random
    c = _make_campaign(["US", "GB"])
    jobs = plan_day(c, target_sessions=100, rng=random.Random(42))
    by_geo = {}
    for j in jobs:
        by_geo[j["country"]] = by_geo.get(j["country"], 0) + 1
    # US weight 25, GB weight 12 → US:67%, GB:32% roughly
    assert 60 <= by_geo.get("US", 0) <= 75
    assert 25 <= by_geo.get("GB", 0) <= 40


def test_country_weights_partial_fallback():
    # If env weights cover only SOME geos, fall back to flat to avoid
    # silently dropping other countries
    os.environ["GT_COUNTRY_WEIGHTS"] = "US:90"
    try:
        from ghosttraffic.scheduler.planner import plan_day
        import random
        c = _make_campaign(["US", "GB", "CA"])
        jobs = plan_day(c, target_sessions=100, rng=random.Random(42))
        by_geo = {}
        for j in jobs:
            by_geo[j["country"]] = by_geo.get(j["country"], 0) + 1
        # GB + CA should still appear (flat fallback)
        assert by_geo.get("GB", 0) > 0
        assert by_geo.get("CA", 0) > 0
    finally:
        os.environ.pop("GT_COUNTRY_WEIGHTS", None)
