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
    import importlib
    import ghosttraffic.config as cfg
    importlib.reload(cfg)
    mb = cfg.DEFAULT_MOBILE_BROWSERS
    assert mb["safari_ios"] > mb["chrome_android"], \
        f"iOS ({mb['safari_ios']}) should be > Android ({mb['chrome_android']})"
    assert mb["safari_ios"] >= 0.60, f"iOS={mb['safari_ios']} too low"
    assert mb["chrome_android"] <= 0.35, \
        f"Android={mb['chrome_android']} too high"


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
