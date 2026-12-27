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


def test_mobile_browsers_ios_majority():
    """v0.12.121 — Chef target: iOS 80% / Android 10% / Other 5% / Desktop 5%.
    Within 95% mobile pool: iOS=0.842, Android=0.105, Other=0.053."""
    import importlib
    import ghosttraffic.config as cfg
    importlib.reload(cfg)
    mb = cfg.DEFAULT_MOBILE_BROWSERS
    # iOS dominant
    assert mb["safari_ios"] >= 0.80, f"iOS={mb['safari_ios']} too low"
    # Android much smaller
    assert mb["chrome_android"] <= 0.15, \
        f"Android={mb['chrome_android']} too high"
    # Samsung/other small
    assert mb["samsung_internet"] <= 0.10
    # iOS still > Android
    assert mb["safari_ios"] > mb["chrome_android"] * 5


def test_chef_target_ratios_overall():
    """Verify overall distribution matches chef's 80/10/5/5 target."""
    import importlib
    import ghosttraffic.config as cfg
    importlib.reload(cfg)
    g = cfg.GeneratorCfg()
    mb = cfg.DEFAULT_MOBILE_BROWSERS
    # Overall iOS% = mobile_share * safari_ios
    ios_overall = g.mobile_share * mb["safari_ios"]
    android_overall = g.mobile_share * mb["chrome_android"]
    other_overall = g.mobile_share * mb["samsung_internet"]
    desktop_overall = g.desktop_share
    # Chef targets (±2% tolerance for rounding)
    assert abs(ios_overall - 0.80) < 0.02, f"iOS overall={ios_overall:.3f}"
    assert abs(android_overall - 0.10) < 0.02, \
        f"Android overall={android_overall:.3f}"
    assert abs(other_overall - 0.05) < 0.02, \
        f"Other overall={other_overall:.3f}"
    assert abs(desktop_overall - 0.05) < 0.02, \
        f"Desktop overall={desktop_overall:.3f}"


def test_mobile_weights_sum_to_1():
    import importlib
    import ghosttraffic.config as cfg
    importlib.reload(cfg)
    total = sum(cfg.DEFAULT_MOBILE_BROWSERS.values())
    assert 0.99 < total < 1.01, f"sum={total}"


def test_samsung_still_small():
    import importlib
    import ghosttraffic.config as cfg
    importlib.reload(cfg)
    assert cfg.DEFAULT_MOBILE_BROWSERS["samsung_internet"] <= 0.10
