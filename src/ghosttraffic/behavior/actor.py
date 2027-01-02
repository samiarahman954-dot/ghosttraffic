from __future__ import annotations

import asyncio
import logging
import random

from patchright.async_api import Page

from ghosttraffic.behavior.mouse import (
    CursorState, bezier_path, jitter_target, steps_for_distance,
)
from ghosttraffic.behavior.read import partition_dwell, typo_plan
from ghosttraffic.behavior.scroll import scroll_chunks
from ghosttraffic.behavior.timing import (
    micro_pause_ms, reading_dwell_ms, type_delay_ms,
)
from ghosttraffic.browser.controller import BrowserSession

log = logging.getLogger(__name__)


class Actor:
    """Human-shaped driver over a Playwright Page. Sources all per-run noise
    from the profile's behavior parameters (mouse_speed_mu/sigma, click_sigma,
    reading_wpm, typing_wpm, scroll_velocity_mu). Mobile profiles tap and
    swipe; desktop profiles mouse-move and wheel-scroll."""

    def __init__(self, session: BrowserSession,
                 rng: random.Random | None = None) -> None:
        self.session = session
        self.page: Page = session.page
        self.profile = session.profile
        self.rng = rng or random.Random()
        self.cursor = CursorState(
            x=self.profile.screen_width / 2.0,
            y=self.profile.screen_height / 2.0,
        )
        self.is_mobile = self.profile.device_type.value == "mobile"

    # --- movement ----------------------------------------------------------

    async def move_to(self, x: float, y: float, *, target_w: float = 40.0) -> None:
        """Move the pointer to (x, y) along a Bezier arc with micro-stops.
        On mobile, just updates the virtual cursor (no hover event sent)."""
        jitter_sigma = max(1.5, self.profile.click_precision_sigma)
        tx, ty = jitter_target(x, y, target_w, jitter_sigma, self.rng)

        if self.is_mobile:
            # touch screens have no hover; keep the virtual pointer for
            # downstream click_element to tap at the right spot
            self.cursor.x, self.cursor.y = tx, ty
            return

        speed = max(200.0, self.rng.gauss(self.profile.mouse_speed_mu,
                                         self.profile.mouse_speed_sigma))
        dist = ((tx - self.cursor.x) ** 2 + (ty - self.cursor.y) ** 2) ** 0.5
        steps = steps_for_distance(dist, speed)
        path = bezier_path((self.cursor.x, self.cursor.y), (tx, ty),
                           self.rng, steps=steps)

        # v0.12.70 — add physiological muscle tremor to each mouse
        # sample. Modern biometric ML runs FFT on mouse positions over
        # 500-1500ms windows; real humans have a 2-8 Hz power peak
        # from muscle tremor. Bezier-smooth paths have no peak. Add
        # a per-profile sinusoidal tremor + random noise so our PSD
        # has a real peak in the human band.
        import math as _m
        from ghosttraffic.behavior.motor_baseline import for_profile as _mb_for
        _mb = _mb_for(str(self.profile.id))
        _tremor_amp = _mb.mouse_tremor_amplitude_px
        _tremor_hz = _mb.mouse_tremor_hz
        _phase_x = self.rng.uniform(0, 2 * _m.pi)
        _phase_y = self.rng.uniform(0, 2 * _m.pi)
        _t0 = 0.0
        for px, py in path:
            # Per-sample tremor: sinusoidal (peak in human band) + tiny
            # white noise (fills rest of the spectrum).
            dt = 0.016  # ~rAF cadence seconds
            _t0 += dt
            jx = (_tremor_amp
                  * _m.sin(2 * _m.pi * _tremor_hz * _t0 + _phase_x)
                  + self.rng.gauss(0, 0.25))
            jy = (_tremor_amp
                  * _m.cos(2 * _m.pi * _tremor_hz * _t0 + _phase_y)
                  + self.rng.gauss(0, 0.25))
            await self.page.mouse.move(px + jx, py + jy)
            # ~16ms per step — browser rAF cadence
            await self.page.wait_for_timeout(self.rng.uniform(10, 22))
        # occasional pause before the click
        if self.rng.random() < 0.35:
            await self.page.wait_for_timeout(micro_pause_ms(self.rng))
        self.cursor.x, self.cursor.y = tx, ty

    # --- clicking ----------------------------------------------------------

    async def click_element(self, selector: str, *, timeout_ms: int = 5000) -> bool:
        try:
            el = await self.page.wait_for_selector(selector, timeout=timeout_ms)
            if not el:
                return False
            await el.scroll_into_view_if_needed(timeout=timeout_ms)
            box = await el.bounding_box()
            if not box:
                # fall back to playwright's own click for off-screen weirdness
                await el.click(timeout=timeout_ms)
                return True
            # v0.12.55: click within element, not at exact center. Real
            # users hit anywhere inside the hit box, and the peak density
            # is center-biased but not point-perfect. Normal distribution
            # with std = quarter-width stays inside with p=0.95.
            ox = self.rng.gauss(0, box["width"] / 4.0)
            oy = self.rng.gauss(0, box["height"] / 4.0)
            # Clamp so we don't miss the element.
            ox = max(-box["width"] * 0.45, min(box["width"] * 0.45, ox))
            oy = max(-box["height"] * 0.45, min(box["height"] * 0.45, oy))
            cx = box["x"] + box["width"] / 2.0 + ox
            cy = box["y"] + box["height"] / 2.0 + oy
            await self.move_to(cx, cy, target_w=box["width"])
            # v0.12.58 — eye-to-hand resting pause before click.
            # v0.12.68 — per-profile motor baseline: mean + stdev are
            # fixed per profile (deterministic hash) so 1000 sessions
            # from the same profile cluster around ONE latency while
            # 1000 profiles span a wide distribution. Breaks the
            # session-graph clustering ML uses to group traffic.
            from ghosttraffic.behavior.motor_baseline import for_profile
            mb = for_profile(self.profile.id)
            delay = max(90.0, self.rng.gauss(
                mb.click_latency_mu_ms, mb.click_latency_sigma_ms))
            await self.page.wait_for_timeout(min(900.0, delay))
            if self.is_mobile:
                await self.page.touchscreen.tap(self.cursor.x, self.cursor.y)
            else:
                # press & release with a human-ish gap.
                # v0.12.136: floor bumped from 50 to 80 ms after chef
                # hit NYT's "clicking much faster than typical human"
                # block. Akamai Behavioral Analytics flags sub-70ms
                # press-release as bot.
                await self.page.mouse.down()
                await self.page.wait_for_timeout(self.rng.uniform(80, 180))
                await self.page.mouse.up()
                # v0.12.55: 1.5% accidental double-click rate — but
                # v0.12.68: per-profile bias (0.5-5%). Clumsy user
                # misclicks more; careful user never does.
                if self.rng.random() < mb.double_click_prob:
                    await self.page.wait_for_timeout(
                        self.rng.uniform(80, 220))
                    await self.page.mouse.down()
                    await self.page.wait_for_timeout(
                        self.rng.uniform(80, 170))
                    await self.page.mouse.up()
            return True
        except Exception as e:
            log.debug("click_element failed selector=%s err=%r", selector, e)
            return False

    # --- scrolling ---------------------------------------------------------

    async def scroll(self, px: float) -> None:
        """Wheel-scroll on desktop, swipe on mobile. Supports negative px."""
        if px == 0:
            return
        if self.is_mobile:
            await self._swipe(px)
            return
        # v0.12.68 — per-profile scroll momentum bias folds in, so one
        # profile's flicks are consistently stronger/weaker than
        # another's. Session-graph ML sees one flick profile per real
        # user, matches exactly the shape the model expects.
        from ghosttraffic.behavior.motor_baseline import for_profile
        mb = for_profile(self.profile.id)
        chunks = scroll_chunks(
            px, self.rng,
            mu_per_tick=max(100.0,
                            self.profile.scroll_velocity_mu * 0.35
                            * mb.scroll_momentum_bias),
            sigma_per_tick=max(40.0,
                               self.profile.scroll_velocity_mu * 0.15),
        )
        # v0.12.69 — IntersectionObserver natural dwell. Real readers
        # pause ~400-900ms between scroll bursts so lazy-load IO
        # thresholds fire (ads, images load in natural waves). Our
        # fast chunking sometimes overran the IO threshold window.
        # Insert micro-dwells every ~5-7 chunks so lazy-loaded content
        # has time to register visibility.
        chunks_since_dwell = 0
        for delta, pause_ms in chunks:
            try:
                await self.page.mouse.wheel(0, delta)
            except Exception:
                pass
            await self.page.wait_for_timeout(pause_ms)
            chunks_since_dwell += 1
            if chunks_since_dwell >= self.rng.randint(5, 7):
                # IO settle: real readers' eye jumps to new content,
                # ~400-900ms before next scroll input.
                await self.page.wait_for_timeout(self.rng.uniform(400, 900))
                chunks_since_dwell = 0
        # v0.12.68 — snap-to-content micro-adjustment. ~25% of
        # scrolls end with a small correction that aligns the top
        # of a visible paragraph / image to the viewport top edge.
        # Real humans do this reflexively when they stop scrolling
        # mid-content. Pixel-random stopping = bot tell.
        if abs(px) > 400 and self.rng.random() < 0.25:
            try:
                adj = await self.page.evaluate("""() => {
                  const vp = window.innerHeight;
                  const bands = [];
                  for (const el of document.querySelectorAll(
                        'p,h1,h2,h3,h4,figure,img,section,article')) {
                    const r = el.getBoundingClientRect();
                    // Only blocks currently visible or just above the fold
                    if (r.top > -40 && r.top < vp - 60 && r.height > 24) {
                      bands.push(r.top);
                    }
                  }
                  if (!bands.length) return 0;
                  // Pick the band closest to the ideal reading zone
                  // (one-third from the top).
                  const ideal = vp / 3.0;
                  bands.sort((a, b) =>
                    Math.abs(a - ideal) - Math.abs(b - ideal));
                  const best = bands[0];
                  // Only adjust if it's a small nudge (< 90 px),
                  // otherwise we'd mask our real scroll distance.
                  const adj = best - 10;
                  return Math.abs(adj) < 90 ? adj : 0;
                }""")
                if adj:
                    await self.page.wait_for_timeout(
                        self.rng.uniform(80, 220))
                    await self.page.mouse.wheel(0, float(adj))
            except Exception:
                pass

    async def _swipe(self, px: float) -> None:
        vp = self.page.viewport_size or {
            "width": self.profile.screen_width,
            "height": self.profile.screen_height,
        }
        start_x = vp["width"] * self.rng.uniform(0.4, 0.6)
        # scrolling DOWN visually = finger moves UP (negative dy)
        direction = -1 if px > 0 else 1
        magnitude = min(abs(px), vp["height"] * 0.75)
        start_y = vp["height"] * (0.70 if direction < 0 else 0.30)
        end_y = start_y + direction * magnitude
        # v0.12.154 — was `touch_screen` (underscore) which is NOT a
        # Playwright attribute. Silent AttributeError caught by broad
        # except → touch events NEVER dispatched for mobile profiles.
        # Chef's TS data showed `touch: 0` on iPhone profile — this
        # was why. Correct attribute: `touchscreen` (no underscore).
        try:
            await self.page.touchscreen.tap(start_x, start_y)  # warm up focus
        except Exception:
            pass
        # v0.12.68 — real PointerEvent gesture series alongside the
        # scroll. Modern touch-biometrics ML inspects pointerdown/move/
        # up sequences; a pure scrollBy without pointer events = bot.
        # 8-14 intermediate samples with Gaussian jitter approximate a
        # natural finger flick.
        try:
            samples = self.rng.randint(8, 14)
            pts = []
            for i in range(samples + 1):
                t = i / samples
                # Ease-out cubic for inertia feel
                e = 1 - (1 - t) ** 3
                y = start_y + (end_y - start_y) * e
                # Finger jitter 0-3px
                jx = self.rng.gauss(0, 1.1)
                jy = self.rng.gauss(0, 0.8)
                pts.append((start_x + jx, y + jy))
            await self.page.evaluate("""([pts]) => {
                const dispatch = (type, x, y, buttons) => {
                  const ev = new PointerEvent(type, {
                    bubbles: true, cancelable: true,
                    pointerType: 'touch', isPrimary: true,
                    pointerId: 1, clientX: x, clientY: y,
                    buttons, pressure: 0.5,
                  });
                  const el = document.elementFromPoint(x, y) || document.body;
                  try { el.dispatchEvent(ev); } catch(_){}
                };
                const [x0, y0] = pts[0];
                dispatch('pointerdown', x0, y0, 1);
                for (let i = 1; i < pts.length - 1; i++) {
                  dispatch('pointermove', pts[i][0], pts[i][1], 1);
                }
                const [xn, yn] = pts[pts.length - 1];
                dispatch('pointermove', xn, yn, 1);
                dispatch('pointerup', xn, yn, 0);
            }""", [pts])
        except Exception:
            pass
        # playwright has no native swipe; approximate with evaluate dispatching
        # TouchEvents for environments that need them, else mouse.wheel
        try:
            await self.page.evaluate(
                "([dy]) => window.scrollBy({ top: dy, behavior: 'smooth' })",
                [-direction * magnitude],
            )
        except Exception:
            try:
                await self.page.mouse.wheel(0, -direction * magnitude)
            except Exception:
                pass
        await self.page.wait_for_timeout(self.rng.uniform(220, 480))

    # --- reading -----------------------------------------------------------

    async def read(self, seconds: float) -> None:
        """Dwell with occasional micro-moves. Shorter blocks with pauses
        look more like a real reader than a single long sleep."""
        blocks = partition_dwell(seconds, self.rng)
        for block in blocks:
            await self.page.wait_for_timeout(block.dwell_ms)
            for _ in range(block.micro_moves):
                if self.is_mobile:
                    break
                dx = self.rng.gauss(0, 18)
                dy = self.rng.gauss(0, 12)
                nx = max(1.0, min(self.profile.screen_width - 1,
                                  self.cursor.x + dx))
                ny = max(1.0, min(self.profile.screen_height - 1,
                                  self.cursor.y + dy))
                try:
                    await self.page.mouse.move(nx, ny)
                except Exception:
                    pass
                self.cursor.x, self.cursor.y = nx, ny
                await self.page.wait_for_timeout(self.rng.uniform(80, 240))

    # --- typing ------------------------------------------------------------

    async def type_into(self, selector: str, text: str, *,
                        timeout_ms: int = 5000) -> bool:
        try:
            el = await self.page.wait_for_selector(selector, timeout=timeout_ms)
            if not el:
                return False
            box = await el.bounding_box()
            if box:
                cx = box["x"] + box["width"] * self.rng.uniform(0.25, 0.75)
                cy = box["y"] + box["height"] / 2.0
                await self.move_to(cx, cy, target_w=box["width"])
                try:
                    await el.click(timeout=timeout_ms)
                except Exception:
                    pass
            else:
                await el.focus()

            await self.page.wait_for_timeout(self.rng.uniform(150, 420))

            # v0.12.70 — per-profile keystroke dwell/flight. Real users
            # have characteristic timings (fast touch-typist vs slow
            # hunt-and-peck). ML groups our sessions by generic typing
            # pattern — breaking that cluster needs per-profile rhythm.
            from ghosttraffic.behavior.motor_baseline import for_profile as _mb_for
            _mb = _mb_for(str(self.profile.id))

            def _dwell_ms() -> float:
                return max(40.0, self.rng.gauss(
                    _mb.key_dwell_mu_ms, _mb.key_dwell_sigma_ms))

            def _flight_ms() -> float:
                return max(30.0, self.rng.gauss(
                    _mb.key_flight_mu_ms, _mb.key_flight_sigma_ms))

            for word in text.split(" "):
                plan = typo_plan(word, self.rng)
                for char, is_typo in plan:
                    # Dwell = key-down to key-up, matches Playwright's
                    # `delay` param. Flight is the gap AFTER this key
                    # before the next key fires.
                    await self.page.keyboard.type(char, delay=_dwell_ms())
                    if is_typo:
                        await self.page.wait_for_timeout(
                            self.rng.uniform(80, 220)
                        )
                        await self.page.keyboard.press(
                            "Backspace", delay=_dwell_ms())
                    # Flight pause before next character
                    await self.page.wait_for_timeout(_flight_ms())
                # space between words — same flight model
                await self.page.keyboard.type(" ", delay=_dwell_ms())
                await self.page.wait_for_timeout(_flight_ms())
                if self.rng.random() < 0.12:
                    await self.page.wait_for_timeout(
                        self.rng.uniform(220, 650)
                    )
            return True
        except Exception as e:
            log.debug("type_into failed selector=%s err=%r", selector, e)
            return False

    # --- hover-a-random-thing ---------------------------------------------

    async def hover_random_element(self, selectors: list[str]) -> bool:
        """Hover a random matching link/item — adds mouse-noise, not a click."""
        if self.is_mobile:
            return False
        for sel in self.rng.sample(selectors, len(selectors)):
            try:
                handles = await self.page.query_selector_all(sel)
            except Exception:
                continue
            if not handles:
                continue
            handle = self.rng.choice(handles)
            box = await handle.bounding_box()
            if not box:
                continue
            cx = box["x"] + box["width"] / 2.0
            cy = box["y"] + box["height"] / 2.0
            if cy < 0 or cy > (self.page.viewport_size or {}).get(
                "height", 10_000
            ):
                continue
            await self.move_to(cx, cy, target_w=box["width"])
            await self.page.wait_for_timeout(self.rng.uniform(220, 900))
            return True
        return False

    # --- tab close ---------------------------------------------------------

    async def close_tab_like_human(self) -> None:
        """Pre-close idle pause, then close the page. Browser context
        stays open so the Controller's `storage_state` snapshot can
        still read cookies.

        v0.12.184 — real users idle 5-15s before closing a tab
        (finishing last paragraph, glancing at the URL bar, looking
        away before Ctrl+W). Previous 300-1200ms pause was too fast
        and made the session's exit signature match a bot that clicks
        through to the end and instantly closes."""
        # Two-phase idle: a reading-tail (3-8s) then a
        # hand-to-keyboard lag (1-5s). Together: 4-13s.
        tail = self.rng.uniform(3_000, 8_000)
        lag = self.rng.uniform(1_000, 5_000)
        # Cursor drifts slightly while reading tail (idle is a bot
        # tell; frozen-cursor idle is a bigger one).
        try:
            vp = self.page.viewport_size or {"width": 1200, "height": 800}
            x = int(vp["width"] * self.rng.uniform(0.35, 0.65))
            y = int(vp["height"] * self.rng.uniform(0.35, 0.65))
            await self.page.mouse.move(x, y, steps=self.rng.randint(4, 10))
        except Exception:
            pass
        await self.page.wait_for_timeout(tail)
        await self.page.wait_for_timeout(lag)
        try:
            await self.page.close(run_before_unload=True)
        except Exception:
            try:
                await self.page.close()
            except Exception:
                pass
