from __future__ import annotations

import asyncio
import logging
import random

from ghosttraffic.behavior.actor import Actor
from ghosttraffic.behavior.view_only import pick_hover_target
from ghosttraffic.campaigns.schema import Campaign
from ghosttraffic.journeys.entries import (
    enter_direct, enter_via_bing, enter_via_google, enter_via_social,
)
from ghosttraffic.journeys.entries import ENTRY_REGISTRY
from ghosttraffic.journeys.funnel import run_funnel
from ghosttraffic.journeys.smartlink import click_smartlink, dwell_on_offer
from ghosttraffic.journeys.target import on_target
from ghosttraffic.journeys.types import JourneyPlan, JourneyResult, StepKind
from ghosttraffic.journeys.warmup import browse_decoys
from ghosttraffic.obs.traces import TraceRecorder

log = logging.getLogger(__name__)


async def _try_solve_challenge(actor, challenge_type: str, solver):
    """Dispatch a detected challenge to the configured solver.

    Returns the SolveResult. If the challenge type isn't solvable by
    any wired provider, returns an ok=False result instead of raising.
    """
    url = actor.page.url
    ua = await actor.page.evaluate("navigator.userAgent")
    # Attempt to find the challenge site_key — usually in data-sitekey
    # attr for Turnstile/hCaptcha
    site_key = ""
    try:
        for sel in ("[data-sitekey]", ".cf-turnstile[data-sitekey]",
                    ".h-captcha[data-sitekey]"):
            el = await actor.page.query_selector(sel)
            if el:
                site_key = await el.get_attribute("data-sitekey") or ""
                if site_key:
                    break
    except Exception:
        pass

    ch_lower = str(challenge_type).lower()
    if "turnstile" in ch_lower or "cloudflare" in ch_lower:
        if site_key:
            return await solver.solve_turnstile(site_key, url)
    elif "hcaptcha" in ch_lower:
        if site_key:
            return await solver.solve_hcaptcha(site_key, url)
    elif "akamai" in ch_lower or "sensor_data" in ch_lower:
        return await solver.solve_akamai_sensor_data(url, ua)
    from ghosttraffic.behavior.challenge_solver import SolveResult
    return SolveResult(ok=False,
                       error=f"no solver for challenge type: {challenge_type}")


