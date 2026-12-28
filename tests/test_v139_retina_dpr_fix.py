"""v0.12.139 — macOS Retina DPR fix.

Chef's SitePulse CSV (Dec 28, old version) showed:
 - Row 3: macOS Chrome 131 with Pixel ratio = 1 (should be 2)
 - Row 7: macOS Safari 18 with Pixel ratio = 1 (should be 2)

Real Macs since 2012 are all Retina (DPR=2). DPR=1 on macOS Chrome
is a strong fingerprint mismatch (~98% of real macOS traffic is DPR>=2).

Root cause: LEAN mode (channel=chrome) only applied
device_scale_factor for MOBILE profiles. Desktop fell to Playwright
default = 1. macOS devices in our dataset have dpr=2.0 but it was
never propagated to the Playwright context for desktop macOS.

Fix: apply device_scale_factor for desktop too when profile DPR > 1.
Windows profiles have DPR=1 (skip) or 1.25 (apply). macOS has DPR=2
(apply).
"""
import sys
sys.path.insert(0, "src")


def test_launcher_lean_desktop_dpr_applied():
    body = open("src/ghosttraffic/browser/launcher.py",
                 encoding="utf-8").read()
    # The desktop DPR block must exist in LEAN mode
    assert "v0.12.139" in body
    # Guard: only set when DPR > 1
    assert "dpr_d = getattr(profile, \"device_pixel_ratio\", None)" in body
    assert "if dpr_d and dpr_d > 1:" in body
    assert 'opts["device_scale_factor"] = dpr_d' in body


def test_macos_devices_have_dpr_2():
    """Verify dataset's macOS entries have DPR=2 (the value that
    the fix now actually propagates to the browser context)."""
    from ghosttraffic.profiles.datasets.devices import DESKTOP_DEVICES
    macs = [d for d in DESKTOP_DEVICES if d.os_family == "macos"]
    assert len(macs) >= 3
    for m in macs:
        assert m.dpr == 2.0, f"macOS device {m.manufacturer} has DPR {m.dpr}"


def test_windows_devices_mostly_dpr_1():
    """Windows profiles are mostly DPR=1 (non-Retina default) with
    some DPR=1.25 for high-DPI laptops. Fix must not break DPR=1
    case (no-op for those)."""
    from ghosttraffic.profiles.datasets.devices import DESKTOP_DEVICES
    wins = [d for d in DESKTOP_DEVICES if d.os_family == "windows"]
    assert len(wins) >= 3
    dprs = [w.dpr for w in wins]
    assert 1.0 in dprs  # most laptops
    # High-DPI laptops (DPR=1.25) now correctly report via override
    assert any(d > 1 for d in dprs)
