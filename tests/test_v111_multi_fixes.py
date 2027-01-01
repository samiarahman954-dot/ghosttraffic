"""v0.12.111 — Gap fixes: multi-browser, HW variance, returning, multi-page."""
import sys
sys.path.insert(0, "src")


def test_channel_picker_exists():
    from ghosttraffic.browser.channel_picker import pick_channel, describe_distribution
    assert callable(pick_channel)
    d = describe_distribution()
    assert d["total_weight"] == 100


def test_channel_picker_deterministic():
    from ghosttraffic.browser.channel_picker import pick_channel
    # Same profile id → same channel
    assert pick_channel("abc") == pick_channel("abc")
    # Different ids → distribution
    channels = {pick_channel(f"profile-{i}") for i in range(100)}
    # Should see at least 2 different channels
    assert len(channels) >= 2


def test_channel_picker_distribution():
    from ghosttraffic.browser.channel_picker import pick_channel
    from collections import Counter
    picks = [pick_channel(f"p{i}") for i in range(1000)]
    c = Counter(picks)
    # Chrome ~60%, Edge ~30%, Chrome-beta ~10%
    assert c["chrome"] > 500  # ~60%
    assert c["msedge"] > 200  # ~30%
    assert "chrome-beta" in c


def test_hw_variance_deterministic():
    from ghosttraffic.browser.hw_variance import hardware_variance
    assert hardware_variance("abc") == hardware_variance("abc")


def test_hw_variance_diverse():
    from ghosttraffic.browser.hw_variance import hardware_variance
    cores = {hardware_variance(f"p{i}")["hardwareConcurrency"] for i in range(50)}
    mems = {hardware_variance(f"p{i}")["deviceMemory"] for i in range(50)}
    screens = {(hardware_variance(f"p{i}")["screen_width"],
                hardware_variance(f"p{i}")["screen_height"]) for i in range(50)}
    assert len(cores) >= 3  # At least 3 different core counts
    assert len(mems) >= 3   # At least 3 different memory sizes
    assert len(screens) >= 3  # At least 3 different screen sizes


def test_hw_override_js_valid():
    from ghosttraffic.browser.hw_variance import build_hw_override_js
    js = build_hw_override_js("test-profile")
    assert "hardwareConcurrency" in js
    assert "deviceMemory" in js
    # v0.12.130: Screen.prototype removed — caused viewport mismatch
    # (chef's SitePulse CSV 2026-12-27 caught it). Screen now sourced
    # from profile.screen_width via Playwright viewport + stealth.py.
    assert "Screen.prototype" not in js
    # Braces balanced
    assert js.count("{") == js.count("}")


def test_returning_visitor_threshold():
    from ghosttraffic.behavior.returning_visitor import is_returning_visitor
    returning = [is_returning_visitor(f"p{i}", "example.com") for i in range(1000)]
    pct = sum(returning) / len(returning)
    # Expected ~35%
    assert 0.25 < pct < 0.45


def test_returning_visitor_deterministic():
    from ghosttraffic.behavior.returning_visitor import is_returning_visitor
    assert is_returning_visitor("abc", "domain.com") == \
        is_returning_visitor("abc", "domain.com")


def test_returning_cookies_scope():
    from ghosttraffic.behavior.returning_visitor import returning_cookies
    cs = returning_cookies("www.example.com")
    assert len(cs) >= 2
    # Cookie domain should strip www prefix
    assert all(c["domain"] == ".example.com" for c in cs)


def test_multi_page_journey_distribution():
    """v0.12.161 SUPERSEDES v135: floor raised from 1 to 2 extra pages
    per chef order (raise impressions/session). Weighted 2-6 pages.
    """
    from ghosttraffic.behavior.multi_page_journey import should_visit_internal_page
    import random
    from collections import Counter
    counts = Counter()
    rng = random.Random(42)
    for _ in range(1000):
        counts[should_visit_internal_page(rng)] += 1
    # No <2-page sessions; 2 is most common; range 2-6
    assert counts[0] == 0
    assert counts[1] == 0
    assert counts[2] > 250  # ~35%
    assert counts[3] > 200  # ~30%
    assert counts[4] > 100  # ~20%


def test_lean_script_includes_hw_override():
    """Lean init script must include hardware override JS for Chrome mode."""
    import os
    os.environ["GT_USE_CHROME"] = "1"
    try:
        from types import SimpleNamespace
        from enum import Enum

        class DT(Enum):
            desktop = "desktop"

        profile = SimpleNamespace(
            id="test-profile-abc",
            timezone="America/New_York",
            device_type=DT.desktop,
            languages=["en-US"],
        )
        fp = SimpleNamespace(
            canvas_noise_r=1, canvas_noise_g=1,
            canvas_noise_b=1, canvas_noise_a=1,
        )
        from ghosttraffic.browser.stealth import _build_lean_init_script
        js = _build_lean_init_script(profile, fp)
        assert "hardwareConcurrency" in js
        # v0.12.130: Screen.prototype dropped from hw_variance. The
        # lean script still has screen override from stealth.py's main
        # body (sources from profile.screen_width).
        assert "screen" in js.lower()
    finally:
        os.environ.pop("GT_USE_CHROME", None)
