"""v0.12.131 — three more UA mismatches fixed.

Bug 4 (chef's CSV): iOS UA emitted "Safari/605.1.15" at end — real iOS
always uses "Safari/604.1" (frozen since iOS 7).

Bug 5 (chef's CSV): Pixel 6a UA showed "GB17L" (internal code) — real
Pixel UA uses model name "Pixel 6a". Samsung/OnePlus/Xiaomi still use
their codes (correct for them).

Bug 6 (proactive): macOS UA leaked actual version "14_2" — Apple
froze macOS version at "10_15_7" since Big Sur (2020) to prevent
fingerprinting. Every real macOS browser reports "10_15_7".

Also fixed Sec-CH-UA-Platform-Version in full_spoof — was hardcoded
"15.0.0" for every platform (Windows 11 build 22000+ only).
"""
import re
import sys
sys.path.insert(0, "src")


def test_ios_ua_has_real_webkit_version():
    """All iOS UAs must have AppleWebKit/605.1.15."""
    from ghosttraffic.profiles.generator import ProfileGenerator
    gen = ProfileGenerator()
    sample = gen.generate_many(300)

    for bp in sample:
        osf = (bp.os_family.value if hasattr(bp.os_family, "value")
               else bp.os_family)
        if osf != "ios":
            continue
        assert "AppleWebKit/605.1.15" in bp.user_agent, (
            f"iOS UA missing AppleWebKit/605.1.15: {bp.user_agent}"
        )


def test_ios_ua_ends_with_safari_604():
    """Real iOS UAs end with 'Safari/604.1' (fixed since iOS 7).

    Chef's SitePulse CSV caught us using 'Safari/605.1.15' — any real
    iPhone would never send that.
    """
    from ghosttraffic.profiles.generator import ProfileGenerator
    gen = ProfileGenerator()
    sample = gen.generate_many(300)

    for bp in sample:
        osf = (bp.os_family.value if hasattr(bp.os_family, "value")
               else bp.os_family)
        if osf != "ios":
            continue
        assert bp.user_agent.endswith("Safari/604.1"), (
            f"iOS UA must end with Safari/604.1, got: ...{bp.user_agent[-50:]}"
        )


def test_pixel_ua_uses_model_not_code():
    """Pixel UAs must use 'Pixel 6a' etc, not internal codes 'GB17L'."""
    from ghosttraffic.profiles.generator import ProfileGenerator
    gen = ProfileGenerator()
    sample = gen.generate_many(500)

    pixel_uas = [bp.user_agent for bp in sample if bp.manufacturer == "Google"]
    assert len(pixel_uas) > 0, "need at least some Pixel samples"

    forbidden_codes = ("GB17L", "GKWS6", "GVU6C", "GOT3H")
    for ua in pixel_uas:
        for code in forbidden_codes:
            assert code not in ua, (
                f"Pixel UA leaks internal code {code}: {ua}"
            )
        # Must contain "Pixel"
        assert "Pixel" in ua, f"Pixel UA missing 'Pixel' model name: {ua}"


def test_samsung_still_uses_device_code():
    """Samsung UAs use SM-* codes (real Samsung convention)."""
    from ghosttraffic.profiles.generator import ProfileGenerator
    gen = ProfileGenerator()
    sample = gen.generate_many(300)

    sam_uas = [bp.user_agent for bp in sample if bp.manufacturer == "Samsung"]
    for ua in sam_uas:
        assert "SM-" in ua, f"Samsung UA missing SM-code: {ua}"


def test_macos_ua_uses_frozen_version():
    """All macOS UAs must report 'Intel Mac OS X 10_15_7' (Apple's
    deliberately frozen fingerprint).
    """
    from ghosttraffic.profiles.generator import ProfileGenerator
    gen = ProfileGenerator()
    sample = gen.generate_many(1000)

    mac_uas = [bp.user_agent for bp in sample
               if (bp.os_family.value if hasattr(bp.os_family, "value")
                   else bp.os_family) == "macos"]

    for ua in mac_uas:
        assert "Intel Mac OS X 10_15_7" in ua, (
            f"macOS UA leaks real version: {ua}"
        )
        # Should NEVER contain real macOS version numbers
        assert "Mac OS X 14_" not in ua
        assert "Mac OS X 13_" not in ua
        assert "Mac OS X 15_" not in ua


def test_ios_version_matches_safari_version_strict():
    """iOS version in UA must exactly match Safari Version/ number."""
    from ghosttraffic.profiles.generator import ProfileGenerator
    gen = ProfileGenerator()
    sample = gen.generate_many(500)

    for bp in sample:
        osf = (bp.os_family.value if hasattr(bp.os_family, "value")
               else bp.os_family)
        if osf != "ios":
            continue
        ua = bp.user_agent
        ios_m = re.search(r"iPhone OS (\d+_\d+)", ua)
        safari_m = re.search(r"Version/(\d+\.\d+)", ua)
        if not (ios_m and safari_m):
            continue
        ios_v = ios_m.group(1).replace("_", ".")
        safari_v = safari_m.group(1)
        assert ios_v == safari_v, (
            f"iOS {ios_v} with Safari {safari_v} — must match exactly"
        )
