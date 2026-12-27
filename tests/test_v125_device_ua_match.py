"""v0.12.125 — CRITICAL: HTTP UA + JS UA + device match profile family.

Chef's CSV revealed every profile reading as "Desktop Chrome Windows"
with mobile viewport (393x852). Cause: v115/v113 hardcoded Windows
Desktop UA in both HTTP header and JS override.

Fix:
- launcher.py uses profile.user_agent (iPhone for iOS, Android for
  Android, Windows for desktop) and derives Sec-CH-UA-Platform +
  Sec-CH-UA-Mobile from UA content
- full_spoof.py accepts profile_ua parameter; derives brand version +
  platform + mobile flag from real UA
- stealth.py passes profile.user_agent through to full_spoof_js
"""
import sys
sys.path.insert(0, "src")


def test_launcher_uses_profile_ua():
    body = open("src/ghosttraffic/browser/launcher.py",
                encoding="utf-8").read()
    # No more hardcoded Windows UA template with Chrome/{full}
    assert 'headers["User-Agent"] = profile.user_agent' in body


def test_launcher_derives_platform_from_ua():
    body = open("src/ghosttraffic/browser/launcher.py",
                encoding="utf-8").read()
    assert '"iPhone" in profile.user_agent' in body
    assert '"Android" in profile.user_agent' in body
    assert 'platform = \'"iOS"\'' in body
    assert 'platform = \'"Android"\'' in body


def test_launcher_mobile_flag_set_correctly():
    body = open("src/ghosttraffic/browser/launcher.py",
                encoding="utf-8").read()
    # mobile_flag "?1" for mobile, "?0" for desktop
    assert 'mobile_flag = "?1"' in body
    assert 'mobile_flag = "?0"' in body


def test_full_spoof_accepts_profile_ua():
    import inspect
    from ghosttraffic.browser.full_spoof import build_full_spoof_js
    sig = inspect.signature(build_full_spoof_js)
    assert "profile_ua" in sig.parameters


def test_full_spoof_uses_iphone_ua_for_iphone_profile():
    from ghosttraffic.browser.full_spoof import build_full_spoof_js
    iphone_ua = (
        "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) "
        "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 "
        "Mobile/15E148 Safari/604.1"
    )
    js = build_full_spoof_js("pid-1", "ios", profile_ua=iphone_ua)
    # UA in JS should be the iPhone UA, not hardcoded Windows
    assert "iPhone" in js
    assert "Windows NT" not in js
    # Platform should be iOS
    assert '"platform": "iOS"' in js
    # mobile: true
    assert '"mobile": true' in js


def test_full_spoof_uses_android_ua_for_android_profile():
    from ghosttraffic.browser.full_spoof import build_full_spoof_js
    android_ua = (
        "Mozilla/5.0 (Linux; Android 14; SM-G998B) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/128.0.6613.138 Mobile Safari/537.36"
    )
    js = build_full_spoof_js("pid-2", "android", profile_ua=android_ua)
    assert "Android" in js
    assert '"platform": "Android"' in js
    assert '"mobile": true' in js


def test_full_spoof_windows_default_when_no_ua():
    from ghosttraffic.browser.full_spoof import build_full_spoof_js
    js = build_full_spoof_js("pid-3", "windows")
    assert "Windows NT" in js
    assert '"platform": "Windows"' in js
    assert '"mobile": false' in js


def test_stealth_passes_profile_ua():
    body = open("src/ghosttraffic/browser/stealth.py",
                encoding="utf-8").read()
    assert "profile_ua=getattr(profile, \"user_agent\", None)" in body or \
        'profile_ua=getattr(profile, "user_agent"' in body


def test_sec_ch_ua_mobile_matches_device():
    """Sec-CH-UA-Mobile must be ?1 for mobile UA, ?0 for desktop UA."""
    from ghosttraffic.browser.full_spoof import build_full_spoof_js

    iphone_ua = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) "
                 "AppleWebKit/605.1.15 Chrome/128.0 Mobile Safari/604.1")
    android_ua = ("Mozilla/5.0 (Linux; Android 14) "
                  "Chrome/128.0.6613.138 Mobile Safari/537.36")
    windows_ua = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                  "Chrome/128.0.6613.138 Safari/537.36")

    js_i = build_full_spoof_js("a", profile_ua=iphone_ua)
    js_a = build_full_spoof_js("b", profile_ua=android_ua)
    js_w = build_full_spoof_js("c", profile_ua=windows_ua)
    assert '"mobile": true' in js_i
    assert '"mobile": true' in js_a
    assert '"mobile": false' in js_w
