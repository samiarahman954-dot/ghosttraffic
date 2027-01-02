from __future__ import annotations

import logging
import os
import random

from ghosttraffic.behavior.actor import Actor
from ghosttraffic.behavior.popup_dismisser import dismiss_popups
from ghosttraffic.behavior.safe_click import safe_background_click

log = logging.getLogger(__name__)


# v0.12.134 — _popunder_click_prob() removed. Chef order: popunder
# click is now guaranteed every session (no probability gate). The
# popunder_click_prob field in quality_mode is kept for the debug
# endpoint but no longer gates behavior.


async def on_target(actor: Actor, *, min_seconds: int, max_seconds: int,
                    rng: random.Random | None = None,
                    hover_selector: str | None = None) -> float:
    rng = rng or random.Random()
    # v0.12.163 — popunder-guard: record target hostname + attach popup
    # listener so nav-push popunders can be detected + recovered from.
    # Chef's bug: publisher's popunder script hijacked actor.page by
    # navigating it to the ad landing; the session then dwelled + scrolled
    # on the ad instead of the publisher, costing every impression +
    # every smartlink click of that session.
    try:
        from ghosttraffic.behavior import popunder_guard
        target_url = actor.page.url or ""
        popunder_guard.attach(actor, target_url)
        # Verify we're on target before starting dwell work. If the
        # page hijacked during entry phase already, swap now.
        await popunder_guard.ensure_on_target(actor, target_url)
    except Exception as e:
        log.debug("popunder_guard attach failed: %r", e)

    # v0.12.172 — FIM removed. popunder_guard (v0.12.163, tab-swap
    # only) handles the real nav-push popunder case cleanly.

    # v0.12.174 — target_redirect_guard: install a route-level
    # abort for cross-host main-frame document navigations. Chef
    # reported: "targated site e land howar sathe sathe redirect
    # hocce" — ad zone firing a bare window.location.href to an
    # ad landing (e.g. qemow.com) REPLACES the current tab, no
    # new popunder tab is created, so popunder_guard's tab-swap
    # can't recover. The route guard kills those requests before
    # the browser commits to them, so the publisher page stays
    # mounted and the full dwell + multi-page flow can continue.
    try:
        from ghosttraffic.behavior import target_redirect_guard
        await target_redirect_guard.install(actor.page, actor.page.url or "")
    except Exception as e:
        log.debug("target_redirect_guard install failed: %r", e)

    # v0.12.109 — Layer 2 variance: session-level behavior tuning.
    # Each session gets its own scroll style, zoom level, misclick rate.
    # Beats Adsterra aggregate pattern detection (bots look too uniform).
    # Safe init: fall back to no-variance if module fails to import/init.
    l2 = None
    try:
        from ghosttraffic.behavior.layer2_variance import Layer2Variance
        l2 = Layer2Variance(rng)
        try:
            await l2.apply_zoom(actor.page)
        except Exception:
            pass
    except Exception as e:
        log.debug("Layer2Variance init failed: %r", e)
    # Honour mode-aware floor/ceiling — the campaign's configured dwell
    # is clamped into the active quality profile's range. In TEST mode
    # this trims a long campaign dwell down for chef speed; in PROD it
    # lifts a short dwell up to the realism floor.
    from ghosttraffic.behavior.quality_mode import quality
    q = quality()
    min_seconds = max(min_seconds, q.target_dwell_min)
    max_seconds = min(max(max_seconds, min_seconds + 1),
                       max(q.target_dwell_max, min_seconds + 1))
    duration_s = rng.uniform(min_seconds, max_seconds)
    vp = actor.page.viewport_size or {"width": 360, "height": 780}
    elapsed = 0.0
    popunder_clicked = False
    # v0.12.154 — popunder_trigger_at moved below (recomputed after
    # first_pause so impressions have time to fire before popunder).

    # v0.12.185 — dismiss any scam popups that loaded with the page
    # BEFORE first_pause, so they can't intercept the initial mouse
    # drift. Chef's Jan 3 screenshot: "Phone Storage is Full — Google
    # Photos" fake notification on cyberanowar.xyz intercepted our
    # safe_click and we hit Confirm instead of the X.
    try:
        await dismiss_popups(actor.page)
    except Exception as e:
        log.debug("popup_dismisser on-land failed: %r", e)

    # v0.12.134 — chef order: minimum 10 seconds on page BEFORE any
    # scroll or click. Humans land → eye adjusts to layout → READ
    # above-the-fold content before touching anything. Previous 3.5-8s
    # was below the real-user threshold. New range 10-16s matches
    # average "first impression" reading (visitor measurement studies
    # show 10-20s before first scroll on content sites).
    first_pause = rng.uniform(10.5, 16.0)
    try:
        # Micro cursor drift during initial read (humans don't freeze
        # the pointer the instant a page loads).
        await actor.page.mouse.move(
            rng.uniform(80, vp["width"] * 0.6),
            rng.uniform(100, vp["height"] * 0.4),
            steps=rng.randint(6, 14),
        )
    except Exception:
        pass
    await actor.page.wait_for_timeout(first_pause * 1000)
    elapsed += first_pause

    # v0.12.154 — ad impressions fire from IntersectionObserver when
    # the ad element is visible for >=1s. Monetag/Adsterra server-side
    # ALSO checks document.visibilityState — hidden tab = impression
    # not counted. Previously popunder clicked at 18-70% of session,
    # opened new tab, stole focus → main tab hidden for 50%+ of
    # session → half the impressions dropped on the floor.
    #
    # New order: scroll + read naturally for first half of session,
    # THEN popunder click so impressions fire with tab visible.
    # Popunder now shifted to 70-90% of session (was 25-70%).
    # v0.12.184 — popunder trigger window VARIES per session. v154
    # always fired at 70-90%, which ML can learn as a pattern ("every
    # session clicks at this exact % of reading time"). Now 3 tiers:
    #   50% sessions → LATE  (70-90%): protects impression count
    #   30% sessions → MID   (50-70%): average engagement click
    #   20% sessions → EARLY (30-50%): distractable user click
    # Weighted toward late so impression revenue still dominates, but
    # the behavioural signature across sessions isn't a single band.
    _tier = rng.random()
    if _tier < 0.50:
        _lo, _hi = 0.70, 0.90     # late majority
    elif _tier < 0.80:
        _lo, _hi = 0.50, 0.70     # mid
    else:
        _lo, _hi = 0.30, 0.50     # early minority
    popunder_trigger_at = max(
        18.0,
        duration_s * rng.uniform(_lo, _hi),
    )

    while elapsed < duration_s:
        # v0.12.118 — scroll amount reduced from 35-90% to 20-55% of
        # viewport. Chef watching the browser reported scrolls looked
        # bot-fast (big one-shot jumps). Smaller bites + longer reads
        # match real reading tempo.
        scroll_amt = rng.uniform(vp["height"] * 0.20, vp["height"] * 0.55)
        # v0.12.118 — pre-scroll micro pause (eye finishes reading
        # line → finger moves to wheel).
        await actor.page.wait_for_timeout(rng.uniform(200, 550))
        await actor.scroll(scroll_amt)
        elapsed += 0.9

        # v0.12.154 — popunder click shifted to LATE session (70-90%).
        # Ads fire impressions during first 70% while tab is still
        # focused. Chef's Dec 31 TS data: visible_seconds=6 meant
        # popunder stole focus almost immediately after load.
        if (not popunder_clicked and popunder_trigger_at > 0
                and elapsed >= popunder_trigger_at):
            try:
                await safe_background_click(actor.page)
            except Exception as e:
                log.debug("safe_background_click failed: %r", e)
            popunder_clicked = True
            # v0.12.163 — if popunder was nav-push style, our
            # actor.page just navigated to the ad landing. Recover
            # by swapping to the publisher tab that window.open()
            # created. Also brings the publisher tab to front so
            # the session continues visibly on target.
            try:
                from ghosttraffic.behavior import popunder_guard
                await actor.page.wait_for_timeout(rng.uniform(1_200, 2_200))
                await popunder_guard.ensure_on_target(actor)
            except Exception as e:
                log.debug("popunder_guard recovery failed: %r", e)

        # v0.12.109 — Layer 2 variance: use session-style reading pause
        # distribution instead of uniform 4-12s. Fall back to uniform
        # when Layer 2 is unavailable (defensive).
        if l2 is not None:
            try:
                read_s = l2.dwell_distribution() + rng.uniform(2.0, 6.0)
            except Exception:
                read_s = rng.uniform(4.0, 12.0)
        else:
            read_s = rng.uniform(4.0, 12.0)
        read_s = min(read_s, duration_s - elapsed)
        if read_s <= 0:
            break
        # v0.12.109 — idle mouse drift during reading pauses. A frozen
        # cursor for 10s+ is a bot tell for ML behavior classifiers.
        if l2 is not None:
            try:
                await l2.idle_mouse_drift(actor.page, read_s)
            except Exception:
                await actor.page.wait_for_timeout(read_s * 1000)
        else:
            await actor.page.wait_for_timeout(read_s * 1000)
        elapsed += read_s

        # v0.12.109 — scrollback rate is session-personal, not a fixed 18%
        scrollback = False
        if l2 is not None:
            try:
                scrollback = l2.should_scroll_back()
            except Exception:
                scrollback = rng.random() < 0.18
        else:
            scrollback = rng.random() < 0.18
        if scrollback:
            await actor.scroll(-rng.uniform(100, 400))
            await actor.page.wait_for_timeout(rng.uniform(1500, 3500))
            elapsed += 2.0

        # v0.12.109 — occasionally simulate a tab switch mid-session.
        # ~8% chance per read cycle. Real users switch tabs; bots don't.
        if l2 is not None and rng.random() < 0.08 and \
                elapsed > duration_s * 0.3:
            try:
                await l2.simulate_tab_switch(actor.page)
                elapsed += 2.0
            except Exception:
                pass

        if rng.random() < 0.25:
            try:
                if hover_selector:
                    # view-only: text-only selector, never interactive
                    await actor.hover_random_element([hover_selector])
                else:
                    await actor.hover_random_element([
                        "article a", "main a", "a[href^='/']",
                    ])
            except Exception:
                pass

        # Idle pause — real users look away, switch tabs, drink water.
        # Mode-aware: production enables these ~30% of loops, test ~15%.
        if rng.random() < q.idle_pause_prob:
            idle_s = min(rng.uniform(15.0, 45.0), duration_s - elapsed)
            if idle_s > 0:
                await actor.page.wait_for_timeout(idle_s * 1000)
                elapsed += idle_s

    # Shopping-intent micro-interactions + multi-page browsing — raise
    # Adsterra's "engaged visitor" + "pages/session" signals, lifts CPM.
    try:
        from ghosttraffic.behavior.intent_sim import (
            simulate_shopping_intent, browse_additional_pages,
        )
        if await simulate_shopping_intent(actor, rng=rng):
            elapsed += 5.0
        extra_pages = await browse_additional_pages(
            actor, pages_min=1, pages_max=3,
            dwell_min_s=20.0, dwell_max_s=60.0, rng=rng)
        if extra_pages:
            # Approximate time spent on extra pages for the session total.
            elapsed += extra_pages * 40.0
    except Exception as e:
        log.debug("intent/multi-page skipped: %r", e)

    # v0.12.97: scroll through every ad slot on the page so each gets
    # >=1s in viewport. Many Adsterra/AdSense/Taboola slots trigger
    # the ACTUAL ad render only when IntersectionObserver confirms
    # >=50% visibility for >=1s. Without this pass chef sees empty
    # "Advertisement" grey boxes — the ad script fired but never
    # rendered because the slot was never in view.
    try:
        from ghosttraffic.behavior.ad_viewability import dwell_on_ads
        # v104: Veloz theme can have up to 9 ad slots on a post
        # (header, in_article ×1-3, after_article, sidebar_top,
        #  sidebar_sticky, anchor, footer, manual). Dwell on every
        # one so each IntersectionObserver with rootMargin=800px fires.
        visited = await dwell_on_ads(actor, max_slots=9,
                                      per_slot_seconds=2.0)
        if visited:
            elapsed += visited * 2.0
            log.debug("ad_viewability: dwelled on %d slots", visited)
    except Exception as e:
        log.debug("ad_viewability skipped: %r", e)

    # v0.12.111 — Multi-page journey. After target page work, visit 1-5
    # internal pages on same domain. Real sites: 1.8 avg pageviews/session.
    # v0.12.146 — upgraded to INFO log so chef sees what's happening in
    # debug panel. Previous `log.debug("skipped: %r")` hid failures.
    try:
        from ghosttraffic.behavior.multi_page_journey import (
            should_visit_internal_page, visit_internal_pages,
        )
        extra_pages = should_visit_internal_page(rng)
        if extra_pages > 0:
            initial_url = actor.page.url
            log.info(
                "multi_page_journey: starting, want=%d pages from %s",
                extra_pages, initial_url,
            )
            visited = await visit_internal_pages(
                actor.page, rng, initial_url, count=extra_pages)
            if visited > 0:
                elapsed += visited * 20.0
                log.info(
                    "multi_page_journey: visited %d/%d extra internal pages",
                    visited, extra_pages,
                )
            else:
                log.warning(
                    "multi_page_journey: ZERO pages visited from %s "
                    "(no internal links found or all navs failed)",
                    initial_url,
                )
    except Exception as e:
        log.warning("multi_page_journey FAILED: %r", e)

    # v0.12.134 — chef order: if the popunder click didn't fire during
    # the main loop (short session, trigger_at never reached, error),
    # force one before exiting. Popunder networks (Adsterra, Monetag)
    # are click-gated by design; a session without a background click
    # = no popunder = zero revenue even with a valid impression.
    # Fires on the body with the same safe_background_click path that
    # the main loop uses — never on an ad element (safe_click filters).
    if not popunder_clicked:
        try:
            # Brief wait so the click isn't right at page close
            await actor.page.wait_for_timeout(rng.uniform(600, 1200))
            await safe_background_click(actor.page)
            popunder_clicked = True
            # v0.12.163 — recover if forced exit popunder was nav-push
            try:
                from ghosttraffic.behavior import popunder_guard
                await actor.page.wait_for_timeout(rng.uniform(1_000, 1_800))
                await popunder_guard.ensure_on_target(actor)
            except Exception as e:
                log.debug("forced-exit popunder_guard failed: %r", e)
        except Exception as e:
            log.debug("forced-exit popunder click failed: %r", e)

    return elapsed
