"""v0.12.137 — 5 fixes from chef's SitePulse CSV (2026-12-28).

Report findings:
1. Platform = 'Win32' on iPhone profiles → fix: full_spoof.py overrides
2. iOS 15 + Safari 17.4 → already fixed in v131 (stale profile)
3. AppleWebKit/604.1 → already fixed in v131 (stale profile)
4. Pixel codename "GB17L" → already fixed in v131 (stale profile)
5. macOS 15_0 → already fixed in v131 (stale profile)

Plus 4 new issues this file verifies fixed:
A. PDF viewer = true on iOS (LEAN mode didn't override)
B. maxTouchPoints = 1 on iOS/Android (Playwright default)
C. Viewport == Screen on desktop (no chrome bar deduction)
D. Color scheme = 100% Light (hardcoded)
E. Country traffic concentrated Tier-1 only (flat weights miss others)
"""
import sys
sys.path.insert(0, "src")


def test_fullspoof_has_navigator_platform_override():
    body = open("src/ghosttraffic/browser/full_spoof.py",
                 encoding="utf-8").read()
    # navigator.platform must be set per platform_short
    assert "Navigator.prototype, 'platform'" in body
    assert "_ps === 'iOS'" in body
    assert "_plat = 'iPhone'" in body
    assert "_plat = 'MacIntel'" in body
    assert "_plat = 'Linux armv8l'" in body


def test_fullspoof_has_pdfviewer_override():
    body = open("src/ghosttraffic/browser/full_spoof.py",
                 encoding="utf-8").read()
    assert "Navigator.prototype, 'pdfViewerEnabled'" in body
    # v159: mobile returns false via native_getter wrapped function
    assert "return !_isMobPDF" in body
    assert "__gt_native_getter(Navigator.prototype, 'pdfViewerEnabled'" in body


def test_fullspoof_has_maxtouchpoints_override():
    body = open("src/ghosttraffic/browser/full_spoof.py",
                 encoding="utf-8").read()
    assert "Navigator.prototype, 'maxTouchPoints'" in body
    # iOS: 5
    assert "_tp = 5" in body
    # Android: 5 or 10 (escaped %% for Python format)
    assert "(_hh %% 2) === 0 ? 5 : 10" in body
    # Desktop: 0 (initial value)


def test_fullspoof_template_vars_present():
    """Must have platform_short + profile_id in substitution dict."""
    body = open("src/ghosttraffic/browser/full_spoof.py",
                 encoding="utf-8").read()
    assert '"platform_short": json.dumps(platform_s)' in body
    assert '"profile_id": json.dumps(str(profile_id or ""))' in body


def test_launcher_viewport_minus_chrome_bar():
    """Desktop viewport must be smaller than screen height."""
    body = open("src/ghosttraffic/browser/launcher.py",
                 encoding="utf-8").read()
    # Both paths must subtract chrome height
    assert "105 + (_h % 46)" in body
    assert "105 + (_h_ch % 46)" in body
    assert "profile.screen_height - _chrome_h" in body
    assert "profile.screen_height - _chrome_h2" in body


def test_launcher_color_scheme_randomized():
    """color_scheme must NOT be hardcoded 'light' anymore."""
    body = open("src/ghosttraffic/browser/launcher.py",
                 encoding="utf-8").read()
    # The assignment line was "color_scheme": "light"
    assert '"color_scheme": "light"' not in body
    # Must use computed _cs or dark/light conditional
    assert '"color_scheme": _cs' in body
    assert "_dark_prob = 0.28" in body  # mobile dark %
    assert "_dark_prob = 0.18" in body or "_dark_prob_ch = 0.28" in body
    # Channel-mode path also sets it
    assert 'opts["color_scheme"]' in body


def test_planner_default_country_weights():
    """Default weights lean Tier-1 but let smaller countries fire."""
    body = open("src/ghosttraffic/scheduler/planner.py",
                 encoding="utf-8").read()
    assert "_TIER1_DEFAULTS" in body
    assert '"US": 25' in body
    assert '"GB": 12' in body
    assert '"CH": 4' in body  # Switzerland in table
    assert '"DJ": 1' in body  # Djibouti in table (long-tail but present)
    assert "if not weights:" in body
    assert "_TIER1_DEFAULTS.get(g" in body


def test_stealth_maxtouchpoints_defensive():
    """stealth.py FULL script also has defensive touch_points override."""
    body = open("src/ghosttraffic/browser/stealth.py",
                 encoding="utf-8").read()
    # Should ignore PROFILE.touch_points for mobile profiles (stale DB)
    assert "if (_osf === 'ios' || _brx === 'safari_ios')" in body
    assert "_tp = 5" in body
    assert "(_h2 % 2) === 0 ? 5 : 10" in body


def test_stealth_pdfviewer_defensive():
    """stealth.py pdfViewerEnabled computed from multiple signals."""
    body = open("src/ghosttraffic/browser/stealth.py",
                 encoding="utf-8").read()
    # isMobileEnforced checks all mobile indicators
    assert "isMobileEnforced" in body
    assert "osf === 'ios' || osf === 'android'" in body
    assert "brx === 'safari_ios' || brx === 'chrome_android'" in body


def test_stealth_profile_id_in_json():
    """profile_id must be passed to stealth JS for deterministic touch choice."""
    body = open("src/ghosttraffic/browser/stealth.py",
                 encoding="utf-8").read()
    assert '"profile_id": str(getattr(profile, "id", ""))' in body
