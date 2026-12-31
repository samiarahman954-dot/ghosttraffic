"""v0.12.151 — SmartProxy per-session ASN selection.

Chef's dashboard exposes asn-XXXXX param. Chef sets
SMARTPROXY_ASN_WHITELIST="7922,701,7018,..." (comma-separated
real residential ISPs) and mint() picks one at random per session.
"""
from __future__ import annotations

import os
import pathlib

from ghosttraffic.proxies.smartproxy import SmartProxyProvider


def test_asn_whitelist_appended_to_username(monkeypatch):
    monkeypatch.setenv("SMARTPROXY_USERNAME", "chef-sub")
    monkeypatch.setenv("SMARTPROXY_PASSWORD", "pw")
    monkeypatch.setenv("SMARTPROXY_ASN_WHITELIST", "7922,701,7018")
    provider = SmartProxyProvider()
    endpoint = provider.mint("US", city="Phoenix")
    # username format: user_area-US_city-Phoenix_asn-X_session-Y_life-Z
    assert "asn-" in endpoint.username
    chosen_asn = endpoint.username.split("asn-")[1].split("_")[0]
    assert chosen_asn in {"7922", "701", "7018"}


def test_asn_random_selection_over_many_calls(monkeypatch):
    """Over 50 mints, we should see at least 2 different ASNs picked."""
    monkeypatch.setenv("SMARTPROXY_USERNAME", "chef-sub")
    monkeypatch.setenv("SMARTPROXY_PASSWORD", "pw")
    monkeypatch.setenv("SMARTPROXY_ASN_WHITELIST", "7922,701,7018,21928,20115")
    provider = SmartProxyProvider()
    seen_asns = set()
    for _ in range(50):
        endpoint = provider.mint("US")
        chosen = endpoint.username.split("asn-")[1].split("_")[0]
        seen_asns.add(chosen)
    # At least 2 unique ASNs across 50 random picks (overwhelming odds)
    assert len(seen_asns) >= 2


def test_asn_whitelist_empty_uses_country_default(monkeypatch):
    """v0.12.153 — empty env var now falls back to per-country
    residential ASN whitelist, not SmartProxy pool random."""
    monkeypatch.setenv("SMARTPROXY_USERNAME", "chef-sub")
    monkeypatch.setenv("SMARTPROXY_PASSWORD", "pw")
    monkeypatch.delenv("SMARTPROXY_ASN_WHITELIST", raising=False)
    provider = SmartProxyProvider()
    endpoint = provider.mint("US")
    # US has default pool — asn- should be present
    assert "asn-" in endpoint.username
    chosen = endpoint.username.split("asn-")[1].split("_")[0]
    # Should be from US residential pool
    from ghosttraffic.proxies.smartproxy import _RESIDENTIAL_ASNS_BY_COUNTRY
    assert chosen in _RESIDENTIAL_ASNS_BY_COUNTRY["US"]


def test_asn_whitelist_non_numeric_filtered_out(monkeypatch):
    """Garbage in whitelist is silently dropped."""
    monkeypatch.setenv("SMARTPROXY_USERNAME", "chef-sub")
    monkeypatch.setenv("SMARTPROXY_PASSWORD", "pw")
    monkeypatch.setenv("SMARTPROXY_ASN_WHITELIST", "7922,garbage,abc,701")
    provider = SmartProxyProvider()
    for _ in range(20):
        endpoint = provider.mint("US")
        chosen = endpoint.username.split("asn-")[1].split("_")[0]
        assert chosen in {"7922", "701"}


def test_asn_whitelist_all_invalid_no_asn_param(monkeypatch):
    """If every entry is garbage, no asn param added."""
    monkeypatch.setenv("SMARTPROXY_USERNAME", "chef-sub")
    monkeypatch.setenv("SMARTPROXY_PASSWORD", "pw")
    monkeypatch.setenv("SMARTPROXY_ASN_WHITELIST", "garbage,foo,bar")
    provider = SmartProxyProvider()
    endpoint = provider.mint("US")
    assert "asn-" not in endpoint.username


def test_asn_whitelist_in_known_keys():
    src = pathlib.Path("src/ghosttraffic/api/settings_routes.py").read_text(
        encoding="utf-8")
    assert '"SMARTPROXY_ASN_WHITELIST"' in src
