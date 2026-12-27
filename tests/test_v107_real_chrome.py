"""v0.12.107 — prefer real Google Chrome over Playwright-Chromium.

Chef's exact finding: "amader browser e open hoy but ads nai, but
Chrome/Firefox/mobile browser e ads valo show kore. Even other sites'
Adsterra ads amader browser e show kore na."

Root cause: Playwright-Chromium binary differs from Google Chrome at
native level (component versions, font sets, WebGL extensions). Ad
bot detection (Adsterra, DataDome, Akamai) fingerprints the binary,
not JS, so our 2000+ line stealth script can't fix it.

Real fix: use Playwright's channel="chrome" option to launch the
REAL Chrome binary installed on chef's PC.
"""
import pathlib


def test_controller_prefers_chrome_channel():
    body = pathlib.Path(
        "src/ghosttraffic/browser/controller.py").read_text()
    # v0.12.111 — channel is now picked per-profile via channel_picker,
    # may be "chrome", "msedge", or "chrome-beta"
    assert 'launch_kw["channel"] = chosen_channel' in body or \
           'launch_kw["channel"] = "chrome"' in body, (
        "Controller must set channel when GT_USE_CHROME is on")
    assert "pick_channel" in body or '"chrome"' in body


def test_gt_use_chrome_defaults_on():
    body = pathlib.Path(
        "src/ghosttraffic/browser/controller.py").read_text()
    # Default must be "1" so chef gets real Chrome without toggling
    assert 'GT_USE_CHROME", "1"' in body, (
        "GT_USE_CHROME must default to '1' (on) so chef gets real Chrome")


def test_fallback_on_chrome_not_found():
    """If GT_USE_CHROME=1 but Chrome is not installed, must fall back
    to Chromium rather than crash the session."""
    body = pathlib.Path(
        "src/ghosttraffic/browser/controller.py").read_text()
    assert "falling back to Chromium" in body, (
        "Must fall back to Chromium when Chrome launch fails")
    assert 'launch_kw.pop("channel"' in body, (
        "Fallback must remove channel kw before retry")


def test_env_var_recognized_in_settings():
    body = pathlib.Path(
        "src/ghosttraffic/api/settings_routes.py").read_text()
    assert '"GT_USE_CHROME"' in body, (
        "GT_USE_CHROME must be in settings _KNOWN_KEYS")
