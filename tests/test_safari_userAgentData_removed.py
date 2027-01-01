"""Regression: Safari/iOS/Firefox profiles must have
navigator.userAgentData removed from JS scope. SitePulse caught
"Chromium 161" leaking under Safari UA on lemoratex.com despite the
v0.12.27 HTTP header strip — the JS API was still Chromium's native."""
from __future__ import annotations

from ghosttraffic.browser.stealth import _STEALTH_TEMPLATE


def test_safari_removes_user_agent_data_api():
    """The init script must delete navigator.userAgentData when
    PROFILE.ua_data is null (Safari/iOS/Firefox profiles)."""
    src = _STEALTH_TEMPLATE
    # The guard clause that runs for non-Chromium profiles.
    assert "if (!PROFILE.ua_data)" in src
    # It must set the getter to return undefined.
    assert "get: () => undefined" in src
    # Delete attempts on both the prototype and the instance.
    assert "delete Navigator.prototype.userAgentData" in src
    assert "delete navigator.userAgentData" in src


def test_chromium_still_injects_user_agent_data():
    """Chrome/Edge/Samsung profiles must still get the full override.
    v158 converted this site to __gt_native_getter for native toString."""
    src = _STEALTH_TEMPLATE
    assert "if (PROFILE.ua_data)" in src
    assert "__gt_native_getter(Navigator.prototype, 'userAgentData'" in src
    assert "getHighEntropyValues" in src
