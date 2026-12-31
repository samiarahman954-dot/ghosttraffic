from __future__ import annotations

import os
import secrets

from ghosttraffic.proxies.base import ProxyProvider
from ghosttraffic.proxies.models import ProxyEndpoint


# There are TWO unrelated services called SmartProxy:
#   .com / decodo.com — host gate.smartproxy.com / gate.decodo.com,
#                       auth "user-{name}-country-{cc}-session-..."
#                       with HYPHEN separators, port 7000 / 10000
#   .net              — host {region}.smartproxy.net, port 3120,
#                       auth "{name}_area-{CC}_session-{TOK}_life-{MIN}"
#                       with UNDERSCORE separators between params
# We target the .net flavor by default because chef's sub-account
# dashboard (Proxy Generator) outputs that exact format, and the .com
# gateway rejects .net credentials with 407. Chef can override both
# host and port via SMARTPROXY_HOST / SMARTPROXY_PORT env in .env.
# Auto country-to-region routing: Smart Region (proxy.smartproxy.net)
# returns random countries ignoring our area-{CC} param, so we pick
# the region-locked host that matches the requested country. Chef can
# still hard-override with SMARTPROXY_HOST in .env for edge cases.
SMARTPROXY_PORT = int(os.environ.get("SMARTPROXY_PORT", "3120"))

# Country code → best matching SmartProxy region host.
_REGION_FOR_COUNTRY = {
    # North + South America → us.smartproxy.net
    "US": "us", "CA": "us", "MX": "us", "BR": "us", "AR": "us",
    "CL": "us", "CO": "us", "PE": "us",
    # Europe + MENA → eu.smartproxy.net
    "GB": "eu", "DE": "eu", "FR": "eu", "IT": "eu", "ES": "eu",
    "NL": "eu", "SE": "eu", "NO": "eu", "DK": "eu", "FI": "eu",
    "BE": "eu", "CH": "eu", "AT": "eu", "IE": "eu", "PT": "eu",
    "CZ": "eu", "PL": "eu", "GR": "eu", "RO": "eu", "HU": "eu",
    "TR": "eu", "AE": "eu", "SA": "eu", "ZA": "eu", "RU": "eu",
    "BG": "eu", "DJ": "eu",  # v0.12.116
    # Asia-Pacific → as.smartproxy.net
    "JP": "as", "KR": "as", "SG": "as", "HK": "as", "TW": "as",
    "CN": "as", "IN": "as", "ID": "as", "TH": "as", "VN": "as",
    "MY": "as", "PH": "as", "PK": "as",  # v0.12.148 + PK (Adsterra top)
    # Oceania → closest to US pool
    "AU": "us", "NZ": "us",
}


def _host_for_country(country: str) -> str:
    """Return the SmartProxy region host that owns the requested
    country's IP pool. Chef's SMARTPROXY_HOST env override wins."""
    override = os.environ.get("SMARTPROXY_HOST")
    if override:
        return override
    region = _REGION_FOR_COUNTRY.get(country.upper())
    if region == "eu":
        return "eu.smartproxy.net"
    if region == "as":
        return "as.smartproxy.net"
    return "us.smartproxy.net"  # default + Americas + Oceania

SMARTPROXY_COUNTRIES = frozenset({
    "US", "GB", "CA", "AU", "DE", "FR", "IT", "ES", "NL", "SE",
    "NO", "DK", "FI", "BE", "CH", "AT", "IE", "PT", "CZ", "JP",
    "KR", "SG", "HK", "TW", "BR", "MX", "ZA", "AE", "TR", "IN",
    "BG", "DJ",  # v0.12.116
    # v0.12.148 — Adsterra TOP MAINSTREAM GEOs (Dec 28-Jan 3 week)
    "PK", "PH", "SA",
})


class SmartProxyProvider(ProxyProvider):
    name = "smartproxy"

    def __init__(self) -> None:
        self._user = os.environ.get("SMARTPROXY_USERNAME")
        self._pw = os.environ.get("SMARTPROXY_PASSWORD")
        if not self._user or not self._pw:
            raise RuntimeError("SMARTPROXY_USERNAME / SMARTPROXY_PASSWORD must be set")

    def supports_country(self, country: str) -> bool:
        return country.upper() in SMARTPROXY_COUNTRIES

    def mint(self, country: str, *, city: str | None = None,
             session_token: str | None = None,
             ttl_seconds: int = 600) -> ProxyEndpoint:
        country = country.upper()
        if not self.supports_country(country):
            raise ValueError(f"SmartProxy does not cover {country}")
        # smartproxy.net username format (confirmed from dashboard's
        # Proxy Setup Parameters page):
        #   {subacct}_area-{CC}_city-{CityName}_session-{TOK}_life-{MIN}
        # UNDERSCORE between params, HYPHEN inside each param. The
        # `session` param must be 4-12 alphanumeric chars and `life`
        # is 1-1440 minutes — otherwise the gateway rejects with 407.
        _ALNUM = "".join(ch for ch in (session_token or "")
                         if ch.isalnum())[:12]
        token = _ALNUM if len(_ALNUM) >= 4 \
                       else secrets.token_hex(4)  # 8 alnum chars
        mins = max(1, min(1440, ttl_seconds // 60))
        parts = [self._user, f"area-{country.upper()}"]
        if city:
            # smartproxy.net city-NewYork style: CamelCase, no spaces
            city_tok = "".join(w.capitalize()
                                for w in city.replace("_", " ").split())
            if city_tok:
                parts.append(f"city-{city_tok}")
        # v0.12.151 — chef's SmartProxy dashboard exposes per-session
        # ASN selection via asn-XXXXX param in username. Default is
        # "Random" (any ASN from pool) which gave chef datacenter IPs
        # (PacketHub AS147049, GSL AS137409) → Traffic Sentinel flagged
        # VPN+45. Chef can set SMARTPROXY_ASN_WHITELIST env to a
        # comma-separated list of ASN numbers (e.g. "7922,701,7018")
        # and we pick one at random per session. Only real residential
        # ISP ASNs → zero datacenter leak → Real 0 verdict.
        asn_whitelist = os.environ.get("SMARTPROXY_ASN_WHITELIST", "").strip()
        if asn_whitelist:
            asns = [a.strip() for a in asn_whitelist.split(",")
                    if a.strip().isdigit()]
            if asns:
                import random
                chosen_asn = random.choice(asns)
                parts.append(f"asn-{chosen_asn}")
        parts.append(f"session-{token}")
        parts.append(f"life-{mins}")
        username = "_".join(parts)
        # Auto-select region host based on requested country, so chef
        # never has to edit .env to switch geographies. If chef set
        # SMARTPROXY_HOST manually it still wins (handled inside the
        # helper). Port override still honoured from env.
        host = _host_for_country(country)
        port = int(os.environ.get("SMARTPROXY_PORT", SMARTPROXY_PORT))
        return ProxyEndpoint(
            provider=self.name, scheme="http",
            host=host, port=port,
            username=username, password=self._pw,
            sticky_token=token, country=country, city=city,
            ttl_seconds=ttl_seconds,
        )
