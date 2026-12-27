"""v0.12.109 — Layer 2 behavioral variance module.

Adsterra Layer 2 (behavior aggregate stats) catches bots that look
too uniform across sessions. Layer2Variance adds session-level
variance signals: scroll style, zoom, misclick, scrollback, drift.
"""
import asyncio
import pathlib
import random
import sys
sys.path.insert(0, "src")


def test_layer2_variance_module_exists():
    from ghosttraffic.behavior.layer2_variance import Layer2Variance
    assert Layer2Variance is not None


def test_session_picks_consistent_style():
    """Same seed → same scroll style (profile consistency across visits)."""
    from ghosttraffic.behavior.layer2_variance import Layer2Variance
    rng1 = random.Random(12345)
    rng2 = random.Random(12345)
    v1 = Layer2Variance(rng1)
    v2 = Layer2Variance(rng2)
    assert v1.scroll_style == v2.scroll_style
    assert v1.zoom_level == v2.zoom_level


def test_different_seed_different_style():
    """Different seeds → variance (different profiles look different)."""
    from ghosttraffic.behavior.layer2_variance import Layer2Variance
    styles = set()
    for seed in range(100):
        v = Layer2Variance(random.Random(seed))
        styles.add(v.scroll_style)
    # Across 100 profiles should see all 4 styles
    assert len(styles) == 4


def test_zoom_levels_distribution():
    """Zoom should mostly be 100 but vary occasionally."""
    from ghosttraffic.behavior.layer2_variance import Layer2Variance
    zooms = []
    for seed in range(200):
        v = Layer2Variance(random.Random(seed))
        zooms.append(v.zoom_level)
    # Should see all 3 levels
    assert set(zooms) == {90, 100, 110}
    # 100 should be ~70%
    pct_100 = zooms.count(100) / len(zooms)
    assert 0.55 < pct_100 < 0.85


def test_dwell_distribution_is_power_law():
    """Most pauses short, few very long."""
    from ghosttraffic.behavior.layer2_variance import Layer2Variance
    v = Layer2Variance(random.Random(42))
    samples = [v.dwell_distribution() for _ in range(500)]
    samples.sort()
    # Median should be much smaller than max (long tail)
    assert samples[250] < samples[-10] / 2


def test_describe_returns_dict():
    from ghosttraffic.behavior.layer2_variance import Layer2Variance
    v = Layer2Variance(random.Random(99))
    d = v.describe()
    assert "scroll_style" in d
    assert "zoom_level" in d
    assert "misclick_rate" in d
    assert "scrollback_rate" in d


def test_apply_zoom_safe_without_page():
    """apply_zoom must not crash if page.evaluate throws."""
    from ghosttraffic.behavior.layer2_variance import Layer2Variance

    class _P:
        async def evaluate(self, *a, **k):
            raise RuntimeError("boom")

    v = Layer2Variance(random.Random(42))
    # Should not raise
    asyncio.run(v.apply_zoom(_P()))


def test_target_uses_layer2():
    """target.py must import and use Layer2Variance."""
    body = pathlib.Path("src/ghosttraffic/journeys/target.py").read_text()
    assert "from ghosttraffic.behavior.layer2_variance import" in body
    assert "Layer2Variance(rng)" in body
    assert "l2.apply_zoom" in body
    assert "l2.dwell_distribution()" in body
    assert "l2.should_scroll_back()" in body
    assert "l2.simulate_tab_switch" in body
    assert "l2.idle_mouse_drift" in body


def test_worker_defaults_headed_in_chrome_mode():
    """When GT_USE_CHROME=1 and GT_HEADLESS unset, default headed."""
    body = pathlib.Path(
        "src/ghosttraffic/scheduler/worker.py").read_text()
    assert "chrome_mode = raw_uc not in" in body
    assert 'return False  # headed' in body
