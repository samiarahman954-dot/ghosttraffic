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

# v0.12.153 — residential ISP ASNs per country. Default pool of
# clean last-mile carriers. Zero datacenter, zero VPN, zero hosting
# providers. Used when SMARTPROXY_ASN_WHITELIST env var is empty.
# Picked per session randomly for natural IP distribution.
# Sources: BGPView.io top residential ASNs by country (Dec 2026).
_RESIDENTIAL_ASNS_BY_COUNTRY = {
    # USA — top 9 residential carriers
    "US": ["7922", "701", "7018", "21928", "20115", "22773",
            "209", "5650", "33363"],
    # UK — top broadband + mobile carriers
    "GB": ["2856", "5607", "12576", "5089", "6871", "20712"],
    # Canada — top residential ISPs
    "CA": ["812", "577", "6327", "852", "5645", "6453"],
    # Germany — Deutsche Telekom, Vodafone, 1&1, O2, Unitymedia
    "DE": ["3320", "3209", "8881", "6805", "20825", "31334"],
    # France — Orange, SFR, Bouygues, Free
    "FR": ["3215", "15557", "5410", "12322", "8228"],
    # Netherlands — KPN, Ziggo, Vodafone NL
    "NL": ["1136", "33915", "1101", "2611"],
    # Australia — Telstra, Optus, TPG, iiNet
    "AU": ["1221", "7474", "7545", "4854", "38285"],
    # Japan — NTT, KDDI, SoftBank, J:COM
    "JP": ["17676", "2514", "2516", "4713", "9824"],
    # Switzerland — Swisscom, Sunrise, Salt
    "CH": ["3303", "6730", "15600"],
    # Sweden — Telia, Com Hem, Telenor
    "SE": ["3301", "39651", "2119", "8473"],
    # Norway — Telenor, Telia, Get
    "NO": ["2119", "5619", "41164", "25400"],
    # Finland — DNA, Elisa, Telia
    "FI": ["16086", "719", "1759"],
    # Bulgaria — Vivacom, A1, Telenor
    "BG": ["8866", "13124", "29580", "41313"],
    # Djibouti — Djibouti Telecom (small pool)
    "DJ": ["30983"],
    # Philippines — PLDT, Globe, Converge
    "PH": ["9299", "4775", "17639", "23944"],
    # Pakistan — PTCL, Nayatel, Wi-Tribe
    "PK": ["17557", "138620", "24499"],
    # Saudi Arabia — STC, Mobily, Zain
    "SA": ["25019", "35819", "39386"],
    # v0.12.155 — New Zealand — Spark NZ, Vodafone NZ, 2degrees, Vocus
    "NZ": ["4648", "9790", "9500", "4771"],
}


SMARTPROXY_COUNTRIES = frozenset({
    "US", "GB", "CA", "AU", "DE", "FR", "IT", "ES", "NL", "SE",
    "NO", "DK", "FI", "BE", "CH", "AT", "IE", "PT", "CZ", "JP",
    "KR", "SG", "HK", "TW", "BR", "MX", "ZA", "AE", "TR", "IN",
    "BG", "DJ",  # v0.12.116
    # v0.12.148 — Adsterra TOP MAINSTREAM GEOs (Dec 28-Jan 3 week)
    "PK", "PH", "SA",
    "NZ",  # v0.12.155 — Adsterra Tier-1 organic traffic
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
        # VPN+45. v0.12.153 — use PER-COUNTRY default whitelist of top
        # residential ISPs if env var not set. Chef can override with
        # SMARTPROXY_ASN_WHITELIST env for custom lists.
        asn_whitelist = os.environ.get("SMARTPROXY_ASN_WHITELIST", "").strip()
        if asn_whitelist:
            # Explicit override — chef set a specific list
            asns = [a.strip() for a in asn_whitelist.split(",")
                    if a.strip().isdigit()]
        else:
            # Default: top residential ISPs for this country. Zero
            # datacenter/VPN/hosting ASNs. If country not in map,
            # empty list = no asn param (SmartProxy pool default).
            asns = _RESIDENTIAL_ASNS_BY_COUNTRY.get(country, [])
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
