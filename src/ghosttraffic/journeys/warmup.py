from __future__ import annotations

import logging
import os
import random

from ghosttraffic.behavior.actor import Actor

log = logging.getLogger(__name__)


# v0.12.86: pruned to low-detection sites only. Removed reddit,
# imdb, quora, pinterest, espn — all use Akamai Bot Manager or
# own enterprise detection and routinely block our warmup visits,
# burning the proxy IP for the real campaign.
# v0.12.136 — chef was blocked by NYT (Akamai Bot Manager). Major
# news sites (NYT, CNN, BBC, Guardian, Weather, Wired, TC, Verge,
# ArsTechnica) all run Akamai/HUMAN/Imperva detection stacks that
# share abuse databases with ad-network detection. One Akamai block
# on a SmartProxy residential IP cascades to other Akamai customers.
# Replaced with low-detection, high-traffic alternatives.
DECOY_SITES = (
    # Wikipedia — no bot detection, massive traffic, legitimate visitor pattern
    "https://www.wikipedia.org/",
    "https://en.wikipedia.org/wiki/Special:Random",
    "https://simple.wikipedia.org/wiki/Main_Page",
    # Hacker News — no detection at all
    "https://news.ycombinator.com/",
    # MDN — no detection, dev-reader pattern
    "https://developer.mozilla.org/en-US/",
    # Stack Overflow — mild detection on POSTs only, reads are open
    "https://stackoverflow.com/questions",
    # GitHub — no detection on public pages
    "https://github.com/trending",
    "https://github.com/explore",
    # Dev.to — open, reader-friendly
    "https://dev.to/",
    # Mozilla — foundation-level, no bot detection
    "https://www.mozilla.org/en-US/",
    # Archive.org — open by design
    "https://archive.org/",
    # Project Gutenberg — public domain, no detection
    "https://www.gutenberg.org/",
    # v0.12.138 — removed Reuters/AP/AlJazeera. Chef hit Reuters
    # block ID ef16cad8 "unusual activity from your network" — it
    # also runs Akamai Bot Manager. Rule: NO news sites in warmup,
    # period. Developer/wiki sites only (zero bot detection).
)

# Sites that block Playwright/residential-proxy traffic on sight.
# Never visit these from a warmup — they waste the proxy IP.
BLOCKED_HOSTS = {
    # v86 originals — Akamai/Cloudflare high-barrier
    "etsy.com", "www.etsy.com",
    "amazon.com", "www.amazon.com", "amzn.to",
    "ebay.com", "www.ebay.com",
    "pinterest.com", "www.pinterest.com",
    "quora.com", "www.quora.com",
    "reddit.com", "www.reddit.com",
    "linkedin.com", "www.linkedin.com",
    "imdb.com", "www.imdb.com",
    "booking.com", "www.booking.com",
    "ticketmaster.com", "www.ticketmaster.com",
    "cloudflare.com", "www.cloudflare.com",
    "stubhub.com", "www.stubhub.com",
    # v92 additions — PerimeterX / HUMAN Security protected
    "yelp.com", "www.yelp.com", "m.yelp.com",
    "zillow.com", "www.zillow.com",
    "realtor.com", "www.realtor.com",
    "redfin.com", "www.redfin.com",
    "expedia.com", "www.expedia.com",
    "hotels.com", "www.hotels.com",
    "kayak.com", "www.kayak.com",
    "airbnb.com", "www.airbnb.com",
    "vrbo.com", "www.vrbo.com",
    "indeed.com", "www.indeed.com",
    "glassdoor.com", "www.glassdoor.com",
    "ziprecruiter.com", "www.ziprecruiter.com",
    "monster.com", "www.monster.com",
    "angi.com", "www.angi.com",
    "crunchbase.com", "www.crunchbase.com",
    "target.com", "www.target.com",
    "costco.com", "www.costco.com",
    "walmart.com", "www.walmart.com",
    "bestbuy.com", "www.bestbuy.com",
    "homedepot.com", "www.homedepot.com",
    "lowes.com", "www.lowes.com",
    "poshmark.com", "www.poshmark.com",
    "vinted.com", "www.vinted.com",
    "mercari.com", "www.mercari.com",
    "shein.com", "www.shein.com",
    "temu.com", "www.temu.com",
    # DataDome-protected
    "allocine.fr", "www.allocine.fr",
    "leboncoin.fr", "www.leboncoin.fr",
    "doordash.com", "www.doordash.com",
    "ubereats.com", "www.ubereats.com",
    "grubhub.com", "www.grubhub.com",
    "opentable.com", "www.opentable.com",
    # v0.12.136 — major news sites on Akamai/HUMAN/Imperva.
    # Chef was blocked by NYT; adding all equivalent-risk sites.
    # One Akamai block cascades to other Akamai customers (shared
    # abuse DB), so these must NEVER be visited from a warmup.
    "nytimes.com", "www.nytimes.com",
    "cnn.com", "www.cnn.com", "edition.cnn.com",
    "bbc.com", "www.bbc.com", "bbc.co.uk", "www.bbc.co.uk",
    "theguardian.com", "www.theguardian.com",
    "weather.com", "www.weather.com",
    "wired.com", "www.wired.com",
    "techcrunch.com", "www.techcrunch.com",
    "arstechnica.com", "www.arstechnica.com",
    "theverge.com", "www.theverge.com",
    "washingtonpost.com", "www.washingtonpost.com",
    "bloomberg.com", "www.bloomberg.com",
    "wsj.com", "www.wsj.com",
    "ft.com", "www.ft.com",
    "forbes.com", "www.forbes.com",
    "businessinsider.com", "www.businessinsider.com",
    "cnbc.com", "www.cnbc.com",
    "foxnews.com", "www.foxnews.com",
    "nypost.com", "www.nypost.com",
    "usatoday.com", "www.usatoday.com",
    "latimes.com", "www.latimes.com",
    "chicagotribune.com", "www.chicagotribune.com",
    "theatlantic.com", "www.theatlantic.com",
    "newyorker.com", "www.newyorker.com",
    # v0.12.138 — Reuters block hit on chef's own IP. All wire-service
    # news is Akamai or similar enterprise detection.
    "reuters.com", "www.reuters.com",
    "apnews.com", "www.apnews.com",
    "aljazeera.com", "www.aljazeera.com",
    "aljazeera.net", "www.aljazeera.net",
    "afp.com", "www.afp.com",
    "upi.com", "www.upi.com",
    # More news / content sites on Akamai / HUMAN / Imperva that we
    # should never touch from warmup
    "economist.com", "www.economist.com",
    "politico.com", "www.politico.com",
    "axios.com", "www.axios.com",
    "slate.com", "www.slate.com",
    "vox.com", "www.vox.com",
    "huffpost.com", "www.huffpost.com",
    "buzzfeednews.com", "www.buzzfeednews.com",
    "npr.org", "www.npr.org",
    "pbs.org", "www.pbs.org",
    "time.com", "www.time.com",
    "newsweek.com", "www.newsweek.com",
    "fortune.com", "www.fortune.com",
    "thehill.com", "www.thehill.com",
}


