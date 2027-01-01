from __future__ import annotations

import os
from typing import Any

from ghosttraffic.browser.stealth import client_hints_headers
from ghosttraffic.db.models import Profile
from ghosttraffic.proxies.models import ProxyLease
from ghosttraffic.stealth_native import chromium_is_patched, patched_chromium_path


CHROME_FLAGS_BASE = (
    "--disable-blink-features=AutomationControlled",
    # v0.12.100 — do NOT disable the umbrella Chrome ad-APIs flag
    # here; it killed ad delivery on monetized sites in earlier
    # builds. Real Chrome 131 ships with it on by default.
    "--disable-features=IsolateOrigins,site-per-process,AutomationControlled",
    "--no-default-browser-check",
    "--no-first-run",
    "--disable-dev-shm-usage",
    "--disable-infobars",
    "--disable-renderer-backgrounding",
    "--disable-background-timer-throttling",
    "--disable-backgrounding-occluded-windows",
    "--disable-breakpad",
    "--disable-component-extensions-with-background-pages",
    "--disable-hang-monitor",
    "--disable-sync",
    "--metrics-recording-only",
    "--force-color-profile=srgb",
    "--password-store=basic",
    "--use-mock-keychain",
    "--enable-features=NetworkService,NetworkServiceInProcess",
    # Harden WebRTC against UDP IP leaks — forces TURN/relay only when any
    # relay is configured; without a relay the proxy's TCP/HTTP path wins.
    "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
    "--webrtc-ip-handling-policy=disable_non_proxied_udp",
    # v0.12.53: close remaining network-layer leaks.
    #
    # WebRtcHideLocalIpsWithMdns — Chrome hides local IPs behind .local
    # mDNS names which some anti-bot graders still read as "WebRTC
    # candidate present". Turning the feature off keeps the WebRTC
    # candidate list empty-shaped and matches a real user on a
    # corporate network where mDNS is blocked.
    #
    # DnsOverHttps — Chrome's built-in DoH bypasses the proxy for
    # name resolution. Disabled → DNS goes through the proxy's CONNECT
    # (same network path as the request) so the DNS server never sees
    # chef's real IP.
    #
    # NetworkTimeServiceQuerying — periodic NTP-over-HTTPS probes that
    # leak the real IP; not something a normal user triggers manually.
    #
    # NetworkServicePredictor + DnsPrefetch disable — stop Chrome from
    # pre-resolving link hovers with the local resolver.
    "--disable-features=WebRtcHideLocalIpsWithMdns,DnsOverHttps,"
    "NetworkTimeServiceQuerying,UseDnsHttpsSvcb,ParallelDownloading",
    "--disable-dns-over-https",
    "--disable-features=AsyncDns,NetworkPrediction",
    # Prevent prefetch at the renderer level too.
    "--dns-prefetch-disable",
    # Force all requests (incl. DNS) through the SOCKS/HTTP proxy
    # instead of bypassing for localhost-style names; the actual
    # per-session proxy URL comes from the Playwright context.
    "--proxy-bypass-list=<-loopback>",
    # Disable IPv6 at the network stack level. SmartProxy is IPv4-only
    # and a dual-stack client can leak the real IPv6 via a parallel
    # Happy-Eyeballs race.
    "--disable-features=EnableIPv6ReachabilityCheck",
    # v0.12.54: QUIC/HTTP3 handling. Modern Chrome has QUIC enabled
    # by default. But QUIC ignores HTTP CONNECT proxies and goes
    # direct → leaks real IP for sites that negotiate HTTP/3 (many
    # Cloudflare-fronted sites now do). So we DISABLE QUIC here so
    # all traffic falls back to TCP/HTTP/2 through the proxy. This
    # is a controlled fingerprint trade: the alt-svc header will say
    # "server supports h3" but client won't try it. Real users
    # behind a corporate proxy show the same pattern — this matches,
    # it's not a bot signal.
    "--disable-quic",
    # v0.12.59 — site-triggered reporting + Chrome phone-home closure.
    # background-networking already catches Chrome's OWN uploads
    # (crash, sync, component update, translate). We deliberately DO
    # NOT disable ad-related features (Privacy Sandbox APIs, click
    # pings, NEL/report) — chef runs this against monetized ad sites;
    # disabling those APIs makes real Chrome != our Chrome and breaks
    # ad delivery. Only non-ad telemetry we never need gets disabled
    # here.
    "--safebrowsing-disable-auto-update",
    "--disable-component-update",
    "--disable-features=MediaRouter,DialMediaRouteProvider,"
    "SignedHTTPExchange,InterestFeedContentSuggestions",
)

