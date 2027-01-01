"""v0.12.179 — Monetag removed from ad networks (supersedes v117).

Chef's order: "monetag re file remove kore daw" — Monetag / quge5 /
uplcm and friends were pushing auto-redirects on page load (qemow,
frs2c). We no longer recognise them as ad traffic, so the target
redirect guard treats every Monetag call as a foreign redirect.
"""
import sys
sys.path.insert(0, "src")


def test_monetag_hosts_removed_from_allowlist():
    from ghosttraffic.browser.resource_blocker import AD_NETWORK_HOSTS
    for host in ("monetag.com", "propellerads.com", "quge5.com",
                 "uplcm.com", "rimkitpu.com", "sync.monetag.com",
                 "ck.monetag.com", "propu.sh", "onclkds.com"):
        assert host not in AD_NETWORK_HOSTS, \
            f"{host} still present — Monetag purge incomplete"


def test_resource_blocker_still_supports_other_networks():
    """Adsterra / Google Ads / HilltopAds etc still allowed."""
    from ghosttraffic.browser.resource_blocker import AD_NETWORK_HOSTS
    for host in ("abscloud.org", "doubleclick.net",
                 "googlesyndication.com", "hilltopads.net"):
        assert host in AD_NETWORK_HOSTS


def test_ad_monitor_drops_monetag_patterns():
    from ghosttraffic.behavior.ad_render_monitor import _AD_HOST_PATTERNS
    lowered = tuple(s.lower() for s in _AD_HOST_PATTERNS)
    for host in ("monetag", "propellerads", "quge5", "uplcm",
                 "moutsamsamin", "disorderstatus"):
        assert host not in lowered, \
            f"ad_render_monitor still knows {host}"


def test_ad_monitor_still_detects_adsterra():
    from ghosttraffic.behavior.ad_render_monitor import _AD_HOST_PATTERNS
    assert "adsterra" in _AD_HOST_PATTERNS
    assert "abscloud" in _AD_HOST_PATTERNS
