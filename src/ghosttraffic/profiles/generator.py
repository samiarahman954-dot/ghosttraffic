from __future__ import annotations

import random
import uuid

from ghosttraffic.config import settings
from ghosttraffic.profiles.datasets.devices import (
    DESKTOP_DEVICES,
    MOBILE_DEVICES,
    DesktopDevice,
    MobileDevice,
)
from ghosttraffic.profiles.datasets.fonts import sample_fonts
from ghosttraffic.profiles.datasets.interests import (
    ACTIVE_HOURS_BY_CHRONO,
    CHRONOTYPES,
    INTEREST_POOL,
)
from ghosttraffic.profiles.datasets.locales import (
    LANGUAGE_STACKS,
    TIER1_CITIES,
    build_accept_language,
)
from ghosttraffic.profiles.datasets.user_agents import (
    CHROME_ANDROID_VERSIONS,
    CHROME_VERSIONS,
    EDGE_VERSIONS,
    FIREFOX_VERSIONS,
    SAFARI_IOS_VERSIONS,
    SAFARI_MAC_VERSIONS,
    SAMSUNG_VERSIONS,
    build_chrome_android_ua,
    build_chrome_desktop_ua,
    build_edge_desktop_ua,
    build_firefox_desktop_ua,
    build_safari_ios_ua,
    build_safari_mac_ua,
    build_samsung_internet_ua,
)
from ghosttraffic.profiles.schema import ProfileBlueprint


# v0.12.148 — Adsterra TOP MAINSTREAM GEOs weekly list (Dec 28-Jan 3)
# ties each country to the device Adsterra's advertiser demand expects.
# When a profile's country is one of these, the device mix follows the
# Adsterra preference INSTEAD of the global defaults. Countries not
# listed here use the global mobile_browsers / desktop_browsers mix.
#
# Each inner dict: {device_family: weight}. Families:
#   mac_safari     → macOS desktop, Safari
#   android_chrome → Android mobile, Chrome
#   ios_safari     → iOS mobile, Safari
#   win_chrome     → Windows 10/11, Chrome
#   win_edge       → Windows 10/11, Edge
ADSTERRA_COUNTRY_DEVICE_MIX: dict[str, dict[str, float]] = {
    # US: TOP = android, ios, mac (NOT windows per Adsterra)
    "US": {"ios_safari": 0.40, "android_chrome": 0.35, "mac_safari": 0.25},
    # CA: TOP = mac
    "CA": {"mac_safari": 0.70, "ios_safari": 0.20, "android_chrome": 0.10},
    # AU: TOP = mac
    "AU": {"mac_safari": 0.70, "ios_safari": 0.20, "android_chrome": 0.10},
    # BG, DJ, CH, FI, NO: TOP = android
    "BG": {"android_chrome": 0.90, "ios_safari": 0.10},
    "DJ": {"android_chrome": 0.95, "ios_safari": 0.05},
    "CH": {"android_chrome": 0.90, "ios_safari": 0.10},
    "FI": {"android_chrome": 0.90, "ios_safari": 0.10},
    "NO": {"android_chrome": 0.90, "ios_safari": 0.10},
    # SE: TOP = mac
    "SE": {"mac_safari": 0.70, "android_chrome": 0.20, "ios_safari": 0.10},
    # JP: TOP = windows
    "JP": {"win_chrome": 0.70, "win_edge": 0.10,
           "android_chrome": 0.15, "ios_safari": 0.05},
    # PK: TOP = ios
    "PK": {"ios_safari": 0.70, "android_chrome": 0.30},
    # PH: TOP = android, ios
    "PH": {"android_chrome": 0.50, "ios_safari": 0.50},
    # SA: TOP = ios
    "SA": {"ios_safari": 0.70, "android_chrome": 0.30},
    # v0.12.155 — remaining Adsterra Tier-1 countries
    # GB: iPhone dominant in UK urban markets
    "GB": {"ios_safari": 0.55, "android_chrome": 0.25, "mac_safari": 0.20},
    # DE: Android dominant (Samsung popular)
    "DE": {"android_chrome": 0.50, "ios_safari": 0.30, "win_chrome": 0.20},
    # NZ: mac dominant (high Apple penetration in Oceania)
    "NZ": {"mac_safari": 0.50, "ios_safari": 0.30, "android_chrome": 0.20},
}


