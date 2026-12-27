"""v0.12.129 — Fix YAML config overriding chef's target distribution.

Chef wanted: iOS 80%, Android 10%, Samsung/other 5%, desktop 5%.
Python config defaults had: mobile 0.95, safari_ios 0.842, etc.

BUT config/default.yaml had stale values from v0.12.112:
  mobile_share: 0.80
  desktop_share: 0.20
  chrome_android: 0.55
  safari_ios: 0.40

Since YAML loads AFTER Python defaults and OVERRIDES them, chef
was actually getting:
  mobile 80% (not 95%)
  Android chrome 44% of total (not 10%)
  iOS 30% of total (not 80%)

Fix: Sync YAML to match Python defaults / chef's target.
"""
import sys
sys.path.insert(0, "src")


def test_yaml_mobile_share_matches_target():
    import yaml, pathlib
    y = yaml.safe_load(pathlib.Path("config/default.yaml").read_text())
    assert y["generator"]["mobile_share"] == 0.95
    assert y["generator"]["desktop_share"] == 0.05


def test_yaml_safari_ios_majority():
    import yaml, pathlib
    y = yaml.safe_load(pathlib.Path("config/default.yaml").read_text())
    browsers = y["generator"]["mobile_browsers"]
    assert browsers["safari_ios"] > browsers["chrome_android"]
    assert browsers["safari_ios"] >= 0.8


def test_actual_distribution_matches_chef_target():
    """Generate 500 profiles and verify distribution matches 80/10/5/5."""
    from ghosttraffic.profiles.generator import ProfileGenerator
    gen = ProfileGenerator(seed=42)

    ios, android, desktop = 0, 0, 0
    total = 500
    for _ in range(total):
        bp = gen.generate_one()
        os_val = bp.os_family.value if hasattr(bp.os_family, "value") else str(bp.os_family)
        if os_val == "ios":
            ios += 1
        elif os_val == "android":
            android += 1
        else:
            desktop += 1

    # Allow +/- 5 percentage points tolerance
    ios_pct = ios / total
    android_pct = android / total  # includes Samsung
    desktop_pct = desktop / total

    assert 0.74 <= ios_pct <= 0.85, f"iOS {ios_pct:.2f} out of target 0.80 band"
    # Android includes Samsung on Android, so expect 0.10 + 0.05 = 0.15
    assert 0.11 <= android_pct <= 0.20, f"Android {android_pct:.2f} out of 0.10-0.20 band"
    assert 0.02 <= desktop_pct <= 0.10, f"Desktop {desktop_pct:.2f} out of target 0.05 band"
