"""v0.12.177 — fix worker navigator.languages contradiction.

Chef's Sentinel report 2027-01-01 12:59 (visit 18):
  verdict: Suspicious 50
  reason: "Browser contradicts itself in a background worker +50"
  detail: "Background worker says: languages: en-US"

Main page: languages: "fr-CA" (from accept-language header).
Worker: languages: "en-US" (default Chromium).

Root cause: Chromium's --lang flag only sets the UI language. For
navigator.languages in ALL contexts (main, iframe, worker, service
worker) we need --accept-lang, which workers inherit from the
renderer process at creation time.
"""
from __future__ import annotations

import pathlib


def test_launcher_passes_accept_lang():
    src = pathlib.Path(
        "src/ghosttraffic/browser/launcher.py"
    ).read_text(encoding="utf-8")
    assert '"--accept-lang=' in src or "'--accept-lang=" in src


def test_accept_lang_uses_profile_languages():
    src = pathlib.Path(
        "src/ghosttraffic/browser/launcher.py"
    ).read_text(encoding="utf-8")
    # The flag value must come from profile.languages (the source
    # of truth). Assert we're reading the profile attribute.
    start = src.find("--accept-lang")
    window = src[max(0, start - 500):start + 200]
    assert "profile.languages" in window or "_langs" in window


def test_lang_flag_still_present():
    """Keep --lang for Chrome's UI language (doesn't hurt)."""
    src = pathlib.Path(
        "src/ghosttraffic/browser/launcher.py"
    ).read_text(encoding="utf-8")
    assert '--lang={profile.languages[0]}' in src \
        or "--lang=" in src


def test_launch_args_integration():
    """Profile with fr-CA must produce --accept-lang=fr-CA in args."""
    import sys
    sys.path.insert(0, "src")
    from ghosttraffic.browser.launcher import launch_args
    from types import SimpleNamespace
    from ghosttraffic.db.models import DeviceType
    profile = SimpleNamespace(
        languages=["fr-CA", "fr", "en"],
        accept_language="fr-CA,fr;q=0.9",
        device_type=DeviceType.mobile,
        screen_width=360, screen_height=800,
        timezone="America/Toronto",
        user_agent="Mozilla/5.0 ...",
    )
    args = launch_args(profile)
    joined = " ".join(args)
    assert "--accept-lang=fr-CA" in joined
    # All three languages should appear in the flag so
    # navigator.languages returns the full list.
    assert "fr-CA,fr,en" in joined
