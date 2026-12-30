from __future__ import annotations

from typing import Any

import httpx

from ghosttraffic.proxies.models import CanaryResult, ProxyEndpoint
from ghosttraffic.stealth_native import (
    ImpersonateClient, curl_impersonate_available,
    curl_cffi_available, cffi_get,
)

IP_INFO_ENDPOINTS = (
    "https://ipinfo.io/json",
    "https://ifconfig.co/json",
    "https://api.ipify.org?format=json",
)

DATACENTER_TOKENS = (
    "amazon", "aws", "google", "gcp", "cloud", "digitalocean", "linode",
    "ovh", "hetzner", "vultr", "oracle", "microsoft", "azure", "contabo",
    "leaseweb", "choopa", "akamai", "fastly", "cloudflare", "scaleway",
    "server", "hosting", "datacenter", "colo",
    # v0.12.145 — chef's Traffic Sentinel caught these specific
    # SmartProxy-leaked datacenter ASNs (Dec 30 report):
    #   AS147049 PacketHub S.A. (Seattle) — flagged "hosting + vpn"
    #   AS137409 GSL Networks Pty LTD (Dallas) — flagged "hosting + vpn"
    "packethub", "gsl networks", "gsl ", "pty ltd",
    # Common hosting/VPN ASN keywords SmartProxy pools sometimes leak
    "psychz", "limestone", "dedi", "colocation", "quadranet",
    "frantech", "buyvm", "ramnode", "sharktech", "inception",
    "nexril", "cogent", "hivelocity", "worldstream", "velianet",
    # VPN-branded ASNs (residential proxies sometimes use shared
    # commercial VPN pools — Traffic Sentinel flags these as proxy)
    "nordvpn", "expressvpn", "mullvad", "protonvpn", "privateinternet",
    "mnd", "hwholdings", "m247", "datacamp", "clouvider",
)


def _looks_datacenter(text: str | None) -> bool:
    if not text:
        return False
    return any(tok in text.lower() for tok in DATACENTER_TOKENS)


def _country_code(data: dict[str, Any]) -> str | None:
    for key in ("country_iso", "country_code", "countryCode", "country"):
        v = data.get(key)
        if isinstance(v, str) and len(v) == 2:
            return v.upper()
    return None


def _norm_city(s: str | None) -> str:
    if not s:
        return ""
    return "".join(c for c in s.lower() if c.isalnum())


def _probe(url: str, proxy_url: str, timeout: float = 15.0) -> dict[str, Any]:
    """Probe an IP-info endpoint through the proxy. 3-tier TLS strategy:

      1. curl_cffi (preferred — Python-wrapped, works on Windows, Chrome TLS)
      2. curl-impersonate binary (Linux/macOS dev, Chrome TLS)
      3. httpx (last resort, Python's default TLS)

    Why Chrome TLS matters here: if the proxy sees non-Chrome TLS from our
    own canary check, that's a bot-shaped request flowing through chef's
    residential IP. Advanced proxy anti-fraud (SmartProxy/BrightData) could
    flag the IP as "mixed-browser-user" which hurts its reputation for the
    chef's actual Playwright/Patchright traffic that follows.
    """
    # Tier 1: curl_cffi (Python-native, cross-platform)
    if curl_cffi_available():
        try:
            r = cffi_get(url, proxy=proxy_url, timeout=timeout,
                         headers={"User-Agent": "Mozilla/5.0"})
            if 200 <= r.status_code < 400:
                ct = r.headers.get("content-type", "")
                if "json" in ct or url.endswith("json"):
                    return r.json()
                return {"ip": r.text.strip()}
        except Exception:
            pass

    # Tier 2: curl-impersonate binary
    if curl_impersonate_available():
        try:
            client = ImpersonateClient(timeout_s=timeout, proxy=proxy_url)
            r = client.get(url, headers={"User-Agent": "Mozilla/5.0"})
            if r.status >= 200 and r.status < 400:
                try:
                    return r.json()
                except Exception:
                    return {"ip": r.text().strip()}
        except Exception:
            pass

    # Tier 3: httpx fallback (last resort — Python TLS fingerprint)
    with httpx.Client(proxy=proxy_url, timeout=timeout, trust_env=False,
                      headers={"User-Agent": "Mozilla/5.0"}) as c:
        r = c.get(url)
        r.raise_for_status()
        if "json" in r.headers.get("content-type", "") or url.endswith("json"):
            return r.json()
        return {"ip": r.text.strip()}


