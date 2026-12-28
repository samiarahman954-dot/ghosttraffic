"""v0.12.136 — NYT (Akamai) block incident fixes.

Chef hit: 'You have been blocked from NYT because we suspect you're
a robot. Clicking much faster than typical of a human / JavaScript
not working / same IP as a bot.'

Two causes + fixes:
  1. NYT was in DECOY_SITES (warmup list) — Akamai Bot Manager's
     abuse DB flagged the IP, cascading to future Akamai customers.
     Fix: removed NYT + 12 other Akamai/HUMAN news sites; added them
     to BLOCKED_HOSTS so they're never visited again.
  2. Click delay floor was 40ms (safe_click) and 50ms (actor click
     press→release). Akamai Behavioral Analytics flags sub-70ms.
     Fix: raised floors to 80-90ms.
"""
import sys
sys.path.insert(0, "src")


def test_nyt_removed_from_decoys():
    from ghosttraffic.journeys.warmup import DECOY_SITES
    assert not any("nytimes" in s.lower() for s in DECOY_SITES)
    assert not any("cnn.com" in s.lower() for s in DECOY_SITES)
    assert not any("bbc.com" in s.lower() for s in DECOY_SITES)
    assert not any("theguardian" in s.lower() for s in DECOY_SITES)
    assert not any("wired.com" in s.lower() for s in DECOY_SITES)
    assert not any("techcrunch" in s.lower() for s in DECOY_SITES)
    assert not any("arstechnica" in s.lower() for s in DECOY_SITES)
    assert not any("theverge" in s.lower() for s in DECOY_SITES)
    assert not any("weather.com" in s.lower() for s in DECOY_SITES)


def test_akamai_news_sites_blocked():
    from ghosttraffic.journeys.warmup import BLOCKED_HOSTS
    for host in [
        "nytimes.com", "cnn.com", "bbc.com", "theguardian.com",
        "weather.com", "wired.com", "techcrunch.com", "arstechnica.com",
        "theverge.com", "washingtonpost.com", "bloomberg.com",
        "wsj.com", "ft.com", "forbes.com", "cnbc.com",
    ]:
        assert host in BLOCKED_HOSTS, f"{host} not in BLOCKED_HOSTS"


def test_safe_decoy_sites_still_present():
    """Wikipedia, HN, MDN should still be decoys — they have no bot
    detection."""
    from ghosttraffic.journeys.warmup import DECOY_SITES
    assert any("wikipedia" in s.lower() for s in DECOY_SITES)
    assert any("ycombinator" in s.lower() for s in DECOY_SITES)
    assert any("mozilla" in s.lower() for s in DECOY_SITES)


def test_safe_click_delay_floor_raised():
    """safe_background_click: mousedown→up floor now 90ms."""
    body = open("src/ghosttraffic/behavior/safe_click.py",
                 encoding="utf-8").read()
    assert "delay=random.randint(90, 240)" in body
    assert "delay=random.randint(40, 120)" not in body


def test_actor_click_delay_floor_raised():
    """Actor.click_element: mousedown→up floor now 80ms."""
    body = open("src/ghosttraffic/behavior/actor.py",
                 encoding="utf-8").read()
    assert "self.rng.uniform(80, 180)" in body
    # Old pattern (50-130) should be gone from the main click path
    # (there may still be other uses of similar numbers; grep the
    # exact line to be sure)


def test_popad_click_delay_floor_raised():
    """popad_nav: click delay floor now 90ms."""
    body = open("src/ghosttraffic/behavior/popad_nav.py",
                 encoding="utf-8").read()
    assert "delay=rng.uniform(90, 240)" in body
    assert "delay=rng.uniform(40, 120)" not in body


def test_generator_site_pool_no_akamai_sites():
    """Profile preferred_sites pool no longer seeds Akamai sites."""
    body = open("src/ghosttraffic/profiles/generator.py",
                 encoding="utf-8").read()
    # These were in the pool, now gone
    for site in ["nytimes.com", "cnn.com", "bbc.com",
                   "theguardian.com", "weather.com", "wired.com",
                   "arstechnica.com", "techcrunch.com",
                   "theverge.com", "engadget.com"]:
        # Must not be in the active site_pool (comments OK but no
        # bare reference as a list item)
        assert f'"{site}"' not in body, (
            f"{site} still in generator site_pool"
        )
