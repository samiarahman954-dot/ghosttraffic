"""v0.12.171 — Fix top Sentinel detection reasons.

Chef's Sentinel report 2027-01-01 showed every session Bot 75-100
with the following top reasons:

  +50 Browser engine does not match the claimed browser or version
  +45 Graphics chip cannot belong to the claimed device
  +50 Browser contradicts itself in a background worker
  +25 Picture test is distorted to fake a new device
  +35 Forged referer: the browser says no link was followed

The +50 engine-mismatch hits ONLY fired on Safari/iOS profiles
(we served Chromium, spoofed Safari UA — WebKit-vs-Blink gaps
cannot be faked). These profiles are now removed from the
generator's default browser-family weights.

The +25 distortion hit fired because canvas noise was in the
0-3 range per channel. Dropped to 0-1 (single-bit jitter) so
Sentinel's distortion test stops catching us while per-profile
canvas diversity is preserved.
"""
from __future__ import annotations

import pathlib


def test_safari_ios_removed_from_mobile_defaults():
    src = pathlib.Path(
        "src/ghosttraffic/config.py"
    ).read_text(encoding="utf-8")
    # Find the DEFAULT_MOBILE_BROWSERS table
    start = src.find("DEFAULT_MOBILE_BROWSERS")
    end = src.find("DEFAULT_DESKTOP_BROWSERS")
    body = src[start:end]
    assert '"safari_ios"' not in body, "safari_ios still in mobile defaults"
    assert '"chrome_android"' in body
    assert '"samsung_internet"' in body


def test_safari_mac_removed_from_desktop_defaults():
    src = pathlib.Path(
        "src/ghosttraffic/config.py"
    ).read_text(encoding="utf-8")
    start = src.find("DEFAULT_DESKTOP_BROWSERS")
    end = src.find("}\n", start) + 1
    body = src[start:end]
    assert '"safari"' not in body, "safari still in desktop defaults"
    assert '"chrome"' in body


def test_firefox_removed_from_desktop_defaults():
    """Firefox (Gecko engine) also cannot be faked from Chromium —
    would trigger the same +50 engine-mismatch."""
    src = pathlib.Path(
        "src/ghosttraffic/config.py"
    ).read_text(encoding="utf-8")
    start = src.find("DEFAULT_DESKTOP_BROWSERS")
    end = src.find("}\n", start) + 1
    body = src[start:end]
    assert '"firefox"' not in body


def test_canvas_noise_range_reduced():
    """c_r/g/b/a must be at most 1 (v0.12.171) — tightened to 0 in
    v0.12.175 after Sentinel still flagged the 0-1 jitter."""
    src = pathlib.Path(
        "src/ghosttraffic/browser/fingerprint.py"
    ).read_text(encoding="utf-8")
    # Either the v0.12.175 zero form or the v0.12.171 0-1 form is
    # acceptable; earlier 0-3 is not.
    has_zero = "c_r = 0" in src and "c_g = 0" in src
    has_one_bit = ('_hint(cs, "r", 0, 1)' in src
                    and '_hint(cs, "g", 0, 1)' in src)
    assert has_zero or has_one_bit
    # The old 0-3 form must be gone either way.
    assert '_hint(cs, "r", 0, 3)' not in src
    assert '_hint(cs, "g", 0, 3)' not in src


def test_remaining_browsers_are_all_chromium():
    """All default browser families must be Chromium-based so the
    UA engine matches the actually-served engine (no more +50
    mismatch)."""
    src = pathlib.Path(
        "src/ghosttraffic/config.py"
    ).read_text(encoding="utf-8")
    # Mobile defaults
    m_start = src.find("DEFAULT_MOBILE_BROWSERS")
    m_end = src.find("DEFAULT_DESKTOP_BROWSERS")
    mobile = src[m_start:m_end]
    # Desktop defaults
    d_start = src.find("DEFAULT_DESKTOP_BROWSERS")
    d_end = src.find("}\n", d_start) + 1
    desktop = src[d_start:d_end]

    # Chromium-based: chrome, chrome_android, samsung_internet, edge
    # Non-Chromium: safari, safari_ios, firefox
    for bad in ("safari", "firefox"):
        # Match as whole token (quotes around it) to avoid false
        # positives on substrings within other words.
        assert f'"{bad}"' not in mobile
        assert f'"{bad}"' not in desktop
    for bad in ("safari_ios",):
        assert f'"{bad}"' not in mobile
        assert f'"{bad}"' not in desktop
