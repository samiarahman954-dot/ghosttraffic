from __future__ import annotations

# v0.12.164 — chef's Traffic Sentinel (2027-01-01 03:44) flagged
# "Browser engine does not match the claimed browser or version"
# for score +50: "Claims to be: Chrome 131.0.6778.81, engine is:
# Chrome 140 or newer". Patchright's bundled chromium ships at
# Chrome 140+ but our UA dataset capped at 132. Engine-vs-UA gap
# = instant tell for Sentinel + every modern detector.
#
# Chrome release timeline (as of 2026-12): 140 stable, 141 beta,
# 142 canary. Real visitor mix skews to N and N-1, so stamp 140
# and 141 as the bulk, 142 as 10% leading-edge adopters.
CHROME_VERSIONS = ("140.0.7339.80", "140.0.7339.127", "141.0.7390.54",
                    "141.0.7390.76", "142.0.7440.49")
CHROME_ANDROID_VERSIONS = ("140.0.7339.80", "141.0.7390.76",
                            "141.0.7390.54", "142.0.7440.49")
SAFARI_IOS_VERSIONS = (
    # v0.12.131 — all modern iOS (15+) uses AppleWebKit/605.1.15.
    # The "Safari/604.1" at end-of-UA is a separate fixed string handled
    # in build_safari_ios_ua. Chef's SitePulse CSV caught iOS 17.0 UA
    # emitting AppleWebKit/604.1 (iOS 10/11 era) — instant flag.
    # Full range covers iPhone SE 3 (iOS 15+), iPhone 13/14 (iOS 16+),
    # iPhone 15/15 Pro (iOS 17+). Safari version MUST match iOS version.
    # v0.12.164 — added iOS 18.2/18.3 (current at Dec 2026).
    # Full list including 15.0/17.2 because device dataset maps some
    # iPhone models to specific iOS versions (see devices.py) — each
    # iOS version in devices.py MUST have a Safari-version match here.
    ("15.0", "605.1.15"), ("16.0", "605.1.15"),
    ("17.0", "605.1.15"), ("17.2", "605.1.15"),
    ("17.4", "605.1.15"), ("18.1", "605.1.15"),
    ("18.2", "605.1.15"), ("18.3", "605.1.15"),
)
SAFARI_MAC_VERSIONS = (
    ("17.6", "605.1.15"), ("18.0", "605.1.15"), ("18.2", "605.1.15"),
)
SAMSUNG_VERSIONS = ("25.0", "26.0", "27.0")
EDGE_VERSIONS = ("140.0.3485.42", "141.0.3537.57", "142.0.3595.22")
FIREFOX_VERSIONS = ("141.0", "142.0", "143.0")


def build_chrome_android_ua(os_version, model, chrome_ver):
    return (f"Mozilla/5.0 (Linux; Android {os_version}; {model}) "
            f"AppleWebKit/537.36 (KHTML, like Gecko) "
            f"Chrome/{chrome_ver} Mobile Safari/537.36")


def build_safari_ios_ua(os_version, safari_ver, webkit_ver):
    """v0.12.131 — real iOS UA has TWO different webkit-shaped values:
    - AppleWebKit/605.1.15  (actual WebKit version)
    - Safari/604.1          (always this fixed string, not WebKit version)

    Chef's SitePulse CSV caught us emitting "Safari/605.1.15" at end —
    no real iPhone has that. Real iOS always uses "Safari/604.1" at end.
    """
    v = os_version.replace(".", "_")
    return (f"Mozilla/5.0 (iPhone; CPU iPhone OS {v} like Mac OS X) "
            f"AppleWebKit/{webkit_ver} (KHTML, like Gecko) "
            f"Version/{safari_ver} Mobile/15E148 Safari/604.1")


def build_samsung_internet_ua(os_version, model, samsung_ver, chrome_ver):
    return (f"Mozilla/5.0 (Linux; Android {os_version}; {model}) "
            f"AppleWebKit/537.36 (KHTML, like Gecko) "
            f"SamsungBrowser/{samsung_ver} Chrome/{chrome_ver} Mobile Safari/537.36")


# v0.12.131 — Apple froze the macOS version in UA strings at 10_15_7
# starting with Big Sur (macOS 11) to prevent fingerprinting. Every
# real macOS browser since 2020 reports "Intel Mac OS X 10_15_7"
# regardless of the actual macOS version. Any UA that says e.g.
# "Mac OS X 14_2" is NOT a real browser — instant tell.
_MAC_OS_X_FROZEN = "10_15_7"


def build_chrome_desktop_ua(os_family, os_version, chrome_ver):
    if os_family == "windows":
        platform = f"Windows NT {os_version}; Win64; x64"
    elif os_family == "macos":
        platform = f"Macintosh; Intel Mac OS X {_MAC_OS_X_FROZEN}"
    else:
        platform = "X11; Linux x86_64"
    return (f"Mozilla/5.0 ({platform}) AppleWebKit/537.36 "
            f"(KHTML, like Gecko) Chrome/{chrome_ver} Safari/537.36")


def build_edge_desktop_ua(os_family, os_version, edge_ver, chrome_ver):
    if os_family == "windows":
        platform = f"Windows NT {os_version}; Win64; x64"
    else:
        platform = f"Macintosh; Intel Mac OS X {_MAC_OS_X_FROZEN}"
    return (f"Mozilla/5.0 ({platform}) AppleWebKit/537.36 "
            f"(KHTML, like Gecko) Chrome/{chrome_ver} Safari/537.36 Edg/{edge_ver}")


def build_firefox_desktop_ua(os_family, os_version, ff_ver):
    if os_family == "windows":
        platform = f"Windows NT {os_version}; Win64; x64"
        rv = ff_ver.split(".")[0]
        return f"Mozilla/5.0 ({platform}; rv:{rv}.0) Gecko/20100101 Firefox/{ff_ver}"
    return (f"Mozilla/5.0 (Macintosh; Intel Mac OS X {_MAC_OS_X_FROZEN}; "
            f"rv:{ff_ver.split('.')[0]}.0) Gecko/20100101 Firefox/{ff_ver}")


def build_safari_mac_ua(os_version, safari_ver, webkit_ver):
    return (f"Mozilla/5.0 (Macintosh; Intel Mac OS X {_MAC_OS_X_FROZEN}) "
            f"AppleWebKit/{webkit_ver} "
            f"(KHTML, like Gecko) Version/{safari_ver} Safari/{webkit_ver}")
