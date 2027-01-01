"""v0.12.174 — route-level redirect guard tests."""
from __future__ import annotations

import asyncio
import pathlib

from ghosttraffic.behavior import target_redirect_guard as trg


class FakeFrame:
    pass


class FakePage:
    def __init__(self, main_frame):
        self.main_frame = main_frame
        self._routed = False
        self._handler = None

    async def route(self, pattern, handler):
        self._routed = True
        self._handler = handler

    async def unroute(self, pattern):
        self._routed = False
        self._handler = None


class FakeRequest:
    def __init__(self, url, frame, resource_type="document"):
        self.url = url
        self.frame = frame
        self.resource_type = resource_type


class FakeRoute:
    def __init__(self, request):
        self.request = request
        self.action = None  # 'continue' or 'abort'

    async def continue_(self):
        self.action = "continue"

    async def abort(self, reason=None):
        self.action = f"abort:{reason}"


def run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


def test_module_exists():
    assert pathlib.Path(
        "src/ghosttraffic/behavior/target_redirect_guard.py"
    ).exists()


def test_install_sets_host_and_route():
    mf = FakeFrame()
    page = FakePage(mf)
    run(trg.install(page, "https://cyberanowar.xyz/blog/"))
    assert page._routed is True
    assert getattr(page, trg._HOST_ATTR) == "cyberanowar.xyz"


def test_install_is_idempotent():
    mf = FakeFrame()
    page = FakePage(mf)
    run(trg.install(page, "https://example.com/"))
    call_count_before = page._routed
    run(trg.install(page, "https://example.com/"))
    assert call_count_before == page._routed  # still routed, no duplicate


def test_same_host_nav_is_allowed():
    mf = FakeFrame()
    page = FakePage(mf)
    run(trg.install(page, "https://cyberanowar.xyz/"))
    req = FakeRequest("https://cyberanowar.xyz/post/foo",
                      frame=mf, resource_type="document")
    route = FakeRoute(req)
    run(page._handler(route, req))
    assert route.action == "continue"


def test_cross_host_main_frame_doc_is_aborted():
    mf = FakeFrame()
    page = FakePage(mf)
    run(trg.install(page, "https://cyberanowar.xyz/"))
    # The exact hijack URL chef reported
    req = FakeRequest(
        "https://qemow.com/go/1740870?click_id=dcrpcv29joec73fi5icg",
        frame=mf, resource_type="document",
    )
    route = FakeRoute(req)
    run(page._handler(route, req))
    assert route.action.startswith("abort")
    assert trg.blocks(page) == 1


def test_subframe_doc_is_allowed():
    """Iframe ads MUST load — blocking them kills ad impressions."""
    mf = FakeFrame()
    iframe = FakeFrame()
    page = FakePage(mf)
    run(trg.install(page, "https://cyberanowar.xyz/"))
    req = FakeRequest(
        "https://adsterra-iframe.example/ad.html",
        frame=iframe, resource_type="document",
    )
    route = FakeRoute(req)
    run(page._handler(route, req))
    assert route.action == "continue"


def test_non_document_resource_is_allowed():
    """Scripts, XHR, images etc never trigger top-level redirect."""
    mf = FakeFrame()
    page = FakePage(mf)
    run(trg.install(page, "https://cyberanowar.xyz/"))
    for rt in ("script", "xhr", "fetch", "image", "font"):
        req = FakeRequest("https://monetag.com/tag.js",
                          frame=mf, resource_type=rt)
        route = FakeRoute(req)
        run(page._handler(route, req))
        assert route.action == "continue", f"{rt} was blocked"


def test_subdomain_of_target_is_allowed():
    mf = FakeFrame()
    page = FakePage(mf)
    run(trg.install(page, "https://cyberanowar.xyz/"))
    req = FakeRequest("https://cdn.cyberanowar.xyz/img",
                      frame=mf, resource_type="document")
    route = FakeRoute(req)
    run(page._handler(route, req))
    assert route.action == "continue"


def test_uninstall_is_safe_when_not_installed():
    page = FakePage(FakeFrame())
    run(trg.uninstall(page))  # must not raise


def test_uninstall_clears_flag():
    mf = FakeFrame()
    page = FakePage(mf)
    run(trg.install(page, "https://example.com/"))
    run(trg.uninstall(page))
    assert not getattr(page, trg._FLAG_ATTR)


def test_target_module_wires_the_guard():
    """target.py must await target_redirect_guard.install in on_target."""
    src = pathlib.Path(
        "src/ghosttraffic/journeys/target.py"
    ).read_text(encoding="utf-8")
    assert "target_redirect_guard" in src
    assert "install(actor.page" in src
