"""v0.12.176 — JS-level redirect guard tests.

v174's route.abort() approach caused browser's native block page
(ERR_BLOCKED_BY_CLIENT) to replace the publisher tab — the worst
possible outcome. v176 replaces it with an add_init_script that
overrides Location setters BEFORE the page's own JS loads, so the
ad script's navigation call is a silent no-op.
"""
from __future__ import annotations

import asyncio
import pathlib


def test_module_uses_add_init_script_not_page_route():
    src = pathlib.Path(
        "src/ghosttraffic/behavior/target_redirect_guard.py"
    ).read_text(encoding="utf-8")
    assert "add_init_script" in src
    # The v174 route-abort behaviour must be gone — no active call
    # to route.abort or page.route("**/*", ...).
    assert "await route.abort" not in src
    assert 'await page.route("**/*"' not in src


def test_js_traps_href_setter():
    src = pathlib.Path(
        "src/ghosttraffic/behavior/target_redirect_guard.py"
    ).read_text(encoding="utf-8")
    assert "Location.prototype" in src
    assert "href" in src
    assert "getOwnPropertyDescriptor" in src


def test_js_traps_assign_and_replace():
    src = pathlib.Path(
        "src/ghosttraffic/behavior/target_redirect_guard.py"
    ).read_text(encoding="utf-8")
    assert "Location.prototype.assign" in src
    assert "Location.prototype.replace" in src


def test_js_traps_window_open_self():
    src = pathlib.Path(
        "src/ghosttraffic/behavior/target_redirect_guard.py"
    ).read_text(encoding="utf-8")
    assert "window.open" in src
    assert "'_self'" in src


def test_js_scrubs_meta_refresh():
    src = pathlib.Path(
        "src/ghosttraffic/behavior/target_redirect_guard.py"
    ).read_text(encoding="utf-8")
    assert "http-equiv" in src
    assert "MutationObserver" in src


def test_build_js_interpolates_target_host():
    import sys
    sys.path.insert(0, "src")
    from ghosttraffic.behavior import target_redirect_guard as trg
    js = trg._build_js("cyberanowar.xyz")
    assert '"cyberanowar.xyz"' in js
    # Must NOT leak the format string
    assert "%s" not in js


def test_host_parsing_strips_www_prefix():
    import sys
    sys.path.insert(0, "src")
    from ghosttraffic.behavior import target_redirect_guard as trg
    assert trg._host("https://www.example.com/foo") == "example.com"
    assert trg._host("https://sub.example.com/") == "sub.example.com"
    assert trg._host("not a url") == ""


def test_same_host_matches_subdomains_only():
    import sys
    sys.path.insert(0, "src")
    from ghosttraffic.behavior import target_redirect_guard as trg
    assert trg._is_same_site("example.com", "example.com")
    assert trg._is_same_site("cdn.example.com", "example.com")
    assert not trg._is_same_site("evil-example.com", "example.com")
    assert not trg._is_same_site("example.org", "example.com")


class FakePage:
    def __init__(self):
        self.init_scripts = []
        self.evaluated = []

    async def add_init_script(self, js):
        self.init_scripts.append(js)

    async def evaluate(self, js):
        self.evaluated.append(js)


def test_install_registers_init_script():
    import sys
    sys.path.insert(0, "src")
    from ghosttraffic.behavior import target_redirect_guard as trg
    page = FakePage()
    asyncio.new_event_loop().run_until_complete(
        trg.install(page, "https://cyberanowar.xyz/post/foo"))
    assert len(page.init_scripts) == 1
    # Also applied to current document to cover the first landing
    assert len(page.evaluated) >= 1
    assert "cyberanowar.xyz" in page.init_scripts[0]


def test_install_is_idempotent():
    import sys
    sys.path.insert(0, "src")
    from ghosttraffic.behavior import target_redirect_guard as trg
    page = FakePage()
    loop = asyncio.new_event_loop()
    loop.run_until_complete(trg.install(page, "https://example.com/"))
    loop.run_until_complete(trg.install(page, "https://example.com/"))
    # Second install must not add another init script (duplicate
    # would double-wrap Location setters).
    assert len(page.init_scripts) == 1
