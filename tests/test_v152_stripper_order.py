"""v0.12.152 — sec_ch_ua_stripper registration order fix.

Chef's Dec 31 Traffic Sentinel data showed sec-ch-ua headers
present on his Safari iOS session (chrome:true fingerprint).
Root cause: Playwright fires route handlers in REVERSE registration
order. Stripper was registered FIRST, resource_blocker SECOND →
resource_blocker ran first, called continue_() without stripping
headers → request hit network with sec-ch-ua still set.

Fix: swap order — resource_blocker first (runs last), stripper
second (runs first). Stripper modifies headers, chains to
resource_blocker, both see correctly stripped request.
"""
from __future__ import annotations

import pathlib


CTRL_PY = pathlib.Path("src/ghosttraffic/browser/controller.py")


def test_stripper_registered_after_resource_blocker():
    """Stripper MUST be after resource_blocker so it fires first
    (Playwright: last registered = first to run)."""
    src = CTRL_PY.read_text(encoding="utf-8")
    sb_pos = src.find("sec_ch_ua_stripper.install(ctx, profile)")
    rb_pos = src.find("resource_blocker.install(")
    assert sb_pos > 0 and rb_pos > 0
    # stripper.install() line must come AFTER resource_blocker.install() line
    assert sb_pos > rb_pos, (
        "sec_ch_ua_stripper must be registered AFTER resource_blocker "
        "so it fires first in Playwright's reverse-order handler chain.")


def test_stripper_install_is_still_called_unconditionally():
    """Stripper runs for every context — no-op check is inside install()."""
    src = CTRL_PY.read_text(encoding="utf-8")
    # Make sure we always call stripper.install, not conditionally
    assert "await sec_ch_ua_stripper.install(ctx, profile)" in src


def test_resource_blocker_still_gated_by_mode():
    """Resource_blocker only runs if resource_block_mode != 'off'."""
    src = CTRL_PY.read_text(encoding="utf-8")
    assert 'self.resource_block_mode != "off"' in src
