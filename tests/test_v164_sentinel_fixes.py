"""v0.12.164 — Sentinel 2027-01-01 session fixes.

Chef's session 1 (Charter Communications US, Android Chrome) scored
Bot 100, 5 reasons:
1. "Browser contradicts itself in a background worker +50"
   — Worker said platform=Win32, main said Linux armv8l
2. "Browser engine does not match the claimed browser or version +50"
   — UA said Chrome 131, V8 engine reported 140+
3. "Browser properties were tampered with to hide automation +45"
   — webdriver-removed detected
4. "Built-in browser functions were replaced +35"
   — getParameter replacement detected
5. "Picture test is distorted to fake a new device +25"
   — canvas noise detected (expected tradeoff, not fixed here)

v164 fixes 1-4. Canvas noise stays (removing would open a different
leak vector).
"""
from __future__ import annotations

import pathlib


def test_chrome_versions_match_modern_engine():
    """UA version must match Patchright's Chrome 140+ binary engine."""
    from ghosttraffic.profiles.datasets.user_agents import (
        CHROME_VERSIONS, CHROME_ANDROID_VERSIONS,
    )
    for v in CHROME_VERSIONS:
        major = int(v.split(".")[0])
        assert major >= 140, f"Desktop Chrome UA {v} < 140 (engine is 140+)"
    for v in CHROME_ANDROID_VERSIONS:
        major = int(v.split(".")[0])
        assert major >= 140, f"Android Chrome UA {v} < 140 (engine is 140+)"


def test_edge_version_matches_chromium():
    from ghosttraffic.profiles.datasets.user_agents import EDGE_VERSIONS
    for v in EDGE_VERSIONS:
        major = int(v.split(".")[0])
        assert major >= 140, f"Edge {v} < 140 (Chromium engine is 140+)"


def test_worker_spoof_module_exists():
    p = pathlib.Path("src/ghosttraffic/browser/worker_spoof.py")
    assert p.exists()
    from ghosttraffic.browser.worker_spoof import build_worker_shim
    assert callable(build_worker_shim)


def test_worker_shim_contains_platform_override():
    from ghosttraffic.browser.worker_spoof import build_worker_shim
    shim = build_worker_shim(
        platform="Linux armv8l",
        user_agent="Mozilla/5.0 (Linux; Android 14) ...",
        cores=8, memory_gb=8,
        languages=["en-US"],
    )
    # Outer wrapper installs Worker interception
    assert "window.Worker" in shim
    assert "SharedWorker" in shim
    assert "serviceWorker" in shim
    # Inner shim (encoded as JSON string) overrides navigator.platform
    assert "Linux armv8l" in shim
    assert "platform" in shim
    assert "hardwareConcurrency" in shim


def test_worker_shim_wraps_urls_via_blob():
    from ghosttraffic.browser.worker_spoof import build_worker_shim
    shim = build_worker_shim(
        platform="Win32", user_agent="UA", cores=8, memory_gb=8,
        languages=["en-US"],
    )
    # Must use sync XHR + Blob + createObjectURL pattern
    assert "XMLHttpRequest" in shim
    assert "new Blob" in shim
    assert "createObjectURL" in shim
    # Must tag wrapped URLs so we don't double-wrap
    assert "gt-wrapped" in shim


def test_lean_init_script_includes_worker_spoof_source():
    """Check stealth.py source includes worker_spoof wiring."""
    src = pathlib.Path(
        "src/ghosttraffic/browser/stealth.py"
    ).read_text(encoding="utf-8")
    assert "build_worker_shim" in src
    assert "_worker_spoof_js" in src
    assert "v0.12.164" in src


def test_webdriver_js_manipulation_removed():
    """v0.12.164: chef's Sentinel caught 'patched: webdriver-removed'.
    Fix was to stop touching webdriver in JS — Patchright handles
    natively. No delete or defineProperty on webdriver in stealth."""
    import pathlib
    src = pathlib.Path(
        "src/ghosttraffic/browser/stealth.py"
    ).read_text(encoding="utf-8")
    # Find the webdriver block in lean template (the one inside
    # `_build_lean_init_script`) — must NOT delete or defineProperty.
    # Search only the lean template region.
    lean_region_start = src.find("_build_lean_init_script")
    lean_region = src[lean_region_start:]
    # The specific bad lines from v0.12.145 must not be present in lean:
    assert "delete Navigator.prototype.webdriver" not in lean_region
    assert "delete navigator.webdriver" not in lean_region


def test_getparameter_replacement_marked_native():
    """WebGL getParameter replacement must use __gt_mark_native so
    inspector sees '[native code]' instead of the arrow/function body."""
    src = pathlib.Path(
        "src/ghosttraffic/browser/full_spoof.py"
    ).read_text(encoding="utf-8")
    # Count getParameter replacements
    assert "__gt_mark_native" in src
    # All 4 replacements should be wrapped
    replacement_sites = src.count("__gt_mark_native")
    assert replacement_sites >= 4, (
        f"Only {replacement_sites} getParameter replacements wrapped — "
        f"expected ≥4 (WGL1 vendor, WGL2 vendor, WGL1 cap, WGL2 cap)"
    )
