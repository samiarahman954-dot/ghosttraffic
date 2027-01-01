"""v0.12.100 — passive ad render monitor + debug visibility."""
import asyncio
import pathlib
import sys
sys.path.insert(0, "src")


def test_monitor_module_exists():
    from ghosttraffic.behavior.ad_render_monitor import (
        AdRenderMonitor, _is_ad_url,
    )
    assert callable(_is_ad_url)
    assert AdRenderMonitor


def test_is_ad_url_detects_chef_domains():
    from ghosttraffic.behavior.ad_render_monitor import _is_ad_url
    # Chef's actual ad codes (Adsterra family kept in v0.12.179)
    assert _is_ad_url("https://bauval.org/21/abcdef") is True
    assert _is_ad_url("https://abscloud.org/1/xxx") is True
    # AdSense / Google Ads
    assert _is_ad_url("https://googlesyndication.com/foo") is True
    # v0.12.179 — Monetag removed per chef's order
    assert _is_ad_url("https://quge5.com/88/tag.min.js") is False
    assert _is_ad_url("https://uplcm.com/4/12575376") is False
    # Non-ad
    assert _is_ad_url("https://cyberanowar.xyz/post/1") is False
    assert _is_ad_url("") is False


def test_runner_wires_ad_monitor_on_target_step():
    body = pathlib.Path("src/ghosttraffic/journeys/runner.py").read_text(encoding="utf-8")
    assert "from ghosttraffic.behavior.ad_render_monitor import" in body
    assert "AdRenderMonitor()" in body
    assert "ad_monitor.attach(actor.page)" in body
    assert "ad_monitor.summarize_and_log" in body


def test_monitor_records_requests():
    """Attach to a mock page; synthesize a request; verify recorded."""
    from ghosttraffic.behavior.ad_render_monitor import AdRenderMonitor

    class _FakeReq:
        url = "https://bauval.org/21/xxx"
        method = "GET"
        resource_type = "script"

    class _FakePage:
        def __init__(self):
            self._handlers = {}
        def on(self, event, fn):
            self._handlers[event] = fn
        async def wait_for_timeout(self, ms): pass
        async def evaluate(self, *a, **k):
            return {"containers": [], "hasAds": 0}

    p = _FakePage()
    m = AdRenderMonitor()
    m.attach(p)
    p._handlers["request"](_FakeReq())
    assert len(m.ad_requests) == 1
    assert m.ad_requests[0]["url"] == "https://bauval.org/21/xxx"


def test_monitor_summarize_computes_verdict():
    from ghosttraffic.behavior.ad_render_monitor import AdRenderMonitor
    import random

    class _FakePage:
        def on(self, event, fn): pass
        async def wait_for_timeout(self, ms): pass
        async def evaluate(self, *a, **k):
            return {
                "containers": [
                    {"selector": "#ad1", "w": 728, "h": 90, "filled": True},
                    {"selector": "#ad2", "w": 300, "h": 250, "filled": False},
                ],
                "hasAds": 1,
            }

    m = AdRenderMonitor()
    m.ad_requests = [{"url": "https://bauval.org/x"}]
    r = asyncio.run(m.summarize_and_log(_FakePage()))
    assert r["containers_total"] == 2
    assert r["containers_filled"] == 1
    assert r["verdict"] == "rendered"


def test_monitor_detects_no_calls():
    from ghosttraffic.behavior.ad_render_monitor import AdRenderMonitor
    class _FakePage:
        def on(self, event, fn): pass
        async def wait_for_timeout(self, ms): pass
        async def evaluate(self, *a, **k):
            return {"containers": [], "hasAds": 0}
    m = AdRenderMonitor()
    r = asyncio.run(m.summarize_and_log(_FakePage()))
    assert r["verdict"] == "no_ad_calls"


def test_monitor_detects_empty_slots():
    from ghosttraffic.behavior.ad_render_monitor import AdRenderMonitor
    class _FakePage:
        def on(self, event, fn): pass
        async def wait_for_timeout(self, ms): pass
        async def evaluate(self, *a, **k):
            return {
                "containers": [
                    {"selector": "#ad1", "w": 728, "h": 90, "filled": False},
                ],
                "hasAds": 0,
            }
    m = AdRenderMonitor()
    m.ad_requests = [{"url": "https://bauval.org/x"}]
    r = asyncio.run(m.summarize_and_log(_FakePage()))
    assert r["verdict"] == "requested_but_empty"
