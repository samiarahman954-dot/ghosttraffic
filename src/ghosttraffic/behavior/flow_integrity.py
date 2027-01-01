"""v0.12.166 — Flow Integrity Monitor (FIM).

Chef's repeated bug: "tumi targeted link e jaor pore click korteso,
tumi main target theke baire chole jasso, ads e click diye sei
ads er landing page scroll korteso, main tatget er khbor nai."

Root cause: popunder/redirect ads on publisher pages sometimes
navigate the CURRENT tab (no new tab spawned) to the ad URL. Our
popunder_guard looks for a tab-swap pattern — when there's no
backup tab, we just continue running our scroll/click code on the
HIJACKED page. Impressions never fire on publisher. Worse: we
"engage" with the ad landing page, which hurts our account.

This monitor runs CONTINUOUSLY during every session:
 1. Snapshots the target URL at session start.
 2. Every 400-600 ms, checks the current page host.
 3. If host drifted off-target (not a smartlink click we expected),
    tries 3 recovery strategies in order:
      a) Swap to publisher tab via popunder_guard (if one exists).
      b) page.go_back() — hijacks usually appear after a navigate,
         so going back reaches the publisher.
      c) page.goto(original target URL) — hard re-navigate.
 4. Logs every hijack with source host, destination host, recovery
    outcome, so chef sees the proof in Debug panel.

Before every click (via safe_click), a verify_before_action call
aborts the click if we drifted off-target between decision and
execution.

During smartlink clicks (legit off-target), monitor is paused via
`expect_offsite(True/False)` wrapper so it doesn't fight the
intended navigation.
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

if TYPE_CHECKING:
    from ghosttraffic.behavior.actor import Actor

log = logging.getLogger(__name__)


def _host(url: str) -> str:
    try:
        h = (urlparse(url).netloc or "").lower()
        return h[4:] if h.startswith("www.") else h
    except Exception:
        return ""


class FlowIntegrityMonitor:
    """Per-session monitor. One instance per session."""

    def __init__(self, actor: "Actor", target_hostname: str,
                  session_id: str = "") -> None:
        self.actor = actor
        self.target_host = _host(target_hostname) or target_hostname
        self.session_id = session_id
        self.hijacks: list[dict[str, Any]] = []
        self.recoveries: int = 0
        self.recovery_failures: int = 0
        self.target_url: str = ""  # snapshotted at start
        self._bg_task: asyncio.Task | None = None
        self._stop = False
        self._started = False
        self._off_target_ok = False  # True during expected off-nav
        self._internal_page_hosts: set[str] = set()  # allowed hosts

    async def start(self) -> None:
        """Snapshot target URL + start background monitor + install
        fast-path framenavigated listener for real-time hijack detection
        (v0.12.167: 500ms poll alone was too slow — by the time monitor
        loop woke, ad page had already fired 'engagement' events)."""
        if self._started:
            return
        try:
            self.target_url = self.actor.page.url or ""
        except Exception:
            self.target_url = ""

        # v0.12.169 — HARD SAFETY: refuse to start FIM if the snapshot
        # target_url is invalid (empty, about:, chrome-error:, data:).
        # Otherwise FIM would: detect off-target → goto an invalid
        # target_url → framenavigated fires again → loop forever.
        # Chef's v168 report: "target link e jetei dei na" — this was
        # the infinite-loop bug when entry had already failed to an
        # error page by the time FIM wired.
        bad = (
            not self.target_url
            or self.target_url.startswith("about:")
            or self.target_url.startswith("chrome-error:")
            or self.target_url.startswith("data:")
            or self.target_url.startswith("file:")
            or self.target_host in ("", "chromewebdata")
        )
        if bad:
            log.warning(
                "FIM NOT STARTED — target_url invalid: %r, host: %r. "
                "Session runs WITHOUT hijack protection this round.",
                self.target_url[:80], self.target_host,
            )
            # Don't mark _started so future retries can work; but don't
            # install listeners or spawn monitor loop.
            return
        self._started = True
        self._internal_page_hosts.add(self.target_host)

        # v0.12.167 — realtime hijack detection via framenavigated event.
        # Fires the moment Chromium commits a navigation in the main
        # frame. We schedule an immediate recovery without waiting for
        # the 500ms poll cycle. Ignores subframe navigations (iframes
        # navigate constantly and that's fine).
        try:
            page = self.actor.page

            def _on_frame_nav(frame: Any) -> None:
                try:
                    if frame != page.main_frame:
                        return  # ignore iframes
                    if self._off_target_ok or self._stop:
                        return
                    new_host = _host(frame.url)
                    if not new_host:
                        return
                    if new_host == self.target_host:
                        return
                    if new_host.endswith("." + self.target_host):
                        return
                    if new_host in self._internal_page_hosts:
                        return
                    # Off-target navigation detected in real time!
                    asyncio.create_task(self.verify_and_recover())
                except Exception:
                    pass

            page.on("framenavigated", _on_frame_nav)
            self._frame_listener_installed = True
        except Exception as e:
            log.debug("FIM framenavigated listener failed: %r", e)

        self._bg_task = asyncio.create_task(self._monitor_loop())
        log.info("FIM started: target=%s session=%s",
                  self.target_host, self.session_id[:8])

    async def stop(self) -> None:
        """Cancel the monitor loop."""
        self._stop = True
        if self._bg_task is not None:
            self._bg_task.cancel()
            try:
                await self._bg_task
            except (asyncio.CancelledError, Exception):
                pass
        log.info(
            "FIM stopped: target=%s hijacks=%d recovered=%d failed=%d",
            self.target_host, len(self.hijacks),
            self.recoveries, self.recovery_failures,
        )

    def allow_host(self, host: str) -> None:
        """Mark a host as expected (sub-domain pages, CDN etc).
        Hijack detection ignores these."""
        h = _host(host) or host
        if h:
            self._internal_page_hosts.add(h)

    def expect_offsite(self, on: bool = True) -> None:
        """Pause hijack detection for legitimate off-navigations
        like smartlink clicks."""
        self._off_target_ok = on

    def current_host(self) -> str:
        try:
            return _host(self.actor.page.url)
        except Exception:
            return ""

    def is_on_target(self) -> bool:
        h = self.current_host()
        if not h:
            return False
        if h == self.target_host:
            return True
        if h.endswith("." + self.target_host):
            return True
        if h in self._internal_page_hosts:
            return True
        for allowed in self._internal_page_hosts:
            if allowed and h.endswith("." + allowed):
                return True
        return False

    async def verify_and_recover(self) -> bool:
        """Check host; if off-target, try 3 recovery strategies.

        v0.12.168 — recognize browser-internal states as NOT hijacks.
        v0.12.169 — reentrancy guard so our own goto doesn't re-trigger
        the monitor and cause an infinite loop.
        """
        if self._off_target_ok:
            return True
        if self.is_on_target():
            return True
        # v0.12.169 — reentrancy: a recovery's own page.goto() fires
        # framenavigated, which schedules another verify_and_recover,
        # which would try to recover again mid-recovery. Block.
        if getattr(self, "_in_recovery", False):
            return False
        self._in_recovery = True
        try:
            return await self._do_recover()
        finally:
            self._in_recovery = False

    async def _do_recover(self) -> bool:

        current_url = ""
        try:
            current_url = self.actor.page.url or ""
        except Exception:
            pass
        current = self.current_host()

        # v0.12.168 — browser-internal states (error page, blank, data URIs)
        # are NOT hijacks. Do a quiet single retry to target_url.
        is_browser_internal = (
            not current_url
            or current_url.startswith("chrome-error:")
            or current_url.startswith("about:")
            or current_url.startswith("data:")
            or current_url.startswith("file:")
            or current in ("chromewebdata", "")
        )
        if is_browser_internal:
            # v0.12.169 — only goto if target_url is a real URL.
            # Otherwise we would loop (goto about:blank → still about:blank
            # → recovery fires again).
            tu = self.target_url or ""
            if tu and tu.startswith(("http://", "https://")):
                try:
                    await self.actor.page.goto(
                        tu,
                        wait_until="domcontentloaded", timeout=15_000)
                    await asyncio.sleep(0.3)
                except Exception as e:
                    log.debug(
                        "FIM browser-internal recovery (%s) goto failed: %r",
                        current_url or "blank", e)
            # Don't log as hijack, don't count against recovery rate.
            return self.is_on_target()

        # v0.12.168 — recovery backoff. If we already failed 3+ times
        # on this session, stop spamming attempts.
        if self.recovery_failures >= 3:
            return False

        hijack = {
            "ts": time.time(),
            "from_target": self.target_host,
            "to_host": current,
            "to_url": current_url,
            "recovery": "",
        }

        # Strategy 1: publisher tab in context
        try:
            from ghosttraffic.behavior import popunder_guard
            ok = await popunder_guard.ensure_on_target(
                self.actor, self.target_host)
            if ok and self.is_on_target():
                hijack["recovery"] = "tab_swap"
                self.recoveries += 1
                self.hijacks.append(hijack)
                log.info("FIM recovered via tab_swap: %s → %s",
                          current, self.target_host)
                return True
        except Exception as e:
            log.debug("FIM tab_swap failed: %r", e)

        # Strategy 2: browser back
        try:
            await self.actor.page.go_back(
                wait_until="domcontentloaded", timeout=5_000)
            await asyncio.sleep(0.5)  # settle
            if self.is_on_target():
                hijack["recovery"] = "go_back"
                self.recoveries += 1
                self.hijacks.append(hijack)
                log.info("FIM recovered via go_back: %s → %s",
                          current, self.current_host())
                return True
        except Exception as e:
            log.debug("FIM go_back failed: %r", e)

        # Strategy 3: force goto original target URL
        goto_err = ""
        # v0.12.169 — only real http(s) URLs. about:/chrome-error here
        # would spin the loop.
        if self.target_url and self.target_url.startswith(("http://", "https://")):
            try:
                await self.actor.page.goto(
                    self.target_url,
                    wait_until="domcontentloaded", timeout=15_000)
                await asyncio.sleep(0.5)
                if self.is_on_target():
                    hijack["recovery"] = "goto_target"
                    self.recoveries += 1
                    self.hijacks.append(hijack)
                    log.info("FIM recovered via goto_target: %s → %s",
                              current, self.current_host())
                    return True
            except Exception as e:
                goto_err = f"{type(e).__name__}: {str(e)[:120]}"
                log.debug("FIM goto_target failed: %s", goto_err)

        hijack["recovery"] = "FAILED"
        # v0.12.168 — record WHY goto_target failed so chef's Flow tab
        # shows "proxy timeout" / "DNS fail" / "cert error" instead of
        # a bare "FAILED".
        if goto_err:
            hijack["goto_error"] = goto_err
        self.recovery_failures += 1
        self.hijacks.append(hijack)
        log.warning(
            "FIM: ALL RECOVERY FAILED — stuck on %s (target was %s). "
            "goto_target error: %s",
            current, self.target_host, goto_err or "(none)")
        return False

    async def _monitor_loop(self) -> None:
        """Background loop — check every ~500 ms."""
        while not self._stop:
            try:
                await asyncio.sleep(0.5)
                await self.verify_and_recover()
            except asyncio.CancelledError:
                break
            except Exception as e:
                log.debug("FIM loop error: %r", e)

    def report(self) -> dict[str, Any]:
        """For debug panel."""
        return {
            "target_host": self.target_host,
            "target_url": self.target_url,
            "session_id": self.session_id,
            "hijacks_total": len(self.hijacks),
            "recoveries": self.recoveries,
            "recovery_failures": self.recovery_failures,
            "hijacks": self.hijacks[-50:],
        }
