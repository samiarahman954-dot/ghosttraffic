"""v0.12.114 — Home-first flow + lower CTR defaults."""
import random
import sys
sys.path.insert(0, "src")


def test_smartlink_default_lowered():
    """smartlink_click_probability default must be <= 0.15 (was 0.60)."""
    from ghosttraffic.campaigns.schema import Campaign
    import inspect
    src = inspect.getsource(Campaign)
    assert "smartlink_click_probability: float = 0.10" in src or \
        "smartlink_click_probability: float = 0.08" in src or \
        "smartlink_click_probability: float = 0.15" in src


def test_routes_campaign_create_low_default():
    body = open("src/ghosttraffic/api/routes.py", encoding="utf-8").read()
    assert "smartlink_click_probability: float = 0.10" in body or \
        "smartlink_click_probability: float = 0.08" in body


def test_home_first_module():
    from ghosttraffic.behavior.multi_page_journey import (
        should_home_first, home_url_for, browse_home_and_click_into_post,
    )
    assert callable(should_home_first)
    assert callable(home_url_for)
    assert callable(browse_home_and_click_into_post)


def test_home_first_probability():
    """~70% should return True for home-first."""
    from ghosttraffic.behavior.multi_page_journey import should_home_first
    rng = random.Random(42)
    yes = sum(1 for _ in range(1000) if should_home_first(rng))
    pct = yes / 1000
    assert 0.60 < pct < 0.80


def test_home_url_from_target():
    from ghosttraffic.behavior.multi_page_journey import home_url_for
    assert home_url_for("https://example.com/blog/post-123") == \
        "https://example.com/"
    assert home_url_for("https://www.cyberanowar.xyz/addressing-critical/") == \
        "https://www.cyberanowar.xyz/"


def test_home_url_invalid_returns_none():
    from ghosttraffic.behavior.multi_page_journey import home_url_for
    assert home_url_for("") is None
    assert home_url_for("not-a-url") is None


def test_runner_integrates_home_first():
    body = open("src/ghosttraffic/journeys/runner.py", encoding="utf-8").read()
    assert "should_home_first" in body
    assert "browse_home_and_click_into_post" in body
    assert "home_url_for" in body
