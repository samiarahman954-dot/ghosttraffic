"""v0.12.159 — LEAN path native-masked getters (ACTUAL production path).

Chef installed v156 + v158 but Chrome Android STILL flagged
"Browser properties were tampered with to hide automation +45"
on Dec 31 21:24.

Root cause (discovered in v158 runtime verify):
  GT_USE_CHROME=1 (DEFAULT) → build_init_script() returns
  _build_lean_init_script(), NOT the big _STEALTH_TEMPLATE. The
  lean path injects full_spoof.py + hw_variance.py code, both of
  which had arrow-function getters on Navigator.prototype.

v158 fixes to _STEALTH_TEMPLATE were DEAD CODE in production.

v159 fixes REAL production path:
  1. _build_lean_init_script() now installs __gt_mark_native +
     __gt_native_getter helpers at the top of its output script
  2. hw_variance.py uses __gt_native_getter for
     hardwareConcurrency + deviceMemory
  3. full_spoof.py uses __gt_native_getter for userAgent,
     appVersion, userAgentData, platform, pdfViewerEnabled,
     maxTouchPoints; uses __gt_mark_native for share/canShare
     value-methods + usb sub-methods.
"""
from __future__ import annotations

import os
import pathlib


STEALTH_PY = pathlib.Path("src/ghosttraffic/browser/stealth.py")
FULL_SPOOF_PY = pathlib.Path("src/ghosttraffic/browser/full_spoof.py")
HW_VARIANCE_PY = pathlib.Path("src/ghosttraffic/browser/hw_variance.py")


def test_lean_init_script_installs_mark_native_helper():
    src = STEALTH_PY.read_text(encoding="utf-8")
    # The helper setup must be inside _build_lean_init_script's template
    lean_fn_start = src.find("def _build_lean_init_script")
    lean_fn_end = src.find("\ndef ", lean_fn_start + 10)
    lean_body = src[lean_fn_start:lean_fn_end if lean_fn_end > 0 else len(src)]
    assert "window.__gt_mark_native = function" in lean_body
    assert "window.__gt_native_getter = function" in lean_body


def test_hw_variance_uses_native_getter():
    src = HW_VARIANCE_PY.read_text(encoding="utf-8")
    assert "__gt_native_getter(Navigator.prototype, 'hardwareConcurrency'" in src
    assert "__gt_native_getter(Navigator.prototype, 'deviceMemory'" in src
    # Old arrow form gone
    assert "get: () => %(cores)d" not in src
    assert "get: () => %(mem)d" not in src


def test_full_spoof_ua_uses_native_getter():
    src = FULL_SPOOF_PY.read_text(encoding="utf-8")
    assert "__gt_native_getter(Navigator.prototype, 'userAgent'" in src
    assert "__gt_native_getter(Navigator.prototype, 'appVersion'" in src
    # Old arrow form gone
    assert "get: () => _spoof_ua, configurable" not in src


def test_full_spoof_userAgentData_uses_native_getter():
    src = FULL_SPOOF_PY.read_text(encoding="utf-8")
    assert "__gt_native_getter(Navigator.prototype, 'userAgentData'" in src
    # Must handle both branches (Safari=undefined, Chrome=full object)
    assert src.count("__gt_native_getter(Navigator.prototype, 'userAgentData'") >= 2


def test_full_spoof_platform_uses_native_getter():
    src = FULL_SPOOF_PY.read_text(encoding="utf-8")
    assert "__gt_native_getter(Navigator.prototype, 'platform'" in src


def test_full_spoof_pdf_viewer_uses_native_getter():
    src = FULL_SPOOF_PY.read_text(encoding="utf-8")
    assert "__gt_native_getter(Navigator.prototype, 'pdfViewerEnabled'" in src


def test_full_spoof_max_touch_points_uses_native_getter():
    src = FULL_SPOOF_PY.read_text(encoding="utf-8")
    assert "__gt_native_getter(Navigator.prototype, 'maxTouchPoints'" in src


def test_full_spoof_share_canShare_marked_native():
    """Methods defined via value: must have their function marked
    native via __gt_mark_native."""
    src = FULL_SPOOF_PY.read_text(encoding="utf-8")
    assert "__gt_mark_native(_shareFn" in src
    assert "__gt_mark_native(_canShareFn" in src


def test_full_spoof_usb_methods_marked_native():
    src = FULL_SPOOF_PY.read_text(encoding="utf-8")
    assert "__gt_native_getter(Navigator.prototype, 'usb'" in src
    # All 4 sub-methods marked
    assert "__gt_mark_native(" in src and "getDevices" in src
    assert "requestDevice" in src


