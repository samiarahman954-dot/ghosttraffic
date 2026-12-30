"""v0.12.145 — webdriver-getter leak fix.

Chef's Traffic Sentinel report (Dec 30) showed 100% of iPhone sessions
flagged as Bot. Reason: "Browser properties were tampered with to hide
automation. Changed: webdriver-getter" = +45 pt per session.

Our stealth.py had:
    Object.defineProperty(Navigator.prototype, 'webdriver', {
        get: () => undefined, configurable: true,
    });

This CREATES a descriptor on Navigator.prototype, which detectors catch
with Object.getOwnPropertyDescriptor(). Real browsers don't have the
webdriver property on the prototype at all.

Patchright handles navigator.webdriver = undefined at the kernel level
(DevTools Protocol setting). Our JS override was redundant AND created
the detectable leak.

Fix: delete any existing webdriver property, rely on patchright's
native-level hide. No descriptor = no leak.
"""
import pathlib
import re


def _stealth_src():
    p = pathlib.Path(__file__).parent.parent / "src" / "ghosttraffic" / "browser" / "stealth.py"
    return p.read_text()


def test_no_defineproperty_for_webdriver():
    """v145: no Object.defineProperty on Navigator.prototype.webdriver."""
    src = _stealth_src()
    # Must NOT contain the leaky pattern
    pattern = re.compile(
        r"Object\.defineProperty\(\s*Navigator\.prototype\s*,\s*['\"]webdriver['\"]",
        re.MULTILINE,
    )
    matches = pattern.findall(src)
    assert not matches, (
        f"v145 regression: found {len(matches)} Object.defineProperty for "
        "webdriver — this creates webdriver-getter leak"
    )


def test_uses_delete_instead():
    """v145 must use `delete Navigator.prototype.webdriver`."""
    src = _stealth_src()
    assert "delete Navigator.prototype.webdriver" in src, (
        "v145: must delete webdriver property, not override with getter"
    )


def test_datacenter_tokens_include_chef_leaked_asns():
    """Canary must reject PacketHub + GSL Networks (the ASNs that
    leaked datacenter IPs to chef's Dec 30 sessions)."""
    import ghosttraffic.proxies.canary as canary
    tokens_lower = [t.lower() for t in canary.DATACENTER_TOKENS]
    assert any("packethub" in t for t in tokens_lower), (
        "PacketHub ASN not in datacenter tokens — chef got IP from this ASN"
    )
    assert any("gsl" in t for t in tokens_lower), (
        "GSL Networks ASN not in datacenter tokens"
    )


def test_canary_flags_packethub():
    """_looks_datacenter must flag PacketHub ASN."""
    from ghosttraffic.proxies.canary import _looks_datacenter
    assert _looks_datacenter("PacketHub S.A. AS147049")
    assert _looks_datacenter("GSL Networks Pty LTD AS137409")