def _pick_weighted_dict(d: dict[str, float], rng: random.Random) -> str:
    """Pick a key from a weight dict, same as _pick_weighted but standalone."""
    total = sum(d.values()) or 1.0
    r = rng.random() * total
    cum = 0.0
    for k, w in d.items():
        cum += w
        if r <= cum:
            return k
    return next(iter(d))


class ProfileGenerator:
    def __init__(self, seed: int | None = None) -> None:
        self._rng = random.Random(seed)
        self._cfg = settings.generator

    def generate_many(self, count: int | None = None) -> list[ProfileBlueprint]:
        n = count or self._cfg.total_profiles
        return [self.generate_one() for _ in range(n)]

    def generate_one(self) -> ProfileBlueprint:
        # v0.12.148 — Country-first picking so Adsterra's per-geo device
        # preference can drive the browser choice. For countries on
        # Adsterra's TOP MAINSTREAM list, the device is picked from the
        # country's own mix; everything else falls back to global mix.
        country = self._pick_weighted(self._cfg.geo_distribution)
        adsterra_mix = ADSTERRA_COUNTRY_DEVICE_MIX.get(country)
        if adsterra_mix:
            family = _pick_weighted_dict(adsterra_mix, self._rng)
            # v0.12.178 — every Safari entry is a Sentinel-guaranteed
            # Bot 85+: UA claims Safari / WebKit, Chromium serves
            # Chrome / Blink, engine mismatch +50. Map each Safari
            # entry to its Chromium equivalent while preserving the
            # OS signal the mix was expressing.
            if family == "ios_safari":
                # No Chromium-iOS option — iOS Safari forces a UA
                # that can only be truthfully rendered by WebKit.
                # Fall back to Chrome on Android, which is the
                # closest mobile-Chromium profile.
                return self._build_mobile(force_family="chrome_android",
                                          force_country=country)
            if family == "mac_safari":
                # Chrome on macOS is a real, common combination
                # (many Mac users run Chrome). UA claims Chrome,
                # engine IS Chrome → Sentinel engine check passes.
                return self._build_desktop(force_family="chrome",
                                            force_country=country,
                                            force_os="macos")
            if family == "android_chrome":
                return self._build_mobile(force_family="chrome_android",
                                          force_country=country)
            if family == "win_chrome":
                return self._build_desktop(force_family="chrome",
                                            force_country=country)
            if family == "win_edge":
                return self._build_desktop(force_family="edge",
                                            force_country=country)
        # Fallback: global mix (for countries not on Adsterra TOP list)
        device_type = self._pick_weighted({
            "mobile": self._cfg.mobile_share,
            "desktop": self._cfg.desktop_share,
            "tablet": self._cfg.tablet_share,
        })
        if device_type == "mobile":
            return self._build_mobile(force_country=country)
        return self._build_desktop(force_country=country)

    def _build_mobile(self, *, force_family: str | None = None,
                      force_country: str | None = None) -> ProfileBlueprint:
        family = force_family or self._pick_weighted(self._cfg.mobile_browsers)
        if family == "safari_ios":
            device = self._pick([d for d in MOBILE_DEVICES if d.os_family == "ios"])
        elif family == "samsung_internet":
            samsung = [d for d in MOBILE_DEVICES if d.manufacturer == "Samsung"]
            device = self._pick(samsung) if samsung else self._pick(MOBILE_DEVICES)
        else:
            device = self._pick([d for d in MOBILE_DEVICES if d.os_family == "android"])
        os_version = self._pick(device.os_versions)

        if family == "safari_ios":
            # v0.12.130 — Safari version must match iOS version. Chef's
            # SitePulse CSV caught UA saying "iOS 18.1" with "Safari 17.0"
            # (impossible — iOS 18 ships Safari 18). Lookup by os_version
            # instead of independent random pick.
            _ios_safari = {v: (v, wv) for v, wv in SAFARI_IOS_VERSIONS}
            safari_ver, webkit_ver = _ios_safari.get(
                os_version, SAFARI_IOS_VERSIONS[-1]
            )
            ua = build_safari_ios_ua(os_version, safari_ver, webkit_ver)
            browser, browser_ver = "safari_ios", safari_ver
        elif family == "samsung_internet":
            samsung_ver = self._pick(SAMSUNG_VERSIONS)
            chrome_ver = self._pick(CHROME_ANDROID_VERSIONS)
            ua = build_samsung_internet_ua(os_version, device.code, samsung_ver, chrome_ver)
            browser, browser_ver = "samsung", samsung_ver
        else:
            chrome_ver = self._pick(CHROME_ANDROID_VERSIONS)
            # v0.12.131 — real Pixel UAs show the model name ("Pixel 6a")
            # not the internal code ("GB17L"). Samsung/OnePlus/Xiaomi
            # use their numeric code, so keep code for them.
            _ua_id = (device.model if device.manufacturer == "Google"
                      else device.code)
            ua = build_chrome_android_ua(os_version, _ua_id, chrome_ver)
            browser, browser_ver = "chrome_android", chrome_ver

        return self._assemble(device, "mobile", os_version, browser,
                              browser_ver, ua, force_country=force_country)

    def _build_desktop(self, *, force_family: str | None = None,
                       force_country: str | None = None,
                       force_os: str | None = None) -> ProfileBlueprint:
        family = force_family or self._pick_weighted(self._cfg.desktop_browsers)
        if force_os:
            # v0.12.178 — explicit OS pin so Adsterra's country-mix
            # entry "mac_chrome" gets macOS + Chromium (engine passes
            # Sentinel; macOS device signal preserved).
            devs = [d for d in DESKTOP_DEVICES if d.os_family == force_os]
            device = self._pick(devs) if devs else self._pick(DESKTOP_DEVICES)
        elif family == "safari":
            device = self._pick([d for d in DESKTOP_DEVICES if d.os_family == "macos"])
        else:
            device = self._pick(DESKTOP_DEVICES)
        os_version = self._pick(device.os_versions)

        if family == "chrome":
            chrome_ver = self._pick(CHROME_VERSIONS)
            ua = build_chrome_desktop_ua(device.os_family, os_version, chrome_ver)
            browser, browser_ver = "chrome", chrome_ver
        elif family == "edge":
            edge_ver = self._pick(EDGE_VERSIONS)
            chrome_ver = self._pick(CHROME_VERSIONS)
            ua = build_edge_desktop_ua(device.os_family, os_version, edge_ver, chrome_ver)
            browser, browser_ver = "edge", edge_ver
        elif family == "firefox":
            ff_ver = self._pick(FIREFOX_VERSIONS)
            ua = build_firefox_desktop_ua(device.os_family, os_version, ff_ver)
            browser, browser_ver = "firefox", ff_ver
        else:
            safari_ver, webkit_ver = self._pick(SAFARI_MAC_VERSIONS)
            ua = build_safari_mac_ua(os_version, safari_ver, webkit_ver)
            browser, browser_ver = "safari", safari_ver

        return self._assemble(device, "desktop", os_version, browser,
                              browser_ver, ua, force_country=force_country)

    def _assemble(self, device_obj, device_type, os_version,
                  browser, browser_ver, user_agent,
                  *, force_country: str | None = None) -> ProfileBlueprint:
        country = force_country or self._pick_weighted(self._cfg.geo_distribution)
        country_cities = [c for c in TIER1_CITIES if c.country == country]
        city = self._pick(country_cities) if country_cities else self._pick(TIER1_CITIES)

        lat = city.lat + self._rng.uniform(-0.12, 0.12)
        lng = city.lng + self._rng.uniform(-0.12, 0.12)

        lang_options = LANGUAGE_STACKS.get(city.country, [["en-US", "en"]])
        languages = self._pick(lang_options)
        accept_lang = build_accept_language(languages)
        expected_isp = self._pick(city.isps)

        chronotype = self._pick(CHRONOTYPES)
        active_hours = ACTIVE_HOURS_BY_CHRONO[chronotype]

        interests = self._rng.sample(list(INTEREST_POOL.keys()),
                                      k=self._rng.randint(1, 3))
        keywords: list[str] = []
        for topic in interests:
            keywords.extend(
                self._rng.sample(INTEREST_POOL[topic],
                                 k=min(len(INTEREST_POOL[topic]),
                                       self._rng.randint(8, 15)))
            )
        self._rng.shuffle(keywords)

        # v0.12.86: removed tier-1 bot-detection sites from the pool.
        # etsy, amazon, ebay, pinterest, quora, reddit, linkedin, imdb
        # use Akamai Bot Manager / own enterprise detection — they
        # block our warmup visits and waste the proxy IP. Replaced
        # with low-detection news/content sites.
        # v0.12.136 — removed Akamai/HUMAN protected sites (NYT, CNN,
        # BBC, Guardian, Weather, Wired, ArsTech, TC, Verge, Engadget).
        # These store cookies that fingerprint us as bot on later
        # visits + cascade blocks to Akamai customers.
        # v0.12.138 — removed Reuters/AP/AlJazeera after chef hit
        # Reuters block (Akamai Bot Manager). Pure dev/wiki pool now.
        site_pool = [
            "wikipedia.org", "en.wikipedia.org",
            "medium.com", "github.com",
            "news.ycombinator.com", "stackoverflow.com",
            "youtube.com",  # Google-owned; tolerates residential well
            "duckduckgo.com",
            "developer.mozilla.org", "dev.to",
            "archive.org", "gutenberg.org",
        ]
        preferred_sites = self._rng.sample(site_pool, k=self._rng.randint(6, 12))

        b = settings.behavior
        reading_wpm = self._rng.randint(*b.reading_wpm_range)
        typing_wpm = self._rng.randint(*b.typing_wpm_range)
        mouse_lo, mouse_hi = b.mouse_speed_px_sec_range
        mouse_mu = self._rng.uniform(mouse_lo, mouse_hi)
        mouse_sigma = mouse_mu * self._rng.uniform(0.15, 0.30)
        click_sig_lo, click_sig_hi = b.click_precision_sigma_range
        click_sigma = self._rng.uniform(click_sig_lo, click_sig_hi)
        scroll_velocity = self._rng.uniform(400, 1200)

        fonts = sample_fonts(self._rng, device_obj.os_family)

        canvas_seed = self._rng.getrandbits(31)
        webgl_seed = self._rng.getrandbits(31)
        audio_seed = self._rng.getrandbits(31)
        rects_seed = self._rng.getrandbits(31)

        weekend_active = self._rng.random() > 0.15
        label = self._mint_label(device_obj, browser, country)

        return ProfileBlueprint(
            label=label,
            device_type=device_type,
            os_family=device_obj.os_family,
            os_version=os_version,
            manufacturer=device_obj.manufacturer,
            device_model=getattr(device_obj, "model", device_obj.manufacturer),
            browser=browser,
            browser_version=browser_ver,
            user_agent=user_agent,
            screen_width=device_obj.screen_w,
            screen_height=device_obj.screen_h,
            device_pixel_ratio=device_obj.dpr,
            color_depth=24,
            touch_points=getattr(device_obj, "touch_points", 0),
            cpu_cores=device_obj.cpu_cores,
            device_memory_gb=device_obj.ram_gb,
            gpu_vendor=device_obj.gpu_vendor,
            gpu_renderer=device_obj.gpu_renderer,
            timezone=city.tz,
            languages=languages,
            accept_language=accept_lang,
            geo_country=city.country,
            geo_city=city.city,
            geo_lat=round(lat, 6),
            geo_lng=round(lng, 6),
            expected_isp=expected_isp,
            canvas_seed=canvas_seed,
            webgl_seed=webgl_seed,
            audio_seed=audio_seed,
            client_rects_seed=rects_seed,
            mouse_speed_mu=round(mouse_mu, 3),
            mouse_speed_sigma=round(mouse_sigma, 3),
            click_precision_sigma=round(click_sigma, 3),
            scroll_velocity_mu=round(scroll_velocity, 3),
            reading_wpm=reading_wpm,
            typing_wpm=typing_wpm,
            active_hours=active_hours,
            weekend_active=weekend_active,
            chronotype=chronotype,
            interests=interests,
            search_keywords=keywords[:180],
            preferred_sites=preferred_sites,
            fonts=fonts,
        )

    def _pick(self, pool):
        return self._rng.choice(list(pool))

    def _pick_weighted(self, weights: dict[str, float]) -> str:
        items = [(k, v) for k, v in weights.items() if v > 0]
        total = sum(v for _, v in items)
        r = self._rng.random() * total
        acc = 0.0
        for k, v in items:
            acc += v
            if r <= acc:
                return k
        return items[-1][0]

    def _mint_label(self, device, browser: str, country: str) -> str:
        short = uuid.uuid4().hex[:6]
        tag = "m" if hasattr(device, "touch_points") and device.touch_points else "d"
        return f"{country.lower()}_{tag}_{browser[:6]}_{short}"
