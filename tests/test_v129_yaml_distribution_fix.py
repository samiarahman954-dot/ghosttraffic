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


def test_actual_distribution_matches_adsterra_target():
    """v0.12.148 — Adsterra country-first picker drives device mix.

    Chef's original 80% iOS target was pre-Adsterra-optimization. Now
    device is tied to country Adsterra demand:
      US (30%) → 40% iOS, 35% Android, 25% Mac
      CA (10%) → 70% Mac, 20% iOS, 10% Android
      AU (8%)  → 70% Mac, 20% iOS, 10% Android
      BG/DJ/CH/FI/NO (31% combined) → 90% Android
      SE (5%)  → 70% Mac
      JP (4%)  → 70% Windows
      PK/SA (3%) → 70% iOS
      PH (1%) → 50/50 Android/iOS
      GB (8%) → global mix (80% iOS)

    Expected: iOS ~25-35%, Android+Samsung ~35-50%, Desktop ~20-35%.
    """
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

    ios_pct = ios / total
    android_pct = android / total
    desktop_pct = desktop / total

    # v0.12.178 — Safari removed. iOS entries in the Adsterra mix now
    # map to Chrome Android, so iOS_pct should be 0 and Android the
    # dominant mobile share. Desktop stays around its original share.
    assert ios_pct == 0, f"iOS must be 0 now (Safari retired), got {ios_pct}"
    assert 0.55 <= android_pct <= 0.85, f"Android {android_pct:.2f} out of band"
    assert 0.15 <= desktop_pct <= 0.45, f"Desktop {desktop_pct:.2f} out of band"