# RAM-saver flags, applied on top of CHROME_FLAGS_BASE when GT_RAM_MODE=low
# (or explicit `ram_lite=True`). Each flag trades a small amount of fidelity
# or feature surface for 40-120 MB per session; together they shave ~150-250
# MB off a single Chromium.
CHROME_FLAGS_RAM_LITE = (
    "--disable-gpu",                     # no GPU process (~60 MB)
    "--disable-software-rasterizer",
    "--disable-accelerated-2d-canvas",
    "--disable-accelerated-video-decode",
    "--disable-accelerated-video-encode",
    "--disable-3d-apis",                 # disables WebGL rendering path
    "--disable-extensions",
    "--disable-plugins",
    "--disable-plugins-discovery",
    "--mute-audio",
    "--disable-notifications",
    "--disable-smooth-scrolling",
    "--disable-background-networking",
    "--disable-client-side-phishing-detection",
    "--disable-domain-reliability",
    "--disable-features=TranslateUI,IPH,OptimizationGuideModelDownloading,"
    "OptimizationHintsFetching,OptimizationTargetPrediction,"
    "InterestFeedContentSuggestions,CalculateNativeWinOcclusion",
    "--disable-ipc-flooding-protection",
    # Cap V8's old-space; 192 MB is enough for most ad pages and saves a
    # large tail-of-heap allocation.
    "--js-flags=--max-old-space-size=192",
    # Shrink the backing render store; not noticeable for the kind of
    # traffic this bot drives.
    "--renderer-process-limit=1",
    "--disable-shared-workers",
    "--disable-speech-api",
    "--disable-webgl",                   # overrides the stealth WebGL patch
    # on soft targets. If the target checks WebGL, switch to normal mode.
)


def _ram_mode() -> str:
    return os.environ.get("GT_RAM_MODE", "auto").lower()


def launch_args(profile: Profile, ram_lite: bool | None = None) -> list[str]:
    args = list(CHROME_FLAGS_BASE)
    if ram_lite is None:
        ram_lite = _ram_mode() == "low"
    if ram_lite:
        # Dedupe with base and strip the WebGL stealth override — RAM-lite
        # explicitly turns WebGL off, which the stealth JS layer handles.
        existing = set(args)
        for f in CHROME_FLAGS_RAM_LITE:
            if f not in existing:
                args.append(f)
                existing.add(f)
    args.append(f"--lang={profile.languages[0]}")
    # v0.12.177 — also pass --accept-lang so navigator.languages in
    # every context (main, iframe, WORKER, service worker) matches
    # the profile. Chef's Sentinel report 2027-01-01 12:59 showed
    # Suspicious 50 with "Browser contradicts itself in a background
    # worker — Background worker says: languages: en-US". The --lang
    # flag alone only affects Chrome's UI; navigator.languages in JS
    # contexts defaults to en-US unless --accept-lang is given.
    # Workers inherit --accept-lang from the renderer process at
    # creation time, so no per-worker shim is needed for this field.
    _langs = profile.languages or [profile.accept_language.split(",")[0]]
    # Chromium takes a plain comma-separated list here; it builds the
    # q-weighted Accept-Language header itself. navigator.languages
    # reads this list directly.
    args.append("--accept-lang=" + ",".join(_langs))
    if profile.device_type.value == "desktop":
        args.append(f"--window-size={profile.screen_width},{profile.screen_height}")
    return args


def executable_path(profile: Profile | None = None) -> str | None:
    """If rebrowser-patches has been applied, point Playwright at the patched
    binary. Returns None → Playwright uses its default (safe fallback)."""
    if not chromium_is_patched():
        return None
    base = patched_chromium_path()
    if base is None:
        return None
    for rel in ("chrome-linux/chrome",
                "chrome-mac/Chromium.app/Contents/MacOS/Chromium",
                "chrome-win/chrome.exe"):
        p = base / rel
        if p.is_file():
            return str(p)
    return None


def launch_options(profile: Profile, ram_lite: bool | None = None) -> dict[str, Any]:
    """Full kwargs for `playwright.chromium.launch(**launch_options(...))`."""
    opts: dict[str, Any] = {
        "args": launch_args(profile, ram_lite=ram_lite),
        "headless": True,
        "chromium_sandbox": False,
    }
    exe = executable_path(profile)
    if exe:
        opts["executable_path"] = exe
    return opts


