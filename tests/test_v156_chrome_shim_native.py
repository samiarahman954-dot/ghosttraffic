"""v0.12.156 — chrome shim toString leak fix.

Chef's Dec 31 15:13 Traffic Sentinel visits showed ALL Chrome
Android sessions flagged "Browser properties were tampered with
to hide automation +45" while Safari iOS sessions passed Real 0.

Root cause: our window.chrome shim used arrow functions:
  chromeShim.runtime.sendMessage = () => {}
  chromeShim.app.getDetails = () => null
  chromeShim.webstore.install = () => {}
  Permissions.prototype.query = function(p) {...}

Detectors call .toString() on these:
  window.chrome.runtime.sendMessage.toString()
    → "() => {}"  ← leaks!
Real Chrome returns:
  → "function sendMessage() { [native code] }"

Fix: wrap every chrome shim method in __gt_mark_native so
Function.prototype.toString proxy returns "[native code]" format.
"""
from __future__ import annotations

import pathlib


STEALTH_PY = pathlib.Path("src/ghosttraffic/browser/stealth.py")


def test_chrome_runtime_send_message_marked_native():
    src = STEALTH_PY.read_text(encoding="utf-8")
    # Must use named function wrapped in mkNative
    assert 'chromeShim.runtime.sendMessage = mkNative(' in src
    # Old arrow form must be gone
    assert "sendMessage: () => {}" not in src


def test_chrome_runtime_connect_marked_native():
    src = STEALTH_PY.read_text(encoding="utf-8")
    assert 'chromeShim.runtime.connect = mkNative(' in src
    # Old arrow form gone
    assert "connect: () => ({ onMessage:" not in src


def test_chrome_load_times_marked_native():
    src = STEALTH_PY.read_text(encoding="utf-8")
    assert 'chromeShim.loadTimes = mkNative(' in src
    assert "chromeShim.loadTimes = () => ltimes" not in src


def test_chrome_csi_marked_native():
    src = STEALTH_PY.read_text(encoding="utf-8")
    assert 'chromeShim.csi = mkNative(' in src


def test_chrome_app_methods_marked_native():
    src = STEALTH_PY.read_text(encoding="utf-8")
    assert 'chromeShim.app.getDetails = mkNative(' in src
    assert 'chromeShim.app.getIsInstalled = mkNative(' in src
    assert 'chromeShim.app.runningState = mkNative(' in src
    # Old arrows gone
    assert "getDetails: () => null" not in src
    assert "runningState: () => 'cannot_run'" not in src


def test_chrome_webstore_marked_native():
    src = STEALTH_PY.read_text(encoding="utf-8")
    assert 'chromeShim.webstore = {' in src
    assert 'install: mkNative(' in src
    # Old webstore arrows gone
    assert "install: () => {}" not in src


def test_permissions_query_marked_native():
    src = STEALTH_PY.read_text(encoding="utf-8")
    assert "window.__gt_mark_native(patchedQuery, 'query')" in src
    # The old unmarked override must be gone
    assert "Permissions.prototype.query = function(p) {" not in src


def test_mk_native_helper_defined():
    src = STEALTH_PY.read_text(encoding="utf-8")
    assert "const mkNative = (name, fn) => {" in src


def test_mk_listener_pattern_native():
    """Event listener sub-objects (onInstallStageChanged etc.)
    also need their methods marked native."""
    src = STEALTH_PY.read_text(encoding="utf-8")
    assert "mkListener = (name) => ({" in src
    assert "addListener: mkNative(" in src