def _is_blocked(url: str) -> bool:
    try:
        from urllib.parse import urlparse
        host = urlparse(url).netloc.lower()
        if host.startswith("www."):
            host = host
        return host in BLOCKED_HOSTS
    except Exception:
        return False


def _direct_mode() -> bool:
    return os.environ.get("GT_DIRECT_MODE", "") in {"1", "true", "yes"}


async def browse_decoys(actor: Actor, *, n: int,
                        rng: random.Random | None = None,
                        fixed_url: str | None = None) -> int:
    rng = rng or random.Random()

    # Explicit opt-out only. Direct mode no longer disables warmup — we
    # still want realistic entry patterns; we just tighten the dwell
    # time (below) so a fresh chef isn't watching Pinterest for 3 min.
    skip = os.environ.get("GT_WARMUP_SKIP", "").strip() in {"1", "true", "yes"}
    if skip and not fixed_url:
        log.info("warmup skipped (GT_WARMUP_SKIP=1)")
        return 0

    done = 0
    if fixed_url:
        urls = [fixed_url]
    else:
        pool = list(actor.profile.preferred_sites) or []
        pool = [u if u.startswith("http") else f"https://{u}/" for u in pool]
        pool.extend(DECOY_SITES)
        # v0.12.86: drop any URL on the blocked-host list so one old
        # profile with etsy.com in preferred_sites doesn't burn a
        # proxy IP on first warmup.
        pool = [u for u in pool if not _is_blocked(u)]
        if not pool:
            pool = list(DECOY_SITES)  # always have fallback
        urls = rng.sample(pool, k=min(n, len(pool)))

    # Dwell time per site. v0.12.183 — separated by mode:
    #   HOP (fixed_url from referrer chain): 5-20s — real intermediate
    #     referrer dwell (Pinterest pin, Reddit thread: user reads a
    #     few seconds, clicks through)
    #   WARMUP (decoy browsing, no fixed_url): 30-60s — cookie bank /
    #     history build needs longer presence for tracking cookies to
    #     initialize
    from ghosttraffic.behavior.quality_mode import quality
    q = quality()
    if fixed_url:
        dwell_min = q.hop_dwell_min
        dwell_max = q.hop_dwell_max
    else:
        dwell_min = q.warmup_dwell_min
        dwell_max = q.warmup_dwell_max

    for url in urls:
        try:
            await actor.page.goto(url, wait_until="domcontentloaded",
                                   timeout=15_000)
        except Exception as e:
            log.info("warmup: skipping %s (%s)", url, e)
            continue
        await actor.page.wait_for_timeout(rng.uniform(1500, 3500))
        try:
            await actor.scroll(rng.uniform(200, 800))
            await actor.read(rng.randint(dwell_min, dwell_max))
            await actor.scroll(rng.uniform(200, 600))
        except Exception as e:
            log.info("warmup: dwell interrupted on %s (%s)", url, e)
        done += 1

    # v0.12.96: settle before returning so the NEXT step (entry:tiktok
    # etc) doesn't fire page.goto() while the last decoy site still has
    # pending redirects/subresources in flight. Chef saw this exact race:
    #   "Navigation to lemoratex.com interrupted by navigation to weather.com"
    # That was weather.com's trailing redirect clobbering the entry goto.
    if done:
        try:
            await actor.page.wait_for_load_state("domcontentloaded",
                                                  timeout=5_000)
        except Exception:
            pass
        try:
            await actor.page.wait_for_timeout(500)
        except Exception:
            pass
        # Belt-and-braces: pull the page to about:blank so no pending
        # redirect from the decoy site can race the next step's goto.
        try:
            await actor.page.evaluate("() => { window.stop(); }")
        except Exception:
            pass
    return done
