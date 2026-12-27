"""v0.12.127 — Playwright context user_agent now matches HTTP UA.

Previous bug: in chrome_mode, we set User-Agent via extra_http_headers
but NOT on the Playwright context. Result: Chrome's own JS-side
navigator.userAgent reads Chrome's real UA (Chrome Windows on chef's
PC) while HTTP sends profile.user_agent (iPhone Safari). MISMATCH.

Fix: set opts["user_agent"] = profile.user_agent in chrome_mode so
JS navigator.userAgent agrees with HTTP header.

Bonus: mobile profiles now also get device_scale_factor from
profile.device_pixel_ratio (iPhone=3, Android=2.5-3.5). SitePulse
was reading pixel_ratio=1 for all profiles previously.
"""
import sys
sys.path.insert(0, "src")


def test_launcher_sets_user_agent_on_context():
    body = open("src/ghosttraffic/browser/launcher.py",
                encoding="utf-8").read()
    # v0.12.127 wiring
    assert 'opts["user_agent"] = profile.user_agent' in body


def test_launcher_sets_device_scale_factor_mobile():
    body = open("src/ghosttraffic/browser/launcher.py",
                encoding="utf-8").read()
    # Mobile DPR: 2-3 realistic vs 1 default
    assert 'opts["device_scale_factor"] = dpr' in body


def test_comment_updated_to_reflect_override():
    body = open("src/ghosttraffic/browser/launcher.py",
                encoding="utf-8").read()
    # Old comment said "DO NOT override user_agent" — must be gone
    assert "DO NOT override user_agent" not in body
    # v127 comment explains the revised strategy
    assert "v0.12.127" in body or "override UA + Sec-CH-UA" in body


def test_full_spoof_gates_context_ua():
    body = open("src/ghosttraffic/browser/launcher.py",
                encoding="utf-8").read()
    # Only override context UA when full_spoof enabled (preserves
    # ability to disable via GT_FULL_SPOOF=0)
    assert "is_full_spoof_enabled" in body


def test_launcher_mobile_dpr_above_1():
    body = open("src/ghosttraffic/browser/launcher.py",
                encoding="utf-8").read()
    # dpr > 1 check — avoid setting scale factor to 1 unnecessarily
    assert "dpr and dpr > 1" in body or "dpr > 1" in body