def test_no_arrow_getters_in_full_spoof():
    """Verify no remaining `get: () =>` arrow getter patterns in
    full_spoof.py (they would rebuild in rendered script)."""
    src = FULL_SPOOF_PY.read_text(encoding="utf-8")
    import re
    leaks = re.findall(
        r"Object\.defineProperty\([^,]+,\s*'[^']+',\s*\{\s*get:\s*\(\)\s*=>",
        src
    )
    assert not leaks, f"full_spoof.py has {len(leaks)} arrow getter leak(s)"


def test_runtime_lean_script_has_helpers():
    """Build a REAL stealth script from a real Chrome mobile profile
    and verify the helpers are present (not just test-file patterns)."""
    import sys
    sys.path.insert(0, 'src')
    os.environ['DATABASE_URL'] = 'sqlite:///:memory:'
    os.environ['GT_USE_CHROME'] = '1'

    from ghosttraffic.db.models import Base, Profile
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    eng = create_engine('sqlite:///:memory:')
    Base.metadata.create_all(eng)
    SessionLocal = sessionmaker(bind=eng)

    from ghosttraffic.profiles.generator import ProfileGenerator
    from ghosttraffic.profiles.vault import ProfileVault
    from ghosttraffic.browser import stealth, fingerprint

    gen = ProfileGenerator(seed=42)
    blueprints = gen.generate_many(30)
    chrome_bps = [b for b in blueprints if b.browser == 'chrome_android']
    assert chrome_bps, "need at least one Chrome Android blueprint"

    with SessionLocal() as s:
        v = ProfileVault(s)
        v.bulk_create(chrome_bps[:1])
        s.commit()
        p = s.query(Profile).first()

    fp = fingerprint.derive(p)
    script = stealth.build_init_script(p, fp)

    # Helpers present in RENDERED production script
    assert "__gt_mark_native = function" in script
    assert "__gt_native_getter = function" in script
    # Full_spoof.py converted sites appear in rendered script
    assert "__gt_native_getter(Navigator.prototype, 'userAgent'" in script
    assert "__gt_native_getter(Navigator.prototype, 'platform'" in script
    # hw_variance.py converted sites appear
    assert "__gt_native_getter(Navigator.prototype, 'hardwareConcurrency'" in script
    assert "__gt_native_getter(Navigator.prototype, 'deviceMemory'" in script
    # No arrow leaks survive into rendered script
    import re
    leaks = re.findall(
        r"Object\.defineProperty\(Navigator\.prototype,\s*'[^']+',\s*\{\s*get:\s*\(\)\s*=>",
        script
    )
    assert not leaks, f"Rendered script has {len(leaks)} arrow getter leak(s)"


def test_runtime_helper_defined_before_use():
    """In the rendered lean script, __gt_native_getter definition
    MUST appear before its first use. Otherwise ReferenceError."""
    import sys
    sys.path.insert(0, 'src')
    os.environ['DATABASE_URL'] = 'sqlite:///:memory:'
    os.environ['GT_USE_CHROME'] = '1'

    from ghosttraffic.db.models import Base, Profile
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    eng = create_engine('sqlite:///:memory:')
    Base.metadata.create_all(eng)
    SessionLocal = sessionmaker(bind=eng)

    from ghosttraffic.profiles.generator import ProfileGenerator
    from ghosttraffic.profiles.vault import ProfileVault
    from ghosttraffic.browser import stealth, fingerprint

    gen = ProfileGenerator(seed=42)
    blueprints = gen.generate_many(30)
    chrome_bps = [b for b in blueprints if b.browser == 'chrome_android']

    with SessionLocal() as s:
        v = ProfileVault(s)
        v.bulk_create(chrome_bps[:1])
        s.commit()
        p = s.query(Profile).first()

    fp = fingerprint.derive(p)
    script = stealth.build_init_script(p, fp)
    helper_def = script.find("window.__gt_native_getter = function(proto")
    # Find first REAL use (skip comment example lines)
    first_real_use = -1
    idx = 0
    while True:
        idx = script.find("__gt_native_getter(Navigator.prototype,", idx + 1)
        if idx < 0: break
        line_start = script.rfind("\n", 0, idx) + 1
        if not script[line_start:idx].strip().startswith("//"):
            first_real_use = idx
            break
    assert helper_def > 0, "helper definition not in rendered script"
    assert first_real_use > 0, "no real native_getter usage in rendered script"
    assert helper_def < first_real_use, (
        f"Helper defined at {helper_def} but first used at {first_real_use}"
        " — would cause ReferenceError"
    )
