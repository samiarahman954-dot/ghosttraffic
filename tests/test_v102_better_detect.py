"""v0.12.102 — better ad container detection + new verdicts.

Chef's debug showed:
  fired=29, ok=24, failed=5
  containers_total=0

Analysis: 24 ad requests succeeded (Adsterra served OK) but we
reported 0 containers. Two things:

1. Our iframe selector list was missing bauval + abscloud as src.
   Fixed: regex covers all known ad network hosts.

2. We didn't count ad <script> tags on the page separately.
   Fixed: adScripts count reveals "chef installed scripts but
   containers aren't there" case → new verdict 'ads_not_installed'.
"""
import asyncio
import sys
sys.path.insert(0, "src")


def test_summary_reports_ad_scripts_count():
    """Monitor result must include ad_scripts_in_page."""
    from ghosttraffic.behavior.ad_render_monitor import AdRenderMonitor

    class _P:
        def on(self, event, fn): pass
        async def wait_for_timeout(self, ms): pass
        async def wait_for_timeout(self, ms): pass
        async def evaluate(self, *a, **k):
            return {
                "containers": [],
                "hasAds": 0,
                "adScripts": 24,  # 24 scripts loaded
                "pageUrl": "https://cyberanowar.xyz/",
                "pageTitle": "Chef Blog",
            }

    m = AdRenderMonitor()
    m.ad_requests = [{"url": f"https://bauval.org/x{i}"} for i in range(29)]
    m.ad_responses = [{"url": "x", "status": 200} for _ in range(24)]
    m.ad_failures = [{"url": "x", "failure": "ERR"} for _ in range(5)]
    r = asyncio.run(m.summarize_and_log(_P()))

    assert r["ad_scripts_in_page"] == 24
    assert r["ad_requests_fired"] == 29


def test_verdict_ads_not_installed_when_scripts_but_no_containers():
    """Exactly chef's situation: 24 ad scripts in page, 0 containers."""
    from ghosttraffic.behavior.ad_render_monitor import AdRenderMonitor

    class _P:
        def on(self, event, fn): pass
        async def wait_for_timeout(self, ms): pass
        async def evaluate(self, *a, **k):
            return {
                "containers": [],
                "hasAds": 0,
                "adScripts": 24,
                "pageUrl": "https://cyberanowar.xyz/",
            }

    m = AdRenderMonitor()
    m.ad_requests = [{"url": "https://bauval.org/x"}]
    r = asyncio.run(m.summarize_and_log(_P()))
    assert r["verdict"] == "ads_not_installed", (
        "24 scripts + 0 containers must verdict=ads_not_installed")


def test_verdict_rendered_when_iframe_present():
    """Iframe from ad network = rendered regardless of containers."""
    from ghosttraffic.behavior.ad_render_monitor import AdRenderMonitor

    class _P:
        def on(self, event, fn): pass
        async def wait_for_timeout(self, ms): pass
        async def evaluate(self, *a, **k):
            return {
                "containers": [
                    {"selector": "iframe[ad-network]", "w": 728,
                     "h": 90, "filled": True},
                ],
                "hasAds": 1,
                "adScripts": 1,
                "pageUrl": "https://cyberanowar.xyz/",
            }

    m = AdRenderMonitor()
    m.ad_requests = [{"url": "https://bauval.org/x"}]
    r = asyncio.run(m.summarize_and_log(_P()))
    assert r["verdict"] == "rendered"
    assert r["iframe_ads"] == 1


def test_verdict_partial_failure_when_some_requests_fail():
    """Some requests succeed, some fail — distinct from blocked."""
    from ghosttraffic.behavior.ad_render_monitor import AdRenderMonitor

    class _P:
        def on(self, event, fn): pass
        async def wait_for_timeout(self, ms): pass
        async def evaluate(self, *a, **k):
            return {
                "containers": [],
                "hasAds": 0,
                "adScripts": 0,
                "pageUrl": "https://x/",
            }

    m = AdRenderMonitor()
    m.ad_requests = [{"url": "https://bauval.org/x"}]
    m.ad_failures = [{"url": "https://abscloud.org/x", "failure": "ERR"}]
    r = asyncio.run(m.summarize_and_log(_P()))
    assert r["verdict"] in ("partial_failure", "blocked_or_failed",
                             "ads_not_installed")


def test_js_regex_covers_chef_domains():
    """The JS regex AD_HOSTS inside the evaluate() block must match
    chef's remaining ad networks. v0.12.179 removed Monetag from the
    regex, keeping only Adsterra / Google Ads / third-party families."""
    import pathlib
    body = pathlib.Path("src/ghosttraffic/behavior/ad_render_monitor.py").read_text()
    # Locate the AD_HOSTS regex literal, not the whole module.
    start = body.find("const AD_HOSTS = /")
    assert start != -1, "AD_HOSTS regex not found"
    end = body.find("/i;", start) + 3
    regex_line = body[start:end]
    for h in ("bauval", "abscloud", "adsterra"):
        assert h in regex_line, f"{h} missing from JS regex"
    for removed in ("monetag", "quge5", "uplcm", "propellerads"):
        assert removed not in regex_line, \
            f"{removed} still in JS regex — Monetag purge incomplete"
