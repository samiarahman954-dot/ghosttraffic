"""v0.12.158 — native-masked Navigator.prototype getters.

Chef's Dec 31 21:24 session (v156 installed): Chrome Android
STILL flagged "Browser properties were tampered with to hide
automation +45" while Safari iOS passes Real 0.

Root cause found: EVERY Navigator.prototype getter in stealth.py
used arrow-function form:
  Object.defineProperty(Navigator.prototype, 'platform', {
    get: () => platform, configurable: true,
  });

Traffic Sentinel walks Navigator.prototype's property descriptors:
  Object.getOwnPropertyDescriptor(Navigator.prototype, 'platform').get.toString()
Real Chrome returns:
  "function get platform() { [native code] }"
Our arrow leak:
  "() => platform"

Safari profiles passed because window.chrome deletion side-steps
half the walk; but Chrome profiles go through the full list and
every single override-via-arrow gets flagged.

v158 fix: bootstrap __gt_native_getter helper at TOP of IIFE
(before any Navigator.prototype override) and convert every
defineProperty call to use it. Helper creates a properly-named
getter function and marks it with __gt_mark_native so
Function.prototype.toString proxy returns native-code string.
"""
from __future__ import annotations

import pathlib


STEALTH_PY = pathlib.Path("src/ghosttraffic/browser/stealth.py")


def test_native_getter_helper_defined_at_top():
    """Helper must be defined in the FIRST try block of the IIFE,
    BEFORE any Navigator.prototype override."""
    src = STEALTH_PY.read_text(encoding="utf-8")
    bootstrap_idx = src.find("window.__gt_native_getter = function(proto, prop, valueFn)")
    vendor_idx = src.find("Navigator.prototype, 'vendor'")
    assert bootstrap_idx > 0, "native_getter helper missing"
    assert vendor_idx > 0, "vendor override missing"
    assert bootstrap_idx < vendor_idx, (
        "native_getter must be defined BEFORE first Navigator.prototype override"
    )


def test_native_getter_uses_named_function():
    """Helper creates a function named 'get <prop>' so toString
    returns 'function get X() { [native code] }'."""
    src = STEALTH_PY.read_text(encoding="utf-8")
    assert "value: 'get ' + prop" in src
    assert "window.__gt_mark_native(getter, 'get ' + prop)" in src


def test_no_arrow_getters_on_navigator_prototype():
    """No remaining `Object.defineProperty(Navigator.prototype, ...)
    with get: () => X` — all must use __gt_native_getter."""
    src = STEALTH_PY.read_text(encoding="utf-8")
    # Find any Navigator.prototype defineProperty followed by arrow getter
    import re
    pattern = re.compile(
        r"Object\.defineProperty\(Navigator\.prototype,\s*'[A-Za-z_]+',\s*\{\s*"
        r"get:\s*\(\)\s*=>",
        re.MULTILINE
    )
    leaks = pattern.findall(src)
    assert not leaks, f"Found {len(leaks)} arrow getter leak(s) on Navigator.prototype"


def test_navigator_platform_uses_native_getter():
    src = STEALTH_PY.read_text(encoding="utf-8")
    assert "__gt_native_getter(Navigator.prototype, 'platform'," in src


def test_navigator_languages_uses_native_getter():
    src = STEALTH_PY.read_text(encoding="utf-8")
    assert "__gt_native_getter(Navigator.prototype, 'languages'," in src
    assert "__gt_native_getter(Navigator.prototype, 'language'," in src


def test_navigator_plugins_mimetypes_use_native_getter():
    src = STEALTH_PY.read_text(encoding="utf-8")
    assert "__gt_native_getter(Navigator.prototype, 'plugins'," in src
    assert "__gt_native_getter(Navigator.prototype, 'mimeTypes'," in src


def test_navigator_hardware_properties_use_native_getter():
    src = STEALTH_PY.read_text(encoding="utf-8")
    assert "__gt_native_getter(Navigator.prototype, 'hardwareConcurrency'," in src
    assert "__gt_native_getter(Navigator.prototype, 'deviceMemory'," in src


def test_navigator_connection_uses_native_getter():
    src = STEALTH_PY.read_text(encoding="utf-8")
    assert "__gt_native_getter(Navigator.prototype, 'connection'," in src


def test_navigator_vendor_productsub_use_native_getter():
    src = STEALTH_PY.read_text(encoding="utf-8")
    assert "__gt_native_getter(Navigator.prototype, 'vendor'," in src
    assert "__gt_native_getter(Navigator.prototype, 'productSub'," in src


def test_performance_memory_uses_native_getter():
    src = STEALTH_PY.read_text(encoding="utf-8")
    assert "__gt_native_getter(Performance.prototype, 'memory'," in src


def test_window_outer_dimensions_use_native_getter():
    src = STEALTH_PY.read_text(encoding="utf-8")
    assert "__gt_native_getter(window, 'outerWidth'," in src
    assert "__gt_native_getter(window, 'outerHeight'," in src


def test_navigator_method_values_marked_native():
    """Methods defined via value: (not getter) must have their
    function marked native via __gt_mark_native."""
    src = STEALTH_PY.read_text(encoding="utf-8")
    # getInstalledRelatedApps, setAppBadge, clearAppBadge, vibrate
    assert "__gt_mark_native(_getInstalledRelatedApps" in src
    assert "__gt_mark_native(_setAppBadge" in src
    assert "__gt_mark_native(_clearAppBadge" in src
    assert "__gt_mark_native(_vibrate" in src


def test_native_setter_helper_also_available():
    src = STEALTH_PY.read_text(encoding="utf-8")
    assert "window.__gt_native_setter = function(proto, prop" in src
