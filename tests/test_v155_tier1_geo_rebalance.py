"""v0.12.155 — Adsterra Tier-1 geo rebalance + add New Zealand.

Adsterra support (Jamie) confirmed Tier-1 countries for organic
traffic: Norway, New Zealand, Australia, Sweden, USA, Canada,
Switzerland, Germany, UK. Chef's DEFAULT_GEO_WEIGHTS realigned
to maximize CPM. Non-Tier-1 countries (BG, FI, JP, PK, PH, SA)
weights dropped to 0.
"""
from __future__ import annotations

from ghosttraffic.config import DEFAULT_GEO_WEIGHTS
from ghosttraffic.profiles.datasets.locales import TIER1_CITIES
from ghosttraffic.profiles.generator import ADSTERRA_COUNTRY_DEVICE_MIX
from ghosttraffic.proxies.smartproxy import (
    _REGION_FOR_COUNTRY, _RESIDENTIAL_ASNS_BY_COUNTRY,
    SMARTPROXY_COUNTRIES,
)


ADSTERRA_TIER1 = {"US", "GB", "CA", "AU", "CH", "NO", "SE", "DE", "NZ"}


def test_all_tier1_countries_have_positive_weight():
    """Every Adsterra Tier-1 country must have a non-zero weight."""
    for cc in ADSTERRA_TIER1:
        assert cc in DEFAULT_GEO_WEIGHTS, f"{cc} missing from geo weights"
        assert DEFAULT_GEO_WEIGHTS[cc] > 0, f"{cc} has zero weight"


def test_tier1_weights_sum_to_most_of_distribution():
    """Tier-1 countries should receive >=90% of total weight (CPM focus)."""
    total = sum(DEFAULT_GEO_WEIGHTS.values())
    tier1_sum = sum(DEFAULT_GEO_WEIGHTS[cc] for cc in ADSTERRA_TIER1
                    if cc in DEFAULT_GEO_WEIGHTS)
    assert tier1_sum / total >= 0.90, (
        f"Tier-1 only {tier1_sum/total:.0%} of weights; should be >=90%")


def test_default_geo_weights_sum_to_one():
    """Sanity: weights normalize."""
    total = sum(DEFAULT_GEO_WEIGHTS.values())
    assert abs(total - 1.0) < 0.01, f"weights sum {total}, expected ~1.0"


def test_nz_is_now_supported_by_smartproxy():
    assert "NZ" in SMARTPROXY_COUNTRIES


def test_nz_has_residential_asn_pool():
    assert "NZ" in _RESIDENTIAL_ASNS_BY_COUNTRY
    assert len(_RESIDENTIAL_ASNS_BY_COUNTRY["NZ"]) >= 3
    # Spark NZ AS4648 must be in pool
    assert "4648" in _RESIDENTIAL_ASNS_BY_COUNTRY["NZ"]


def test_nz_mapped_to_us_region():
    """NZ should route to us.smartproxy.net (Oceania → US pool)."""
    assert _REGION_FOR_COUNTRY.get("NZ") == "us"


def test_nz_has_adsterra_device_mix():
    assert "NZ" in ADSTERRA_COUNTRY_DEVICE_MIX
    nz_mix = ADSTERRA_COUNTRY_DEVICE_MIX["NZ"]
    assert abs(sum(nz_mix.values()) - 1.0) < 0.01


def test_gb_and_de_have_device_mix_now():
    """v155: GB and DE got device preferences (missing in v148)."""
    assert "GB" in ADSTERRA_COUNTRY_DEVICE_MIX
    assert "DE" in ADSTERRA_COUNTRY_DEVICE_MIX


def test_nz_has_locale_cities():
    nz_cities = [c for c in TIER1_CITIES if c.country == "NZ"]
    assert len(nz_cities) >= 3
    city_names = {c.city for c in nz_cities}
    assert "Auckland" in city_names
    assert "Wellington" in city_names


def test_non_tier1_removed_from_weights():
    """Non-Tier-1 (BG, FI, JP, PK, PH, SA) should be dropped or near-zero."""
    non_tier1_total = sum(
        DEFAULT_GEO_WEIGHTS.get(cc, 0)
        for cc in ("BG", "FI", "JP", "PK", "PH", "SA")
    )
    # Non-Tier-1 combined should be < 10% of total
    assert non_tier1_total < 0.10, (
        f"Non-Tier-1 sum {non_tier1_total:.2f} too high (should be <0.10)")
