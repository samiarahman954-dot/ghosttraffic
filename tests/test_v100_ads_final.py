"""v0.12.100 — the REAL ad fix.

v99 missed one critical flag: `PrivacySandboxAdsAPIs` was in the
FIRST --disable-features= block (line 14-15), separate from the one
I fixed in v99 (line 88-90). This umbrella flag turns off Attribution,
Topics, Fledge together — chef's ads still didn't render even after
v99 because this one still disabled them.

Also added Monetag rotating serving domains (quge5.com, uplcm.com,
etc) chef is testing next.
"""
import pathlib
import sys
sys.path.insert(0, "src")


def test_privacy_sandbox_ads_apis_not_disabled():
    """EVERY --disable-features= in launcher.py must NOT contain
    PrivacySandboxAdsAPIs."""
    body = pathlib.Path("src/ghosttraffic/browser/launcher.py").read_text(encoding="utf-8")
    # Find every --disable-features= line (and its continuation)
    # and check none contain PrivacySandboxAdsAPIs
    assert "PrivacySandboxAdsAPIs" not in body, (
        "PrivacySandboxAdsAPIs is Chrome's umbrella flag for ad APIs. "
        "Disabling it (anywhere in launcher.py) breaks Adsterra, AdSense, "
        "Monetag — ANY ad network that uses Privacy Sandbox APIs."
    )


def test_isolate_origins_still_disabled():
    """We keep IsolateOrigins/site-per-process/AutomationControlled
    disabled — those are stealth-critical, unrelated to ads."""
    body = pathlib.Path("src/ghosttraffic/browser/launcher.py").read_text(encoding="utf-8")
    assert "IsolateOrigins" in body
    assert "AutomationControlled" in body


def test_monetag_domains_purged_v179():
    """v0.12.179 — chef ordered Monetag removal. Monetag's auto-
    redirect popunders were hijacking publisher tabs; no longer
    recognised as ad traffic."""
    from ghosttraffic.browser.resource_blocker import AD_NETWORK_HOSTS
    assert "quge5.com" not in AD_NETWORK_HOSTS
    assert "uplcm.com" not in AD_NETWORK_HOSTS
    assert "monetag.com" not in AD_NETWORK_HOSTS


def test_monetag_rotating_siblings_purged_v179():
    from ghosttraffic.browser.resource_blocker import AD_NETWORK_HOSTS
    for d in ("moutsamsamin.com", "disorderstatus.ru", "kardmanav.com",
              "srvtrck.com", "paxoben.com", "geviphone.com",
              "clcktrck.me"):
        assert d not in AD_NETWORK_HOSTS, \
            f"{d} still in allowlist — Monetag purge incomplete"


def test_all_disable_features_blocks_scanned_for_ad_apis():
    """There should be NO ad-related feature in ANY --disable-features
    directive. v100 is the policy guardrail — every ad API name is
    forbidden in the whole file."""
    body = pathlib.Path("src/ghosttraffic/browser/launcher.py").read_text(encoding="utf-8")
    # Check comments are fine (they can reference these names), only
    # check the --disable-features= directives themselves
    disable_sections = []
    lines = body.split("\n")
    in_tuple = False
    for i, line in enumerate(lines):
        if "CHROME_FLAGS_BASE" in line or "RAM_LITE_EXTRAS" in line:
            in_tuple = True
            continue
        if in_tuple and line.strip() == ")":
            in_tuple = False
            continue
        if in_tuple and "--disable-features=" in line:
            # Collect this line + continuations
            j = i
            collected = line
            while j + 1 < len(lines) and lines[j+1].strip().startswith('"') \
                  and "--" not in lines[j+1]:
                collected += " " + lines[j+1]
                j += 1
            disable_sections.append(collected)
    joined = " ".join(disable_sections)
    forbidden = [
        "PrivacySandboxAdsAPIs",
        "AttributionReporting",
        "BrowsingTopics",
        "FledgeInterestGroupAPI",
        "InterestGroupStorage",
    ]
    for feat in forbidden:
        assert feat not in joined, (
            f"{feat} found in --disable-features= — breaks ads")
