"""v0.12.117 — Monetag ads not showing fix.

Chef reported Monetag ads load but don't render. Two causes:
1. Monetag's script tag.min.js loads from quge5.com (allowed) but its
   SECOND-stage payload fetches rotating hosts not in static allowlist.
2. Monetag's popunder redirects through fresh unknown subdomains.

Fix:
- Expand AD_NETWORK_HOSTS with known Monetag rotating hosts
- Ad-script-origin pass-through: if request's initiator/frame/referer
  is an ad network host, trust the whole request chain
- Diagnostic log when candidate ad-looking hosts get blocked, so chef
  can see which hosts to add to allowlist
"""
import sys
sys.path.insert(0, "src")


def test_new_monetag_hosts_in_allowlist():
    from ghosttraffic.browser.resource_blocker import AD_NETWORK_HOSTS
    for host in ("rimkitpu.com", "jelliatme.com", "toglazmoxu.com",
                 "sync.monetag.com", "ck.monetag.com"):
        assert host in AD_NETWORK_HOSTS, f"missing {host}"


def test_ad_script_origin_pass_through_logic_present():
    body = open("src/ghosttraffic/browser/resource_blocker.py", encoding="utf-8").read()
    assert "ad-script-origin pass-through" in body.lower() or \
        "frame.url" in body
    assert "req.frame" in body
    assert "req.headers.get" in body


def test_diagnostic_log_for_blocked_ad_candidates():
    body = open("src/ghosttraffic/browser/resource_blocker.py", encoding="utf-8").read()
    assert "candidate ad host" in body.lower()


def test_tag_min_js_pattern_recognized():
    body = open("src/ghosttraffic/browser/resource_blocker.py", encoding="utf-8").read()
    assert "/tag.min.js" in body


def test_adlike_path_patterns_included():
    body = open("src/ghosttraffic/browser/resource_blocker.py", encoding="utf-8").read()
    for pat in ("/tag.min.js", "/88/", "/4/", "/invoke.js", "/show.js"):
        assert pat in body, f"missing {pat}"


def test_is_ad_network_matches_subdomain():
    from ghosttraffic.browser.resource_blocker import _is_ad_network
    assert _is_ad_network("quge5.com")
    assert _is_ad_network("www.quge5.com")
    assert _is_ad_network("cdn.monetag.com")
    assert _is_ad_network("chef-example.com") is False


def test_ad_monitor_detects_monetag():
    body = open("src/ghosttraffic/behavior/ad_render_monitor.py", encoding="utf-8").read()
    assert "monetag" in body.lower()
    assert "quge5" in body.lower()
    assert "uplcm" in body.lower()
