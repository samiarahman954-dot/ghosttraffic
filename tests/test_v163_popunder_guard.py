"""v0.12.163 — nav-push popunder hijack protection.

Chef's bug: publisher popunder (Adsterra abscloud, Monetag uplcm)
uses nav-push pattern where current window navigates to the ad
landing and a new tab holds the publisher. Our bot's actor.page
pointer stayed on the (now-ad) tab; scroll/smartlink-click work
ran against the ad instead of the publisher. Zero impressions,
zero smartlink clicks, wasted session.

v163 adds:
- src/ghosttraffic/behavior/popunder_guard.py module
  - attach(actor, target_hostname) — records target host
  - ensure_on_target(actor, target_hostname=None) — scans context
    pages; if actor.page is not on target, swaps to the tab that is
- target.py wires guard in at session start + after each popunder
  click trigger point
- multi_page_journey.py inline hijack recovery after each internal-
  page safe_background_click
- popad_nav._dwell_in_popunder NO LONGER SCROLLS — was scrolling
  the ad landing page (chef saw this), now just waits for load then
  returns
"""
from __future__ import annotations

import pathlib


def test_popunder_guard_module_exists():
    p = pathlib.Path("src/ghosttraffic/behavior/popunder_guard.py")
    assert p.exists()
    src = p.read_text(encoding="utf-8")
    assert "def attach" in src
    assert "def ensure_on_target" in src


def test_guard_module_imports():
    from ghosttraffic.behavior import popunder_guard
    assert hasattr(popunder_guard, "attach")
    assert hasattr(popunder_guard, "ensure_on_target")


def test_guard_host_normalizes_www_and_lowercase():
    from ghosttraffic.behavior.popunder_guard import _host
    assert _host("https://www.Example.com/foo") == "example.com"
    assert _host("https://sub.example.com") == "sub.example.com"
    assert _host("") == ""


def test_target_py_wires_popunder_guard():
    src = pathlib.Path(
        "src/ghosttraffic/journeys/target.py"
    ).read_text(encoding="utf-8")
    # attach() called at session start
    assert "popunder_guard.attach" in src
    # ensure_on_target() called after popunder trigger
    assert "popunder_guard.ensure_on_target" in src
    # v163 marker present
    assert "v0.12.163" in src


def test_multi_page_journey_hijack_recovery():
    src = pathlib.Path(
        "src/ghosttraffic/behavior/multi_page_journey.py"
    ).read_text(encoding="utf-8")
    # Inline hijack recovery logic present
    assert "v0.12.163" in src
    assert "expected_host" in src
    assert "publisher_tab" in src
    assert "bring_to_front" in src


def test_dwell_in_popunder_no_longer_scrolls():
    src = pathlib.Path(
        "src/ghosttraffic/behavior/popad_nav.py"
    ).read_text(encoding="utf-8")
    # The scroll loop that chef saw was:
    #   for _ in range(rng.randint(1, 3)):
    #       await popup.mouse.wheel(0, rng.uniform(200, 600))
    # That loop + wheel call must be gone.
    assert "popup.mouse.wheel" not in src
    # New behavior: just wait for load, then short settle, then return.
    # v163 marker present
    assert "v0.12.163" in src


def test_no_interactive_mouse_or_keyboard_on_popup():
    """Popup tab should get ZERO synthetic user input — no click,
    no mouse, no keyboard — because it's the ad landing, not ours."""
    src = pathlib.Path(
        "src/ghosttraffic/behavior/popad_nav.py"
    ).read_text(encoding="utf-8")
    assert "popup.mouse.click" not in src
    assert "popup.mouse.wheel" not in src
    assert "popup.keyboard" not in src
    assert "popup.click" not in src


def test_guard_attaches_idempotently():
    """Calling attach twice on same actor doesn't duplicate listener."""
    from ghosttraffic.behavior import popunder_guard

    class _FakeContext:
        def __init__(self):
            self.listener_count = 0
        def on(self, event, cb):
            self.listener_count += 1

    class _FakePage:
        def __init__(self, ctx):
            self.context = ctx
            self.url = "https://example.com/post/1"

    class _FakeActor:
        def __init__(self):
            self._ctx = _FakeContext()
            self.page = _FakePage(self._ctx)

    a = _FakeActor()
    popunder_guard.attach(a, "https://example.com/post/1")
    first_count = a._ctx.listener_count
    popunder_guard.attach(a, "https://example.com/post/2")
    second_count = a._ctx.listener_count
    assert second_count == first_count, \
        "attach should not add a second listener on same actor"


def test_ensure_on_target_noop_when_already_on_target():
    """No swap needed when actor.page is already on target."""
    import asyncio
    from ghosttraffic.behavior import popunder_guard

    class _Page:
        def __init__(self, url):
            self.url = url
            self.context = None

    class _Actor:
        def __init__(self):
            self.page = _Page("https://cyberanowar.xyz/post/1")

    a = _Actor()

    async def _run():
        return await popunder_guard.ensure_on_target(
            a, "https://cyberanowar.xyz/post/1"
        )

    result = asyncio.run(_run())
    assert result is True
    # Page reference unchanged
    assert a.page.url == "https://cyberanowar.xyz/post/1"
