"""v0.12.120 — Mobile 95%, iPhone Safari majority, desktop 5%.

Chef wanted:
- Mobile even heavier (95% vs previous 90%)
- Within mobile: iPhone Safari MOST, Android Chrome less
- Desktop very few (5% vs previous 10%)
"""
import os
import sys
sys.path.insert(0, "src")


def test_mobile_share_bumped_to_95():
    os.environ.pop("GT_MOBILE_SHARE", None)
    # Clear module cache so default re-reads
    import importlib
    import ghosttraffic.config as cfg
    importlib.reload(cfg)
    g = cfg.GeneratorCfg()
    assert abs(g.mobile_share - 0.95) < 0.01, f"got {g.mobile_share}"


def test_desktop_share_lowered_to_5():
    import importlib
    import ghosttraffic.config as cfg
    importlib.reload(cfg)
    g = cfg.GeneratorCfg()
    assert abs(g.desktop_share - 0.05) < 0.01, f"got {g.desktop_share}"


def test_env_override_still_works(monkeypatch):
    monkeypatch.setenv("GT_MOBILE_SHARE", "0.75")
    import importlib
    import ghosttraffic.config as cfg
    importlib.reload(cfg)
    g = cfg.GeneratorCfg()
    assert abs(g.mobile_share - 0.75) < 0.01


def test_mobile_browsers_chromium_only_v171():
    """v0.12.171 — Safari/iOS removed. Mobile is Chrome Android +
    Samsung Internet (both Chromium-based)."""
    import importlib
    import ghosttraffic.config as cfg
    importlib.reload(cfg)
    mb = cfg.DEFAULT_MOBILE_BROWSERS
    assert "safari_ios" not in mb, "Safari iOS must NOT be a mobile default"
    assert mb["chrome_android"] >= 0.70, \
        f"Chrome Android must dominate mobile, got {mb['chrome_android']}"
    assert mb["samsung_internet"] > 0


def test_chef_device_type_ratios_v171():
    """v0.12.171 — the 95/5 mobile/desktop split stays; the within-
    mobile split is now Chromium-only."""
    import importlib
    import ghosttraffic.config as cfg
    importlib.reload(cfg)
    g = cfg.GeneratorCfg()
    mb = cfg.DEFAULT_MOBILE_BROWSERS
    chrome_android_overall = g.mobile_share * mb["chrome_android"]
    samsung_overall = g.mobile_share * mb.get("samsung_internet", 0)
    desktop_overall = g.desktop_share
    # Chrome Android is the bulk of mobile (>65% of all sessions)
    assert chrome_android_overall > 0.65
    # Samsung stays small
    assert samsung_overall < 0.20
    # Desktop stays 5%
    assert abs(desktop_overall - 0.05) < 0.02


def test_mobile_weights_sum_to_1():
    import importlib
    import ghosttraffic.config as cfg
    importlib.reload(cfg)
    total = sum(cfg.DEFAULT_MOBILE_BROWSERS.values())
    assert 0.99 < total < 1.01, f"sum={total}"


def test_samsung_still_small():
    """Still small, but with safari_ios removed, samsung's share of
    mobile went up. Cap at 20% so chrome_android stays dominant."""
    import importlib
    import ghosttraffic.config as cfg
    importlib.reload(cfg)
    assert cfg.DEFAULT_MOBILE_BROWSERS["samsung_internet"] <= 0.20