def context_options(profile: Profile, lease: ProxyLease | None,
                    storage_state: dict | None = None) -> dict[str, Any]:
    is_mobile = profile.device_type.value == "mobile"
    # v0.12.108 — LEAN MODE when using real Chrome binary.
    # Patchright recommended: with channel="chrome", let Chrome send
    # its natural UA so UA + Sec-CH-UA stay in sync.
    # v0.12.127 — revised: chef's PC is Windows but we rotate mobile
    # iOS/Android profiles. "Let Chrome be itself" would send Chrome
    # Windows UA on every profile, defeating per-profile identity.
    # Instead we now override UA + Sec-CH-UA + userAgentData together,
    # so all three surfaces agree (HTTP header + JS navigator.userAgent
    # + Sec-CH-UA client hints). GT_FULL_SPOOF=1 turns this on.
    import os as _os
    raw_uc = _os.environ.get("GT_USE_CHROME", "1").strip().lower()
    chrome_mode = raw_uc not in ("0", "false", "no", "off")

    # Minimum required: locale + timezone must match proxy country so
    # Intl.DateTimeFormat etc. stay coherent with IP geolocation.
    opts: dict[str, Any] = {
        "locale": profile.languages[0],
        "timezone_id": profile.timezone,
        "geolocation": {
            "latitude": profile.geo_lat, "longitude": profile.geo_lng,
            "accuracy": 35,
        },
        "permissions": ["geolocation"],
    }

    if chrome_mode:
        # LEAN: let Chrome send its own UA + Sec-CH-UA + headers.
        # Only override Accept-Language to match the proxy's locale
        # (Chrome auto-picks from OS otherwise).
        headers = {
            "Accept-Language": profile.accept_language,
        }
        # v0.12.125 — CRITICAL FIX. v115 hardcoded Windows Desktop UA
        # for ALL profiles including mobile ones, producing severe
        # mismatch: iPhone profile with Windows UA, mobile viewport
        # + touch=1 + portrait but Platform=Windows. SitePulse CSV
        # revealed every profile reading as "Desktop Chrome Windows"
        # with viewport 393x852 — detector smell.
        #
        # Now: use profile.user_agent (built correctly per family at
        # generation time: iPhone UA for iOS profiles, Android Chrome
        # for Android, Windows Chrome for desktop) and match Sec-CH-UA
        # headers to the actual device family.
        try:
            from ghosttraffic.browser.full_spoof import is_full_spoof_enabled
            if is_full_spoof_enabled():
                # Trust profile's own UA — it's already correct for
                # device family (iPhone/Android/Windows).
                headers["User-Agent"] = profile.user_agent
                # Extract Chrome version from UA (iOS Safari has no
                # Chrome version, so skip Sec-CH-UA for Safari).
                import re
                chrome_m = re.search(r"Chrome/(\d+)\.", profile.user_agent)
                if chrome_m:
                    major = chrome_m.group(1)
                    # Platform-aware Sec-CH-UA
                    if "iPhone" in profile.user_agent or \
                       "iPad" in profile.user_agent:
                        platform = '"iOS"'
                        mobile_flag = "?1"
                    elif "Android" in profile.user_agent:
                        platform = '"Android"'
                        mobile_flag = "?1"
                    elif "Macintosh" in profile.user_agent:
                        platform = '"macOS"'
                        mobile_flag = "?0"
                    elif "Linux" in profile.user_agent and \
                         "Android" not in profile.user_agent:
                        platform = '"Linux"'
                        mobile_flag = "?0"
                    else:
                        platform = '"Windows"'
                        mobile_flag = "?0"
                    headers["Sec-CH-UA"] = (
                        f'"Chromium";v="{major}", '
                        f'"Google Chrome";v="{major}", '
                        f'"Not=A?Brand";v="24"'
                    )
                    headers["Sec-CH-UA-Mobile"] = mobile_flag
                    headers["Sec-CH-UA-Platform"] = platform
                # Safari iOS: don't set Sec-CH-UA at all (Safari
                # doesn't send those headers in the real world).
        except Exception:
            pass
        opts["extra_http_headers"] = headers
        # v0.12.127 — also set user_agent on the Playwright context so
        # navigator.userAgent (JS side) matches the UA we send in HTTP
        # headers. Without this, JS reads Chrome's natural UA while
        # HTTP sends profile.user_agent — instant mismatch for mobile
        # profiles running on chef's Windows PC (JS says Chrome
        # Windows, HTTP says iPhone Safari).
        try:
            from ghosttraffic.browser.full_spoof import is_full_spoof_enabled
            if is_full_spoof_enabled():
                opts["user_agent"] = profile.user_agent
        except Exception:
            pass
        # v0.12.137 — color_scheme per profile in channel-mode too.
        # Chef's CSV showed 100% Light across 46 sessions.
        import hashlib as _hl_ch
        _pid_ch = str(getattr(profile, "id", "") or getattr(profile, "user_agent", "default"))
        _h_ch = int(_hl_ch.md5(_pid_ch.encode()).hexdigest()[:8], 16)
        _dark_prob_ch = 0.28 if is_mobile else 0.18
        opts["color_scheme"] = (
            "dark" if (_h_ch % 1000) / 1000.0 < _dark_prob_ch else "light"
        )
        if is_mobile:
            opts["has_touch"] = True
            opts["is_mobile"] = True
            opts["viewport"] = {"width": profile.screen_width,
                                "height": profile.screen_height}
            # Mobile pixel ratio is typically 2-3 (iPhone) or 2.5-3.5
            # (Android), not 1 (desktop default). Set it so Screen.*
            # and window.devicePixelRatio agree.
            dpr = getattr(profile, "device_pixel_ratio", None)
            if dpr and dpr > 1:
                opts["device_scale_factor"] = dpr
        else:
            # v0.12.137 — desktop: set explicit viewport = screen minus
            # chrome bar (~105-150px varies per profile). Chef's CSV
            # showed viewport == screen = instant bot tell.
            _chrome_h2 = 105 + (_h_ch % 46)
            opts["viewport"] = {
                "width": profile.screen_width,
                "height": max(400, profile.screen_height - _chrome_h2),
            }
            opts["screen"] = {
                "width": profile.screen_width,
                "height": profile.screen_height,
            }
            # v0.12.139 — macOS Retina DPR fix. Chef's CSV (Dec 28)
            # showed macOS Chrome 131 + macOS Safari 18 profiles with
            # window.devicePixelRatio=1 because LEAN mode only set
            # device_scale_factor for mobile. Real Macs since 2012 are
            # all Retina (DPR=2). Windows is DPR=1 (default) so skip
            # there; only override when profile has DPR > 1.
            dpr_d = getattr(profile, "device_pixel_ratio", None)
            if dpr_d and dpr_d > 1:
                opts["device_scale_factor"] = dpr_d
    else:
        # FULL mode (Chromium bundled): need every override to spoof
        # a believable Chrome. Legacy path, kept for compat.
        headers = {
            "Accept-Language":  profile.accept_language,
            "Accept-Encoding":  "gzip, deflate, br, zstd",
        }
        headers.update(client_hints_headers(profile))
        # v0.12.137 — color_scheme per profile. Chef's CSV showed 100%
        # Light across 46 sessions = synthetic pattern. Real mobile
        # users: 25-30% Dark. Real desktop: 15-20% Dark.
        import hashlib as _hl
        _pid_full = str(getattr(profile, "id", "") or getattr(profile, "user_agent", "default"))
        _h = int(_hl.md5(_pid_full.encode()).hexdigest()[:8], 16)
        _dark_prob = 0.28 if is_mobile else 0.18
        _cs = "dark" if (_h % 1000) / 1000.0 < _dark_prob else "light"
        # v0.12.137 — real desktop viewport = screen - chrome height.
        # Chef's CSV showed viewport == screen on desktop (1280×720 ==
        # 1280×720), which is a tell: Chrome chrome bar is ~105-140px.
        # Mobile viewport correctly stays == screen (fullscreen).
        if is_mobile:
            _vp_w = profile.screen_width
            _vp_h = profile.screen_height
        else:
            # 105-150px chrome: tabs + title + URL bar + bookmarks row
            _chrome_h = 105 + (_h % 46)  # 105-150, varied per profile
            _vp_w = profile.screen_width
            _vp_h = max(400, profile.screen_height - _chrome_h)
        opts.update({
            "user_agent": profile.user_agent,
            "color_scheme": _cs,
            "reduced_motion": "no-preference",
            "device_scale_factor": profile.device_pixel_ratio,
            "has_touch": is_mobile,
            "is_mobile": is_mobile,
            "viewport": {"width": _vp_w, "height": _vp_h},
            "screen": {"width": profile.screen_width,
                       "height": profile.screen_height},
            "extra_http_headers": headers,
        })

    if lease:
        opts["proxy"] = lease.endpoint.as_playwright_arg()
    if storage_state:
        opts["storage_state"] = storage_state
    return opts
