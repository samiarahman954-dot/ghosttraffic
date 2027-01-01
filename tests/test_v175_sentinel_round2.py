"""v0.12.175 — fix Sentinel's remaining detection reasons.

Chef's 2027-01-01 12:05 report showed:
- Chrome Android mobile: Bot 75 (worker +50, picture test +25)
- Safari iOS mobile: Suspicious 50 (engine mismatch +50)

Safari iOS profiles were from an old pre-v171 install — still in DB,
still being acquired. Canvas noise at 0-1 was still flagged.
"""
from __future__ import annotations

import pathlib


def test_canvas_noise_is_zero():
    src = pathlib.Path(
        "src/ghosttraffic/browser/fingerprint.py"
    ).read_text(encoding="utf-8")
    assert "c_r = 0" in src
    assert "c_g = 0" in src
    assert "c_b = 0" in src
    assert "c_a = 0" in src


def test_housekeep_retires_webkit_profiles():
    src = pathlib.Path(
        "src/ghosttraffic/scheduler/maintenance.py"
    ).read_text(encoding="utf-8")
    assert "BrowserFamily.safari" in src
    assert "BrowserFamily.safari_ios" in src
    assert "BrowserFamily.firefox" in src
    assert "ProfileState.retired" in src


def test_startup_runs_housekeep():
    src = pathlib.Path(
        "src/ghosttraffic/api/server.py"
    ).read_text(encoding="utf-8")
    # server.py must await job_housekeep() at startup so old
    # non-Chromium profiles retire before chef's first session.
    assert "await job_housekeep()" in src


def test_canvas_noise_fields_still_present():
    """Even at zero, the Fingerprint dataclass must keep the fields
    so downstream code that reads them does not KeyError."""
    import sys
    sys.path.insert(0, "src")
    from ghosttraffic.browser.fingerprint import Fingerprint
    f = Fingerprint.__dataclass_fields__
    assert "canvas_noise_r" in f
    assert "canvas_noise_g" in f
    assert "canvas_noise_b" in f
    assert "canvas_noise_a" in f
