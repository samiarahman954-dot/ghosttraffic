"""v0.12.101 — strict ad-domain matching so lookalike domains don't
false-positive. Fixes a bug found in v100 audit:

Before: _is_ad_url("https://notbauval.org/x") = True (substring)
After:  _is_ad_url("https://notbauval.org/x") = False (label match)
"""
import sys
sys.path.insert(0, "src")


def test_exact_domain_match():
    from ghosttraffic.behavior.ad_render_monitor import _is_ad_url
    assert _is_ad_url("https://bauval.org/x") is True
    assert _is_ad_url("https://adsterra.com/x") is True
    assert _is_ad_url("https://doubleclick.net/x") is True


def test_subdomain_match():
    from ghosttraffic.behavior.ad_render_monitor import _is_ad_url
    assert _is_ad_url("https://cdn.bauval.org/x") is True
    assert _is_ad_url("https://ads.doubleclick.net/x") is True


def test_lookalike_domains_rejected():
    """notbauval.org, fakeadsterratrick.com etc must NOT match."""
    from ghosttraffic.behavior.ad_render_monitor import _is_ad_url
    assert _is_ad_url("https://notbauval.org/x") is False
    assert _is_ad_url("https://fakeadsterratrick.com/x") is False


def test_monetag_rejected_v179():
    """v0.12.179 — Monetag purged from ad allowlist. quge5/uplcm
    no longer recognised; treated as foreign redirect."""
    from ghosttraffic.behavior.ad_render_monitor import _is_ad_url
    assert _is_ad_url("https://quge5.com/x") is False
    assert _is_ad_url("https://us.quge5.com/x") is False
    assert _is_ad_url("https://uplcm.com/x") is False
    assert _is_ad_url("https://monetag.com/x") is False


def test_chef_site_not_matched():
    from ghosttraffic.behavior.ad_render_monitor import _is_ad_url
    assert _is_ad_url("https://cyberanowar.xyz/post/1") is False
    assert _is_ad_url("https://lemoratex.com/") is False
