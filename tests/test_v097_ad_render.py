"""v0.12.97 — ad render fixes: network allowlist + viewability dwell + diag."""
import pathlib
import sys
sys.path.insert(0, "src")


def test_ad_network_hosts_defined():
    from ghosttraffic.browser.resource_blocker import AD_NETWORK_HOSTS
    assert isinstance(AD_NETWORK_HOSTS, frozenset)
    # Core Adsterra domains
    for h in ("adsterra.com", "highperformanceformat.com",
              "revenuecpmgate.com"):
        assert h in AD_NETWORK_HOSTS, f"{h} missing"


def test_ad_network_check():
    from ghosttraffic.browser.resource_blocker import _is_ad_network
    assert _is_ad_network("adsterra.com") is True
    assert _is_ad_network("www.highperformanceformat.com") is True
    assert _is_ad_network("subdomain.googlesyndication.com") is True
    assert _is_ad_network("lemoratex.com") is False
    assert _is_ad_network("") is False


def test_resource_blocker_passes_ad_networks():
    """Even in aggressive mode, ad network hosts must pass through."""
    body = pathlib.Path("src/ghosttraffic/browser/resource_blocker.py").read_text(encoding="utf-8")
    assert "_is_ad_network(host)" in body
    # The check must happen BEFORE the blocked-resource filter
    idx_ad = body.find("_is_ad_network(host)")
    idx_block = body.find("if req.resource_type in blocked:")
    assert idx_ad < idx_block, "ad network check must run first"


def test_ad_viewability_module_exists():
    from ghosttraffic.behavior.ad_viewability import dwell_on_ads
    assert callable(dwell_on_ads)


def test_target_dwell_calls_ad_viewability():
    body = pathlib.Path("src/ghosttraffic/journeys/target.py").read_text(encoding="utf-8")
    assert "from ghosttraffic.behavior.ad_viewability import dwell_on_ads" in body
    assert "dwell_on_ads(actor" in body


def test_ad_viewability_covers_adsterra_selectors():
    """Our ad selector list must catch Adsterra's common containers."""
    body = pathlib.Path("src/ghosttraffic/behavior/ad_viewability.py").read_text(encoding="utf-8")
    # Adsterra-specific selectors
    assert "container-" in body  # Adsterra Direct/Social Bar wrapper
    assert "data-cfasync" in body  # Adsterra defers on this
    # Iframe-based ads
    assert "iframe[src*=" in body
    assert "adsterra" in body.lower()


def test_ad_diag_module_exists():
    from ghosttraffic.tools.ad_diag import ad_render_check, AD_NETWORKS
    assert callable(ad_render_check)
    assert "adsterra" in AD_NETWORKS
    assert "googlesyndication" in AD_NETWORKS


def test_diag_route_registered():
    body = pathlib.Path("src/ghosttraffic/api/routes.py").read_text(encoding="utf-8")
    assert "/diag/ad-check" in body
    assert "diag_ad_check" in body
    assert "class AdCheckIn" in body


def test_dwell_on_ads_returns_zero_on_no_slots():
    """Must return 0 (not crash) when page has no ad containers."""
    from ghosttraffic.behavior.ad_viewability import dwell_on_ads
    import asyncio

    class _FakePage:
        viewport_size = {"width": 1280, "height": 800}
        async def evaluate(self, *a, **k): return []
        async def wait_for_timeout(self, ms): pass

    class _FakeActor:
        page = _FakePage()

    n = asyncio.run(dwell_on_ads(_FakeActor()))
    assert n == 0


def test_dwell_on_ads_scrolls_each_slot():
    """Given 3 slots, must invoke evaluate + wait_for_timeout."""
    from ghosttraffic.behavior.ad_viewability import dwell_on_ads
    import asyncio

    class _Page:
        viewport_size = {"width": 1280, "height": 800}
        def __init__(self):
            self.scroll_calls = 0
            self.wait_calls = 0
        async def evaluate(self, js, *args):
            if "window.scrollTo" in js:
                self.scroll_calls += 1
                return None
            # Initial find call returns 3 slots
            return [
                {"selector": "#ad1", "top": 200, "height": 250},
                {"selector": "#ad2", "top": 800, "height": 250},
                {"selector": "#ad3", "top": 1600, "height": 250},
            ]
        async def wait_for_timeout(self, ms): self.wait_calls += 1

    class _Actor:
        def __init__(self, p): self.page = p

    p = _Page()
    n = asyncio.run(dwell_on_ads(_Actor(p), max_slots=10, per_slot_seconds=0.01))
    assert n == 3
    assert p.scroll_calls == 3
    # v0.12.154 — 1 initial lazy-load wait + 3 per-slot waits = 4
    assert p.wait_calls == 4
