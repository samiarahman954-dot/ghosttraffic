"""v0.12.180 — vault hard-bans non-Chromium profiles at acquire time.

Chef's Sentinel visit 2 (2027-01-02 03:35):
  Bot 100
  "Browser engine does not match the claimed browser or version +50"
    Claims Safari 17.6, engine is Chrome
  "Graphics chip cannot belong to the claimed device +45"
    Claims macOS, graphics: NVIDIA RTX 3060 D3D11
  "This browser was caught as a bot before +40"

A Safari profile was acquired for the session despite v171's config
removal, v175's housekeep retirement, and v178's country-mix remap.
Whatever path leaked it, the fix has to hold at the acquire boundary:
the vault must NEVER return a profile whose browser is not Chromium.
"""
from __future__ import annotations

import pathlib
import sys


def _ensure_path():
    if "src" not in sys.path:
        sys.path.insert(0, "src")


def test_vault_filter_excludes_non_chromium():
    src = pathlib.Path(
        "src/ghosttraffic/profiles/vault.py"
    ).read_text(encoding="utf-8")
    assert "Profile.browser.notin_" in src
    # All three must be on the ban list
    assert "_BF.safari" in src
    assert "_BF.safari_ios" in src
    assert "_BF.firefox" in src


def test_vault_filter_is_in_acquire_conds():
    """The filter must live in the acquire conditions list (not in
    some separate helper that could be skipped)."""
    src = pathlib.Path(
        "src/ghosttraffic/profiles/vault.py"
    ).read_text(encoding="utf-8")
    start = src.find("conds = [")
    end = src.find("]", start)
    block = src[start:end]
    assert "browser.notin_" in block


def test_vault_acquire_signature_unchanged():
    """Defensive: no callers need to know about the new filter."""
    _ensure_path()
    import inspect
    from ghosttraffic.profiles.vault import ProfileVault
    sig = inspect.signature(ProfileVault.acquire)
    expected = {"worker_id", "state", "country", "device_type"}
    assert expected == set(sig.parameters.keys()) - {"self"}


def test_v175_housekeep_still_retires_webkit():
    """v175's lazy retirement still wired; the vault filter is an
    extra line of defence, not a replacement."""
    src = pathlib.Path(
        "src/ghosttraffic/scheduler/maintenance.py"
    ).read_text(encoding="utf-8")
    assert "BrowserFamily.safari_ios" in src
    assert "ProfileState.retired" in src
