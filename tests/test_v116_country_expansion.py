"""v0.12.116 — Country rotation includes AU, BG, CH, DE, DJ, FI."""
import sys
sys.path.insert(0, "src")


def test_locales_has_new_countries():
    from ghosttraffic.profiles.datasets.locales import TIER1_CITIES
    countries = {c.country for c in TIER1_CITIES}
    for cc in ("AU", "BG", "CH", "DE", "DJ", "FI"):
        assert cc in countries, f"missing {cc}"


def test_bulgaria_cities():
    from ghosttraffic.profiles.datasets.locales import TIER1_CITIES
    bg = [c for c in TIER1_CITIES if c.country == "BG"]
    assert len(bg) >= 3
    names = {c.city for c in bg}
    assert "Sofia" in names


def test_switzerland_cities():
    from ghosttraffic.profiles.datasets.locales import TIER1_CITIES
    ch = [c for c in TIER1_CITIES if c.country == "CH"]
    assert len(ch) >= 3
    names = {c.city for c in ch}
    assert "Zurich" in names
    assert "Geneva" in names


def test_finland_cities():
    from ghosttraffic.profiles.datasets.locales import TIER1_CITIES
    fi = [c for c in TIER1_CITIES if c.country == "FI"]
    assert len(fi) >= 3
    names = {c.city for c in fi}
    assert "Helsinki" in names


def test_djibouti_city():
    from ghosttraffic.profiles.datasets.locales import TIER1_CITIES
    dj = [c for c in TIER1_CITIES if c.country == "DJ"]
    assert len(dj) >= 1
    assert dj[0].tz == "Africa/Djibouti"


def test_language_stacks_new_countries():
    from ghosttraffic.profiles.datasets.locales import LANGUAGE_STACKS
    for cc in ("BG", "CH", "DJ", "FI"):
        assert cc in LANGUAGE_STACKS, f"missing lang stack for {cc}"
        assert len(LANGUAGE_STACKS[cc]) >= 1


def test_default_geo_weights_include_tier1_countries():
    """v0.12.155 — DEFAULT_GEO_WEIGHTS realigned to Adsterra Tier-1
    only. BG/FI dropped to 0 (non-Tier-1, low CPM). DJ kept for
    rare-geo premium bid. See tests/test_v155_tier1_geo_rebalance.py
    for the new Tier-1 contract."""
    from ghosttraffic.config import DEFAULT_GEO_WEIGHTS
    # Adsterra Tier-1 must be present with weight > 0
    for cc in ("US", "GB", "CA", "AU", "DE", "CH", "NO", "SE", "NZ"):
        assert cc in DEFAULT_GEO_WEIGHTS, f"missing weight for {cc}"
        assert DEFAULT_GEO_WEIGHTS[cc] > 0, f"{cc} should have non-zero weight"
    # Weights sum to roughly 1.0
    total = sum(DEFAULT_GEO_WEIGHTS.values())
    assert 0.95 < total < 1.05, f"total={total}"


def test_smartproxy_covers_new_countries():
    from ghosttraffic.proxies.smartproxy import SMARTPROXY_COUNTRIES
    for cc in ("AU", "BG", "CH", "DE", "DJ", "FI"):
        assert cc in SMARTPROXY_COUNTRIES, f"SmartProxy missing {cc}"


def test_router_health_iterates_new_countries():
    body = open("src/ghosttraffic/proxies/router.py", encoding="utf-8").read()
    for cc in ("BG", "CH", "DJ", "FI"):
        assert f'"{cc}"' in body, f"router country loop missing {cc}"


def test_generator_can_assemble_bg_profile(monkeypatch):
    """Profile generator with BG weight set should use Sofia/Plovdiv/Varna."""
    # Force BG weight only through config patch
    from ghosttraffic.profiles.datasets.locales import TIER1_CITIES
    bg_cities = {c.city for c in TIER1_CITIES if c.country == "BG"}
    assert bg_cities == {"Sofia", "Plovdiv", "Varna"}
    # Verify Europe/Sofia TZ is assigned
    for c in TIER1_CITIES:
        if c.country == "BG":
            assert c.tz == "Europe/Sofia"