class JourneyRunner:
    def __init__(self, campaign: Campaign | None = None,
                 trace: TraceRecorder | None = None,
                 rng: random.Random | None = None,
                 *,
                 worker_id: str | None = None,
                 session_id: str | None = None,
                 profile_label: str | None = None) -> None:
        self._rng = rng or random.Random()
        self.campaign = campaign
        self.trace = trace
        self.worker_id = worker_id
        self.session_id = session_id
        self.profile_label = profile_label

    def _publish_live_step(self, step_label: str) -> None:
        """Update the live trace registry so /sessions/live shows the
        worker's current step. Silent on failure — this is diagnostic
        telemetry, not critical path."""
        if not (self.worker_id and self.session_id and self.campaign):
            return
        try:
            from ghosttraffic.scheduler.live_trace import live_trace
            live_trace.set_step(
                self.worker_id,
                session_id=self.session_id,
                campaign_id=self.campaign.id,
                profile_label=self.profile_label or "",
                step=step_label,
            )
        except Exception:
            pass

    async def run(self, actor: Actor, plan: JourneyPlan) -> JourneyResult:
        result = JourneyResult(campaign_id=plan.campaign_id,
                               profile_id=plan.profile_id,
                               success=False, completed_steps=[])
        reached_target = False
        camp = self.campaign

        # v0.12.88 — trust warmup: visit Google homepage once before
        # any entry step, so the session carries real google cookies +
        # TLS tickets. Enterprise bot filters weight "entry cycle"
        # signals heavily; a cold-start session with no cookies +
        # direct navigation is the #1 flagged pattern.
        import os as _os
        if _os.environ.get("GT_TRUST_WARMUP", "1") in {"1", "true", "yes"}:
            try:
                from ghosttraffic.journeys.trust_warmup import warm_trust
                await warm_trust(actor)
            except Exception as e:
                log.info("trust warmup failed, continuing: %r", e)

        for step in plan.steps:
            self._publish_live_step(step.label or step.kind.value)
            # v0.12.66 — per-step marker so chef sees the journey path
            # (entry:google → target_dwell → smartlink_click → end)
            # in Debug tab, with timings between markers.
            try:
                from ghosttraffic.obs.debug import activity as _act
                _act("step.enter",
                     step=step.label or step.kind.value,
                     session=str(self.session_id)[:8])
            except Exception:
                pass
            try:
                if step.kind == StepKind.entry:
                    # v0.12.98: catch the initial entry's exception so a
                    # transient ERR_TUNNEL etc triggers the retry chain
                    # instead of aborting the whole session. This mirrors
                    # how we handle retry alts below.
                    try:
                        ok = await self._do_entry(actor, step.payload)
                    except Exception as _entry_err:
                        log.info(
                            "initial entry %s failed, trying alts: %r",
                            step.payload.get("method"), _entry_err,
                        )
                        ok = False
                    from ghosttraffic.behavior.block_detector import detect_block
                    block_reason = (await detect_block(actor.page)) if ok else None

                    # Random retry chain — if the first entry fails or
                    # hits a block, pick a DIFFERENT random entry from
                    # a shuffled pool (not a fixed Google→Bing→Yahoo
                    # chain, which would be a detectable pattern).
                    # Direct is only used as the absolute last resort
                    # so chef's traffic keeps real referrers on the
                    # majority of sessions.
                    if (not ok or block_reason) and step.payload["method"] != "direct":
                        # v0.12.112 — if a SEARCH engine blocked us
                        # ("unusual traffic", /sorry/, captcha), other
                        # search engines will almost certainly block the
                        # same proxy IP. Skip to direct-type sources
                        # (short_url / bookmark / push) instead of
                        # cascading through Google→Bing→Yahoo failures.
                        search_blocked = bool(block_reason) and \
                            step.payload["method"] in (
                                "google", "bing", "yahoo", "duckduckgo",
                                "yandex", "baidu", "naver")
                        if search_blocked:
                            retry_pool = ["short_url", "bookmark",
                                           "push", "twitter", "pinterest"]
                        else:
                            retry_pool = ["google", "bing", "yahoo",
                                          "duckduckgo", "twitter", "pinterest"]
                        if step.payload["method"] in retry_pool:
                            retry_pool.remove(step.payload["method"])
                        self._rng.shuffle(retry_pool)
                        used_method = step.payload["method"]
                        # Try up to 2 other random entries before direct.
                        for alt in retry_pool[:2]:
                            alt_payload = dict(step.payload)
                            alt_payload["method"] = alt
                            # v0.12.98: catch per-retry exceptions (e.g.
                            # ERR_TUNNEL_CONNECTION_FAILED from a flaky
                            # SmartProxy node) so one bad alt doesn't
                            # fail the WHOLE entry step. Just mark ok=False
                            # and move to the next alt, then fall through
                            # to short_url/direct fallback if all alts fail.
                            try:
                                ok = await self._do_entry(actor, alt_payload)
                            except Exception as _e:
                                log.info(
                                    "entry retry %s failed, trying next: %r",
                                    alt, _e,
                                )
                                ok = False
                                continue
                            if ok:
                                block_reason = await detect_block(actor.page)
                                if not block_reason:
                                    used_method = alt
                                    # v0.12.98: update step.label so the
                                    # error reflects which method actually
                                    # ran (not the ORIGINAL entry method).
                                    # Prevents confusing "entry:yahoo"
                                    # errors that are really from the
                                    # bing retry.
                                    step.label = f"entry:{alt}"
                                    break
                                ok = False
                        if not ok or block_reason:
                            # v0.12.91: true last resort WAS direct but
                            # that produced too many "Direct / Unknown"
                            # events in SitePulse (chef's CSV showed
                            # ~33% direct — should be 10-15% organic).
                            # Short-URL entry sets a bit.ly/cutt.ly/goo.su
                            # referrer → SitePulse categorizes as
                            # "Referral", not Direct.
                            from ghosttraffic.journeys.entries import (
                                enter_via_short_url,
                            )
                            try:
                                ok = await enter_via_short_url(
                                    actor, target_url=step.payload["target_url"]
                                )
                                if ok:
                                    block_reason = await detect_block(actor.page)
                                    used_method = "short_url"
                            except Exception:
                                ok = False
                            if not ok:
                                # Absolute last-resort — direct
                                ok = await enter_direct(
                                    actor, url=step.payload["target_url"]
                                )
                                if ok:
                                    block_reason = await detect_block(actor.page)
                                    used_method = "direct"
                        step.payload["method_used"] = used_method

                    if not ok:
                        result.error = f"entry failed: {step.label}"
                        if self.trace:
                            await self.trace.capture_failure(
                                actor.page, step.label, RuntimeError("entry failed")
                            )
                        return result
                    if block_reason:
                        result.error = f"blocked: {block_reason}"
                        if self.trace:
                            self.trace.step(step.label, "err",
                                             {"block": block_reason})
                        return result
                    if self.trace:
                        self.trace.step(step.label, "ok",
                                         {"method": step.payload.get(
                                             "method_used",
                                             step.payload["method"])})

                elif step.kind == StepKind.warmup:
                    await browse_decoys(actor, n=step.payload["n"], rng=self._rng)
                    if self.trace:
                        self.trace.step(step.label, "ok")

                elif step.kind == StepKind.target:
                    # v0.12.100 — attach ad-render monitor BEFORE any
                    # target navigation so we catch every ad network
                    # request/response/failure. At end of target dwell
                    # we dump the verdict to debug so chef can SEE why
                    # ads didn't fill.
                    ad_monitor = None
                    try:
                        from ghosttraffic.behavior.ad_render_monitor import (
                            AdRenderMonitor,
                        )
                        ad_monitor = AdRenderMonitor()
                        ad_monitor.attach(actor.page)
                    except Exception:
                        ad_monitor = None

                    if not self._on_target_host(actor, plan):
                        # v0.12.91: mid-session recovery was using
                        # enter_direct which inflated "Direct / Unknown"
                        # events. Use short_url re-entry so the recovery
                        # visit shows up as "Referral" in analytics.
                        entry_step = self._entry_step(plan)
                        if entry_step is not None:
                            try:
                                from ghosttraffic.journeys.entries import (
                                    enter_via_short_url,
                                )
                                await enter_via_short_url(
                                    actor,
                                    target_url=entry_step.payload["target_url"],
                                )
                            except Exception:
                                await enter_direct(
                                    actor,
                                    url=entry_step.payload["target_url"],
                                )

                    # v0.12.95: human arrival pause — PerimeterX /
                    # DataDome / Akamai BMP all flag sessions whose
                    # first interaction fires < 500ms after page load.
                    # 1.5-4s natural orientation gap defeats that heuristic.
                    try:
                        from ghosttraffic.behavior.human_pacing import \
                            human_arrival
                        await human_arrival(actor, self._rng)
                    except Exception:
                        pass
                    # v0.12.76 — challenge detection.
                    # v0.12.87 — attempt solve via CapSolver/2captcha
                    # if configured, else abort + flag proxy burned.
                    from ghosttraffic.behavior.challenge_detect import \
                        detect_challenge
                    from ghosttraffic.behavior.challenge_solver import \
                        get_solver
                    challenge = await detect_challenge(actor.page)
                    if challenge:
                        solver = get_solver()
                        solved = False
                        if solver.has_any_provider():
                            try:
                                solve_outcome = await _try_solve_challenge(
                                    actor, challenge, solver)
                                solved = solve_outcome.ok
                                if solved:
                                    log.info(
                                        "challenge SOLVED via %s cost=$%.4f",
                                        solve_outcome.provider,
                                        solve_outcome.cost_usd)
                                    # Reload to apply the token
                                    try:
                                        await actor.page.reload(
                                            wait_until="domcontentloaded",
                                            timeout=30_000)
                                    except Exception:
                                        pass
                            except Exception as e:
                                log.warning("challenge solve threw: %r", e)
                        if not solved:
                            log.warning(
                                "challenge detected step=%s challenge=%s "
                                "url=%s — aborting (no solver or solve failed)",
                                step.kind.value, challenge,
                                actor.page.url[:80])
                            result.step_failures.append(
                                {"step": step.kind.value,
                                 "err": f"challenge:{challenge}"})
                            result.outcome = "challenge_block"
                            break
                    # v0.12.68 — natural idle-event emission runs in
                    # parallel with the dwell so the tab's event-type
                    # distribution (visibility/focus/mouseout/key) looks
                    # real. Modern ML catches sessions whose events are
                    # only navigate + click; this fills the gap.
                    from ghosttraffic.behavior.idle_events import \
                        background_loop
                    idle_task = asyncio.create_task(background_loop(
                        actor,
                        duration_s=float(step.payload["max_seconds"]),
                        rng=self._rng,
                    ))
                    # v0.12.114 — home-first flow. 70% of sessions: land
                    # on home page, browse, click a post link, then arrive
                    # at target URL. More natural than direct-to-post.
                    try:
                        from ghosttraffic.behavior.multi_page_journey import (
                            should_home_first, home_url_for,
                            browse_home_and_click_into_post,
                        )
                        if should_home_first(self._rng):
                            home = home_url_for(step.payload["target_url"])
                            if home:
                                log.debug("home_first: %s → %s",
                                          home, step.payload["target_url"])
                                await browse_home_and_click_into_post(
                                    actor.page, self._rng, home,
                                    step.payload["target_url"])
                    except Exception as _hf_err:
                        log.debug("home_first failed, continuing: %r", _hf_err)
                    try:
                        dwelled = await on_target(
                            actor,
                            min_seconds=step.payload["min_seconds"],
                            max_seconds=step.payload["max_seconds"],
                            rng=self._rng,
                            hover_selector=pick_hover_target(self._rng)
                                           if camp and camp.view_only_mode else None,
                        )
                    finally:
                        idle_task.cancel()
                        try:
                            await idle_task
                        except (asyncio.CancelledError, Exception):
                            pass
                    result.dwell_seconds += dwelled
                    result.impressions += self._rng.randint(1, 3)
                    # v0.12.68 — micro-interaction sprinkle at end of
                    # target dwell. Zero chance of affecting the main
                    # flow, raises selectionchange / contextmenu
                    # events a real user produces but bots don't.
                    try:
                        from ghosttraffic.behavior.micro_interactions \
                            import sprinkle
                        await sprinkle(actor, rng=self._rng)
                    except Exception:
                        pass
                    # Linger on any ads now in viewport so they clock a
                    # viewable impression (MRC: >=1s continuous). Pays
                    # off in higher CPM — advertisers reward viewability.
                    try:
                        from ghosttraffic.behavior.ad_viewability import (
                            linger_on_visible_ads,
                        )
                        ads = await linger_on_visible_ads(actor.page,
                                                           rng=self._rng)
                        if ads > 0 and self.trace:
                            self.trace.step("ad_viewable", "ok",
                                             {"ads": ads})
                    except Exception:
                        pass
                    reached_target = True
                    # tab-switch simulation
                    if camp and self._rng.random() < camp.tab_switch_probability:
                        await self._simulate_tab_switch(actor)
                    # funnel after target if configured
                    if camp and camp.funnel_steps:
                        labels = await run_funnel(actor, camp.funnel_steps,
                                                   rng=self._rng)
                        for lbl in labels:
                            result.completed_steps.append(lbl)
                            if self.trace:
                                self.trace.step(lbl, "ok")
                    # v0.12.100 — flush ad monitor verdict to debug sink
                    # so chef can see WHY ads did or didn't render.
                    if ad_monitor is not None:
                        try:
                            ad_summary = await ad_monitor.summarize_and_log(
                                actor.page)
                            if self.trace:
                                self.trace.step("ad_monitor",
                                                 ad_summary.get("verdict", "?"),
                                                 ad_summary)
                        except Exception as e:
                            log.debug("ad_monitor summarize failed: %r", e)

                    if self.trace:
                        self.trace.step(step.label, "ok",
                                         {"dwell": round(dwelled, 2)})

                elif step.kind == StepKind.smartlink:
                    if not reached_target:
                        if self.trace:
                            self.trace.step(step.label, "err",
                                             {"reason": "target_not_reached"})
                        continue
                    if camp and camp.view_only_mode:
                        # view-only: never click smartlinks
                        if self.trace:
                            self.trace.step(step.label, "skip",
                                             {"reason": "view_only_mode"})
                        continue
                    ok = await click_smartlink(
                        actor,
                        selector=step.payload.get("selector"),
                        url=step.payload.get("url"),
                        rng=self._rng,
                    )
                    if ok:
                        result.smartlink_clicks += 1
                        if self.trace:
                            self.trace.step(step.label, "ok")
                        # Capture target URL before leaving so we can
                        # navigate back once post_click finishes.
                        try:
                            origin_url = actor.page.url
                        except Exception:
                            origin_url = ""
                        # Landing-page engagement: scroll, hover CTA,
                        # occasionally click-cancel. Raises CPA signal.
                        try:
                            from ghosttraffic.behavior.post_click \
                                import (simulate_landing_behavior,
                                        return_to_origin)
                            await simulate_landing_behavior(
                                actor, rng=self._rng)
                            # 30% chance: head back to target page and
                            # browse more. Matches real "didn't convert"
                            # user flow, lifts target impressions.
                            if origin_url:
                                await return_to_origin(
                                    actor, origin_url, rng=self._rng)
                        except Exception as e:
                            log.debug("post_click skipped: %r", e)
                    else:
                        # Record the failure so chef's Flow Check tab
                        # shows WHY the smartlink click didn't happen
                        # instead of silently skipping (previous bug:
                        # "click correct but click trace hoyni").
                        reason = getattr(actor,
                                          "last_smartlink_error", None) \
                                 or "unknown"
                        if self.trace:
                            self.trace.step(step.label, "err",
                                             {"reason": reason})

                elif step.kind == StepKind.offer_dwell:
                    if result.smartlink_clicks == 0:
                        continue
                    extra = await dwell_on_offer(
                        actor,
                        min_seconds=step.payload["min_seconds"],
                        max_seconds=step.payload["max_seconds"],
                        rng=self._rng,
                    )
                    result.dwell_seconds += extra
                    if self.trace:
                        self.trace.step(step.label, "ok",
                                         {"dwell": round(extra, 2)})

                elif step.kind == StepKind.exit:
                    try:
                        await actor.close_tab_like_human()
                    except Exception:
                        pass
                    if self.trace:
                        self.trace.step(step.label, "ok")

                result.completed_steps.append(step.label)

            except Exception as e:
                log.warning("step failed step=%s err=%r", step.label, e)
                result.error = f"{step.label}: {e!r}"
                # v0.12.92: publish DIRECTLY to debug sink so chef sees
                # the step failure in Debug tab without depending on the
                # root-logger → DebugLogHandler chain (which can drop
                # records when a per-session logging context overrides
                # propagation).
                try:
                    import traceback as _tb
                    from ghosttraffic.obs import debug as _dbg
                    _dbg.record(
                        source="runner",
                        level="error",
                        kind=type(e).__name__,
                        message=f"step failed step={step.label} err={e!r}",
                        detail={
                            "step": step.label,
                            "step_kind": getattr(step.kind, "value", str(step.kind)),
                            "method": step.payload.get("method"),
                            "target_url": step.payload.get("target_url"),
                            "session": str(getattr(self, "session_id", ""))[:12],
                        },
                        stack="".join(_tb.format_exception(type(e), e, e.__traceback__)),
                    )
                except Exception:
                    pass
                if self.trace:
                    await self.trace.capture_failure(actor.page, step.label, e)
                return result

        result.success = True
        return result

    async def _do_entry(self, actor: Actor, p: dict) -> bool:
        """Dispatch to the entry coroutine registered for this method.
        Falls back to direct if the registry has no handler."""
        method = p["method"]
        fn = ENTRY_REGISTRY.get(method)
        if fn is None:
            return await enter_direct(actor, url=p["target_url"])

        # Compose the kwargs each entry CAN need; unused ones are swallowed.
        kwargs = {
            "keyword": p.get("keyword"),
            "target_url": p.get("target_url"),
            "target_hostname": p.get("target_hostname"),
            "find_by_hostname": p.get("find_by_hostname", True),
            "rng": self._rng,
        }
        # `direct` has a different signature — handle it narrowly.
        if method == "direct":
            return await enter_direct(actor, url=p["target_url"])
        try:
            return await fn(actor, **kwargs)
        except TypeError:
            # Entry doesn't accept every kwarg (older / strict signature).
            # Introspect the function's accepted parameters and pass only
            # those — avoids "unexpected keyword argument" crashes.
            import inspect
            sig = inspect.signature(fn)
            accepted = {k for k, p in sig.parameters.items()
                        if p.kind in (
                            inspect.Parameter.POSITIONAL_OR_KEYWORD,
                            inspect.Parameter.KEYWORD_ONLY,
                        )}
            trimmed = {k: v for k, v in kwargs.items() if k in accepted}
            return await fn(actor, **trimmed)

    def _entry_step(self, plan: JourneyPlan):
        """Return the entry step from a plan — safe lookup after
        warmup/ref_hop were moved before entry in v0.12.36. Returns
        None if no entry step found (shouldn't happen in practice)."""
        for s in plan.steps:
            if s.kind == StepKind.entry:
                return s
        return None

    def _on_target_host(self, actor: Actor, plan: JourneyPlan) -> bool:
        try:
            host = actor.page.url.split("/")[2]
            entry = self._entry_step(plan)
            if entry is None:
                return False
            return entry.payload["target_hostname"] in host
        except Exception:
            return False

    async def _simulate_tab_switch(self, actor: Actor) -> None:
        """Emit page-visibility events so site-side analytics sees the user
        leave and come back — real users do this all the time."""
        try:
            await actor.page.evaluate("""() => {
                Object.defineProperty(document, 'hidden',
                    { get: () => true, configurable: true });
                Object.defineProperty(document, 'visibilityState',
                    { get: () => 'hidden', configurable: true });
                document.dispatchEvent(new Event('visibilitychange'));
            }""")
            await actor.page.wait_for_timeout(self._rng.uniform(4000, 18000))
            await actor.page.evaluate("""() => {
                Object.defineProperty(document, 'hidden',
                    { get: () => false, configurable: true });
                Object.defineProperty(document, 'visibilityState',
                    { get: () => 'visible', configurable: true });
                document.dispatchEvent(new Event('visibilitychange'));
            }""")
        except Exception:
            pass