def _dns_resolver_check(proxy_url: str) -> tuple[bool, str | None]:
    """Compare direct-IP vs via-proxy-IP against Cloudflare's trace.
    If they match, the proxy is leaking the real IP. Prefers curl_cffi
    so Cloudflare doesn't see a Python-TLS user hitting its edge."""
    try:
        if curl_cffi_available():
            d_r = cffi_get("https://1.1.1.1/cdn-cgi/trace", timeout=10.0)
            direct_ip = _parse_trace_ip(d_r.text)
            v_r = cffi_get("https://1.1.1.1/cdn-cgi/trace",
                           proxy=proxy_url, timeout=12.0)
            via_ip = _parse_trace_ip(v_r.text)
        else:
            with httpx.Client(timeout=10.0, trust_env=False) as direct:
                direct_r = direct.get("https://1.1.1.1/cdn-cgi/trace")
                direct_ip = _parse_trace_ip(direct_r.text)
            with httpx.Client(proxy=proxy_url, timeout=12.0,
                              trust_env=False) as via:
                via_r = via.get("https://1.1.1.1/cdn-cgi/trace")
                via_ip = _parse_trace_ip(via_r.text)
    except Exception:
        return False, None
    if not direct_ip or not via_ip:
        return False, None
    leak = direct_ip == via_ip
    return leak, via_ip


def _parse_trace_ip(body: str) -> str | None:
    for line in body.splitlines():
        if line.startswith("ip="):
            return line.split("=", 1)[1].strip()
    return None


def verify(endpoint: ProxyEndpoint, *, expected_country: str,
           expected_isp: str | None = None,
           expected_city: str | None = None) -> CanaryResult:
    res = CanaryResult(ok=False)
    data: dict[str, Any] = {}
    last_err: Exception | None = None

    for url in IP_INFO_ENDPOINTS:
        try:
            data = _probe(url, endpoint.url)
            if data:
                break
        except Exception as e:
            last_err = e
            continue

    if not data:
        res.issues.append(f"all ip probes failed: {last_err!r}")
        return res

    res.raw = data
    res.ip = data.get("ip") or data.get("query")
    res.country = _country_code(data)
    res.city = data.get("city")
    res.asn = data.get("asn") or data.get("org") or data.get("as")
    res.isp = data.get("org") or data.get("isp") or data.get("company")

    if not res.ip:
        res.issues.append("probe returned no ip field")
        return res

    if res.country and res.country != expected_country.upper():
        res.issues.append(
            f"country mismatch: got {res.country}, want {expected_country}"
        )

    if _looks_datacenter(res.asn) or _looks_datacenter(res.isp):
        res.is_datacenter = True
        res.issues.append(f"datacenter ASN/ISP: {res.asn or res.isp}")

    # v0.12.58 — CIDR-based datacenter detection. Catches IPs that
    # whois reverse-lookup misses (ASN field shows a corporate name
    # that doesn't include a datacenter token). Covers the top
    # hosting providers by CIDR prefix, orthogonal to the WHOIS
    # text heuristic above.
    try:
        from ghosttraffic.proxies.asn_filter import is_datacenter_ip
        if res.ip and is_datacenter_ip(res.ip):
            res.is_datacenter = True
            res.issues.append(f"datacenter CIDR: {res.ip}")
    except Exception:  # pragma: no cover — defensive
        pass

    if expected_city and res.city:
        if _norm_city(res.city) != _norm_city(expected_city):
            res.issues.append(
                f"city drift: got {res.city}, want {expected_city}"
            )

    leak, _ = _dns_resolver_check(endpoint.url)
    res.dns_leak = leak
    if leak:
        res.issues.append("dns leak: direct and proxied resolver IPs match")

    ok_country = res.country is None or res.country == expected_country.upper()
    # City drift is informational — don't flip ok unless caller treats it as hard
    res.ok = not res.is_datacenter and not res.dns_leak and ok_country
    return res
