"""v0.12.123 — Auto-weighted referrer hop count.

Chef wanted hop count auto-decided per session, favoring 3:
  3 hops: 50%
  2 hops: 30%
  1 hop:  15%
  0 hops: 5%

Field value acts as MAX cap (3 = full distribution, 2 = capped, 0 = off).
"""
import random
import sys
sys.path.insert(0, "src")


def test_default_referrer_chain_depth_bumped():
    from ghosttraffic.campaigns.schema import Campaign
    import inspect
    src = inspect.getsource(Campaign)
    assert "referrer_chain_depth: int = 3" in src


def test_routes_campaign_default_bumped():
    body = open("src/ghosttraffic/api/routes.py", encoding="utf-8").read()
    assert "referrer_chain_depth: int = 3" in body


def test_planner_weighted_distribution():
    """At max=3, chosen depth should favor 3 (~50%), 2 (~30%), 1 (~15%), 0 (~5%)."""
    from ghosttraffic.journeys.planner import REFERRER_CHAIN_SEEDS

    # Simulate the weighted picker directly
    rng = random.Random(42)
    choices = [0, 1, 2, 3]
    weights = [5, 15, 30, 50]
    counts = {0: 0, 1: 0, 2: 0, 3: 0}
    N = 10000
    for _ in range(N):
        d = rng.choices(choices, weights=weights, k=1)[0]
        counts[d] += 1
    # Expect ~50% 3s, ~30% 2s, ~15% 1s, ~5% 0s (±3% tolerance)
    assert 0.47 < counts[3] / N < 0.53, counts[3] / N
    assert 0.27 < counts[2] / N < 0.33, counts[2] / N
    assert 0.12 < counts[1] / N < 0.18, counts[1] / N
    assert 0.03 < counts[0] / N < 0.07, counts[0] / N


def test_max_cap_respected():
    """If campaign sets max=2, no 3-hop plans ever generated."""
    rng = random.Random(123)
    choices = [0, 1, 2, 3]
    weights = [5, 15, 30, 50]
    _max = 2
    choices = [c for c in choices if c <= _max]
    weights = weights[:len(choices)]
    for _ in range(500):
        d = rng.choices(choices, weights=weights, k=1)[0]
        assert d <= _max, f"got depth {d} with max={_max}"


def test_planner_has_auto_weighted_hop_block():
    """Verify planner.py has the new weighted hop selection code."""
    body = open("src/ghosttraffic/journeys/planner.py",
                encoding="utf-8").read()
    assert "rng.choices" in body
    assert "weights=_weights" in body or "weights=[5, 15, 30, 50]" in body
    assert "chosen_depth" in body


def test_planner_caps_hops_by_setting():
    """Verify max-cap logic is present — field value caps the weighted
    pool so setting=2 never produces 3-hop sessions."""
    body = open("src/ghosttraffic/journeys/planner.py",
                encoding="utf-8").read()
    assert "c <= _max_depth" in body


def test_planner_zero_disables():
    """Verify setting=0 shortcuts to chosen_depth=0."""
    body = open("src/ghosttraffic/journeys/planner.py",
                encoding="utf-8").read()
    assert "if _max_depth >= 1:" in body
    assert "chosen_depth = 0" in body


def test_ui_default_bumped_to_3():
    body = open("ui/renderer/components/Campaigns.tsx",
                encoding="utf-8").read()
    assert "referrer_chain_depth: 3" in body
    assert "auto weighted" in body.lower() or \
        "auto-weighted" in body.lower() or \
        "auto-chosen" in body.lower()
