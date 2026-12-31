from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager
from typing import AsyncIterator

from patchright.async_api import Browser, BrowserContext, Page, async_playwright

from ghosttraffic.browser import resource_blocker, sec_ch_ua_stripper
from ghosttraffic.browser.fingerprint import derive
from ghosttraffic.browser.launcher import context_options, launch_args, executable_path
from ghosttraffic.browser.state_store import StateStore
from ghosttraffic.browser.stealth import build_init_script
from ghosttraffic.db.models import Profile
from ghosttraffic.proxies.models import ProxyLease

log = logging.getLogger(__name__)


class BrowserSession:
    def __init__(self, page: Page, context: BrowserContext,
                 profile: Profile, lease: ProxyLease | None) -> None:
        self.page = page
        self.context = context
        self.profile = profile
        self.lease = lease


class BrowserController:
    def __init__(self, state_store: StateStore | None = None,
                 headless: bool = True,
                 ram_lite: bool | None = None,
                 resource_block_mode: str | None = None) -> None:
        self.store = state_store or StateStore()
        self.headless = headless
        # Resolve RAM-lite / blocker modes once from env so a mid-run env
        # mutation doesn't flip behavior between sessions of the same pool.
        if ram_lite is None:
            ram_lite = os.environ.get("GT_RAM_MODE", "auto").lower() == "low"
        self.ram_lite = ram_lite
        self.resource_block_mode = resource_block_mode or os.environ.get(
            "GT_RESOURCE_BLOCK_MODE", "balanced" if ram_lite else "off",
        )

    @asynccontextmanager
    async def session(self, profile: Profile,
                      lease: ProxyLease | None = None) -> AsyncIterator[BrowserSession]:
        fp = derive(profile)
        init_js = build_init_script(profile, fp)
        stored_state = self.store.load(str(profile.id))
        opts = context_options(profile, lease, storage_state=stored_state)
        args = launch_args(profile, ram_lite=self.ram_lite)
        exe = executable_path(profile)

        async with async_playwright() as pw:
            launch_kw: dict = dict(
                headless=self.headless, args=args,
                ignore_default_args=["--enable-automation"],
            )
            # v0.12.107 — prefer REAL Google Chrome over Playwright-
            # Chromium when GT_USE_CHROME!=0 (default ON). Chrome
            # installed on the user's machine. Chromium differs from
            # Chrome at binary level: component versions, font sets,
            # WebGL extension order — all of which top-tier ad bot
            # detection (Adsterra, DataDome, Akamai) uses to tag a
            # browser as "Playwright/Chromium, not Chrome". Default
            # ON so chef gets real Chrome without toggling anything;
            # falls back to Chromium if Chrome not installed.
            import os as _os
            raw_uc = _os.environ.get("GT_USE_CHROME", "1").strip().lower()
            use_chrome = raw_uc not in ("0", "false", "no", "off")
            # v0.12.111 — multi-browser rotation: pick browser channel
            # per-session using profile id. Chrome / Edge / Firefox mix
            # makes aggregate "all Chrome" pattern go away. Weighted:
            # Chrome 60%, Edge 30%, Firefox 10% (Firefox needs a
            # different Playwright engine so skipped unless available).
            chosen_channel = None
            if use_chrome and not exe:
                from ghosttraffic.browser.channel_picker import pick_channel
                chosen_channel = pick_channel(profile.id)
                launch_kw["channel"] = chosen_channel
            if exe:
                launch_kw["executable_path"] = exe
            try:
                browser: Browser = await pw.chromium.launch(**launch_kw)
            except Exception as chrome_err:
                # Chrome/Edge channel requested but binary not found —
                # fall back to Playwright's Chromium so session still
                # runs; log so chef sees exact reason.
                if "channel" in launch_kw:
                    import logging as _log
                    _log.getLogger(__name__).warning(
                        "GT_USE_CHROME=1 but %s launch failed "
                        "(%s); falling back to Chromium",
                        chosen_channel, chrome_err)
                    launch_kw.pop("channel", None)
                    browser = await pw.chromium.launch(**launch_kw)
                else:
                    raise
            ctx: BrowserContext = await browser.new_context(**opts)
            await ctx.add_init_script(init_js)
            # v0.12.111 — returning visitor simulation. 35% of sessions
            # act as returning (pre-populated cookies/localStorage) so
            # aggregate "all first-time" tell goes away.
            try:
                from ghosttraffic.behavior.returning_visitor import (
                    apply_returning_state,
                )
                # Extract target domain from campaign URL if available
                tgt_url = getattr(self, "target_url", None) or ""
                from urllib.parse import urlparse as _urlparse
                dom = (_urlparse(tgt_url).netloc or "").lower()
                if dom and profile.id:
                    await apply_returning_state(
                        ctx, dom, str(profile.id), visit_count=0)
            except Exception as _rv_err:
                import logging as _rv_log
                _rv_log.getLogger(__name__).debug(
                    "returning_visitor apply failed: %r", _rv_err)
            # v0.12.152 — ORDER MATTERS. Playwright fires route handlers
            # in REVERSE registration order, so the LAST registered route
            # gets first chance. Previously stripper was registered first
            # and resource_blocker second → resource_blocker fired first,
            # called continue_() WITHOUT stripping Sec-CH-UA, request went
            # to network with Chromium's auto-sent sec-ch-ua headers still
            # present. Chef's Traffic Sentinel caught sec-ch-ua on his
            # Safari iOS profiles → chrome:true fingerprint → Bot flag.
            #
            # Fix: register stripper AFTER resource_blocker so stripper
            # fires first, strips Sec-CH-UA, then chains to resource_blocker
            # via continue_(). Resource_blocker then sees stripped headers
            # and either continues or blocks the resource. Both handlers
            # run correctly.
            if self.resource_block_mode and self.resource_block_mode != "off":
                await resource_blocker.install(
                    ctx, mode=self.resource_block_mode,
                )
            # Strip Sec-CH-UA family headers for Safari/iOS/Firefox
            # profiles — Chromium engine auto-sends them even when the
            # UA says otherwise, and sitepulse/any analytics would flag
            # "Chromium brand under Safari UA" as a bot tell.
            await sec_ch_ua_stripper.install(ctx, profile)
            page: Page = await ctx.new_page()
            # v0.12.95: pre-seed cursor position inside viewport before any
            # navigation. Real users always have a cursor somewhere BEFORE
            # a page loads; a clean cursor-at-0,0 state + instant action is
            # a known PerimeterX/DataDome heuristic for synthetic traffic.
            try:
                import random as _r
                _rng = _r.Random()
                vp = page.viewport_size or {"width": 1280, "height": 800}
                cx = vp["width"] * _rng.uniform(0.2, 0.8)
                cy = vp["height"] * _rng.uniform(0.2, 0.8)
                await page.mouse.move(cx, cy, steps=_rng.randint(6, 14))
            except Exception:
                pass
            try:
                yield BrowserSession(page=page, context=ctx,
                                      profile=profile, lease=lease)
            finally:
                try:
                    state = await ctx.storage_state()
                    self.store.save(str(profile.id), state)
                except Exception as e:
                    log.warning("storage_state save failed for %s: %r",
                                profile.id, e)
                await ctx.close()
                await browser.close()
