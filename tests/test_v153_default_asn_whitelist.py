"""v0.12.153 — per-country default ASN whitelist.

Chef shouldn't have to type ASN numbers in Settings. Each country
now has a built-in default whitelist of top residential ISP ASNs.
Zero datacenter, zero VPN, zero hosting providers.
"""
from __future__ import annotations

import pathlib

from ghosttraffic.proxies.smartproxy import (
    _RESIDENTIAL_ASNS_BY_COUNTRY, SmartProxyProvider,
)


def test_default_asn_pool_exists_for_adsterra_top_countries(monkeypatch):
    """Every Adsterra TOP MAINSTREAM country must have a default ASN pool."""
    # From v148 ADSTERRA_COUNTRY_DEVICE_MIX
    required = {"US", "GB", "CA", "AU", "DE", "BG", "DJ", "CH",
                "FI", "NO", "SE", "JP", "PK", "PH", "SA"}
    for cc in required:
        assert cc in _RESIDENTIAL_ASNS_BY_COUNTRY, (
            f"{cc} has no default residential ASN pool")
        assert len(_RESIDENTIAL_ASNS_BY_COUNTRY[cc]) > 0


def test_default_us_pool_contains_major_carriers():
    us = _RESIDENTIAL_ASNS_BY_COUNTRY["US"]
    # Top 3 US residential ISPs
    assert "7922" in us   # Comcast
    assert "701" in us    # Verizon
    assert "7018" in us   # AT&T


def test_asn_randomly_picked_from_country_default(monkeypatch):
    monkeypatch.setenv("SMARTPROXY_USERNAME", "chef-sub")
    monkeypatch.setenv("SMARTPROXY_PASSWORD", "pw")
    monkeypatch.delenv("SMARTPROXY_ASN_WHITELIST", raising=False)
    provider = SmartProxyProvider()
    seen = set()
    for _ in range(80):
        ep = provider.mint("US")
        asn = ep.username.split("asn-")[1].split("_")[0]
        seen.add(asn)
    # Across 80 random picks from 9-ASN pool, must see at least 4 unique
    assert len(seen) >= 4
    # All must be from US pool
    assert seen.issubset(set(_RESIDENTIAL_ASNS_BY_COUNTRY["US"]))


def test_env_override_wins_over_default(monkeypatch):
    """Chef's explicit env var overrides the default pool."""
    monkeypatch.setenv("SMARTPROXY_USERNAME", "chef-sub")
    monkeypatch.setenv("SMARTPROXY_PASSWORD", "pw")
    monkeypatch.setenv("SMARTPROXY_ASN_WHITELIST", "99999,88888")
    provider = SmartProxyProvider()
    for _ in range(20):
        ep = provider.mint("US")
        asn = ep.username.split("asn-")[1].split("_")[0]
        assert asn in {"99999", "88888"}, (
            "env override should win over country default")


def test_country_without_default_gets_no_asn_param(monkeypatch):
    """A country we don't have a pool for = no asn param (SmartProxy default)."""
    monkeypatch.setenv("SMARTPROXY_USERNAME", "chef-sub")
    monkeypatch.setenv("SMARTPROXY_PASSWORD", "pw")
    monkeypatch.delenv("SMARTPROXY_ASN_WHITELIST", raising=False)
    # IT isn't in our pool map (as of v153)
    if "IT" not in _RESIDENTIAL_ASNS_BY_COUNTRY:
        provider = SmartProxyProvider()
        ep = provider.mint("IT")
        assert "asn-" not in ep.username


def test_residential_pool_has_no_datacenter_asns():
    """Make sure NONE of our defaults are known datacenter/hosting ASNs."""
    bad_asns = {
        "147049",  # PacketHub
        "137409",  # GSL Networks
        "16509",   # AWS
        "14061",   # DigitalOcean
        "8075",    # Microsoft Azure
        "15169",   # Google
        "16276",   # OVH
        "20473",   # Choopa/Vultr
        "9009",    # M247
    }
    for cc, asns in _RESIDENTIAL_ASNS_BY_COUNTRY.items():
        for asn in asns:
            assert asn not in bad_asns, (
                f"{cc} default pool contains bad ASN {asn}")
