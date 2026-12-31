"""Regression: SmartProxy auth matches smartproxy.net Proxy Generator."""
import os


def test_mint_produces_smartproxy_net_format(monkeypatch):
    """v0.12.153 — username now includes asn-XXXXX by default
    (residential ISP whitelist). Format still matches .net style."""
    monkeypatch.setenv("SMARTPROXY_USERNAME", "smart-ahpollob")
    monkeypatch.setenv("SMARTPROXY_PASSWORD", "W5creative")
    monkeypatch.delenv("SMARTPROXY_ASN_WHITELIST", raising=False)
    from ghosttraffic.proxies.smartproxy import (
        SmartProxyProvider, _RESIDENTIAL_ASNS_BY_COUNTRY,
    )
    p = SmartProxyProvider()
    ep = p.mint("US", session_token="CA65J2ZuGj", ttl_seconds=900)
    # Dashboard-shown format with asn param:
    #   smart-ahpollob_area-US_asn-XXXXX_session-CA65J2ZuGj_life-15
    u = ep.username
    assert u.startswith("smart-ahpollob_area-US_asn-")
    assert u.endswith("_session-CA65J2ZuGj_life-15")
    # The chosen ASN must be from our US residential pool
    chosen = u.split("asn-")[1].split("_")[0]
    assert chosen in _RESIDENTIAL_ASNS_BY_COUNTRY["US"]
    assert ep.password == "W5creative"
    assert ep.host == "us.smartproxy.net", ep.host
    assert ep.port == 3120, ep.port


def test_env_override(monkeypatch):
    monkeypatch.setenv("SMARTPROXY_USERNAME", "smart-ahpollob")
    monkeypatch.setenv("SMARTPROXY_PASSWORD", "W5creative")
    monkeypatch.setenv("SMARTPROXY_HOST", "eu.smartproxy.net")
    monkeypatch.setenv("SMARTPROXY_PORT", "4444")
    from ghosttraffic.proxies.smartproxy import SmartProxyProvider
    p = SmartProxyProvider()
    ep = p.mint("US", session_token="xyz")
    assert ep.host == "eu.smartproxy.net"
    assert ep.port == 4444


def test_auto_region_per_country(monkeypatch):
    monkeypatch.setenv("SMARTPROXY_USERNAME", "smart-ahpollob")
    monkeypatch.setenv("SMARTPROXY_PASSWORD", "W5creative")
    monkeypatch.delenv("SMARTPROXY_HOST", raising=False)
    from ghosttraffic.proxies.smartproxy import SmartProxyProvider
    p = SmartProxyProvider()
    # Each campaign geo auto-routed to matching region.
    assert p.mint("US", session_token="t1").host == "us.smartproxy.net"
    assert p.mint("CA", session_token="t2").host == "us.smartproxy.net"
    assert p.mint("GB", session_token="t3").host == "eu.smartproxy.net"
    assert p.mint("DE", session_token="t4").host == "eu.smartproxy.net"
    assert p.mint("JP", session_token="t5").host == "as.smartproxy.net"
    assert p.mint("SG", session_token="t6").host == "as.smartproxy.net"
    assert p.mint("AU", session_token="t7").host == "us.smartproxy.net"
