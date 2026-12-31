from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class CityEntry:
    country: str
    city: str
    tz: str
    lat: float
    lng: float
    isps: tuple[str, ...]


TIER1_CITIES: tuple[CityEntry, ...] = (
    CityEntry("US", "New York", "America/New_York", 40.7128, -74.0060,
              ("Verizon", "Spectrum", "Optimum", "T-Mobile", "AT&T")),
    CityEntry("US", "Los Angeles", "America/Los_Angeles", 34.0522, -118.2437,
              ("Spectrum", "Verizon", "AT&T", "T-Mobile", "Cox")),
    CityEntry("US", "Chicago", "America/Chicago", 41.8781, -87.6298,
              ("Comcast", "AT&T", "RCN", "T-Mobile", "Verizon")),
    CityEntry("US", "Houston", "America/Chicago", 29.7604, -95.3698,
              ("Comcast", "AT&T", "T-Mobile", "Verizon")),
    CityEntry("US", "Phoenix", "America/Phoenix", 33.4484, -112.0740,
              ("Cox", "CenturyLink", "T-Mobile", "Verizon")),
    CityEntry("US", "Dallas", "America/Chicago", 32.7767, -96.7970,
              ("AT&T", "Spectrum", "T-Mobile", "Verizon")),
    CityEntry("US", "Miami", "America/New_York", 25.7617, -80.1918,
              ("Comcast", "AT&T", "T-Mobile", "Verizon")),
    CityEntry("US", "Seattle", "America/Los_Angeles", 47.6062, -122.3321,
              ("Comcast", "CenturyLink", "T-Mobile", "Verizon")),
    CityEntry("GB", "London", "Europe/London", 51.5074, -0.1278,
              ("BT", "Virgin Media", "Sky", "EE", "Vodafone")),
    CityEntry("GB", "Manchester", "Europe/London", 53.4808, -2.2426,
              ("BT", "Virgin Media", "Sky", "EE")),
    CityEntry("GB", "Birmingham", "Europe/London", 52.4862, -1.8904,
              ("BT", "Virgin Media", "Sky", "EE")),
    CityEntry("CA", "Toronto", "America/Toronto", 43.6532, -79.3832,
              ("Rogers", "Bell", "Telus", "Freedom")),
    CityEntry("CA", "Vancouver", "America/Vancouver", 49.2827, -123.1207,
              ("Telus", "Shaw", "Rogers", "Bell")),
    CityEntry("CA", "Montreal", "America/Toronto", 45.5017, -73.5673,
              ("Videotron", "Bell", "Rogers")),
    CityEntry("AU", "Sydney", "Australia/Sydney", -33.8688, 151.2093,
              ("Telstra", "Optus", "TPG", "Vodafone")),
    CityEntry("AU", "Melbourne", "Australia/Melbourne", -37.8136, 144.9631,
              ("Telstra", "Optus", "TPG")),
    CityEntry("DE", "Berlin", "Europe/Berlin", 52.5200, 13.4050,
              ("Deutsche Telekom", "Vodafone", "1&1", "O2")),
    CityEntry("DE", "Munich", "Europe/Berlin", 48.1351, 11.5820,
              ("Deutsche Telekom", "Vodafone", "1&1")),
    CityEntry("DE", "Hamburg", "Europe/Berlin", 53.5511, 9.9937,
              ("Deutsche Telekom", "Vodafone", "1&1")),
    CityEntry("DE", "Frankfurt", "Europe/Berlin", 50.1109, 8.6821,
              ("Deutsche Telekom", "Vodafone", "1&1", "O2")),
    CityEntry("DE", "Cologne", "Europe/Berlin", 50.9375, 6.9603,
              ("Deutsche Telekom", "NetCologne", "Vodafone")),
    # v0.12.116 — Bulgaria
    CityEntry("BG", "Sofia", "Europe/Sofia", 42.6977, 23.3219,
              ("Vivacom", "A1", "Yettel", "bTV")),
    CityEntry("BG", "Plovdiv", "Europe/Sofia", 42.1354, 24.7453,
              ("Vivacom", "A1", "Yettel")),
    CityEntry("BG", "Varna", "Europe/Sofia", 43.2141, 27.9147,
              ("Vivacom", "A1", "Yettel")),
    # v0.12.116 — Switzerland
    CityEntry("CH", "Zurich", "Europe/Zurich", 47.3769, 8.5417,
              ("Swisscom", "Sunrise", "Salt")),
    CityEntry("CH", "Geneva", "Europe/Zurich", 46.2044, 6.1432,
              ("Swisscom", "Sunrise", "Salt")),
    CityEntry("CH", "Bern", "Europe/Zurich", 46.9480, 7.4474,
              ("Swisscom", "Sunrise", "Salt")),
    # v0.12.116 — Djibouti
    CityEntry("DJ", "Djibouti", "Africa/Djibouti", 11.5721, 43.1456,
              ("Djibouti Telecom",)),
    # v0.12.116 — Finland
    CityEntry("FI", "Helsinki", "Europe/Helsinki", 60.1699, 24.9384,
              ("Elisa", "DNA", "Telia", "Saunalahti")),
    CityEntry("FI", "Tampere", "Europe/Helsinki", 61.4978, 23.7610,
              ("Elisa", "DNA", "Telia")),
    CityEntry("FI", "Turku", "Europe/Helsinki", 60.4518, 22.2666,
              ("Elisa", "DNA", "Telia")),
    # v0.12.116 — Australia (extra cities)
    CityEntry("AU", "Brisbane", "Australia/Brisbane", -27.4698, 153.0251,
              ("Telstra", "Optus", "TPG", "Vodafone")),
    CityEntry("AU", "Perth", "Australia/Perth", -31.9505, 115.8605,
              ("Telstra", "Optus", "TPG")),
    CityEntry("AU", "Adelaide", "Australia/Adelaide", -34.9285, 138.6007,
              ("Telstra", "Optus", "TPG")),
    # v0.12.148 — Adsterra TOP MAINSTREAM GEOs (Dec 28-Jan 3 week)
    # Norway
    CityEntry("NO", "Oslo", "Europe/Oslo", 59.9139, 10.7522,
              ("Telenor", "Telia", "Altibox", "GlobalConnect")),
    CityEntry("NO", "Bergen", "Europe/Oslo", 60.3913, 5.3221,
              ("Telenor", "Telia", "Altibox")),
    CityEntry("NO", "Stavanger", "Europe/Oslo", 58.9700, 5.7331,
              ("Telenor", "Altibox", "Telia")),
    # Sweden
    CityEntry("SE", "Stockholm", "Europe/Stockholm", 59.3293, 18.0686,
              ("Telia", "Tele2", "Bahnhof", "Com Hem")),
    CityEntry("SE", "Gothenburg", "Europe/Stockholm", 57.7089, 11.9746,
              ("Telia", "Tele2", "Bahnhof")),
    CityEntry("SE", "Malmo", "Europe/Stockholm", 55.6050, 13.0038,
              ("Telia", "Tele2", "Bahnhof")),
    # Japan
    CityEntry("JP", "Tokyo", "Asia/Tokyo", 35.6762, 139.6503,
              ("NTT", "KDDI", "SoftBank", "Rakuten Mobile")),
    CityEntry("JP", "Osaka", "Asia/Tokyo", 34.6937, 135.5023,
              ("NTT", "KDDI", "SoftBank")),
    CityEntry("JP", "Yokohama", "Asia/Tokyo", 35.4437, 139.6380,
              ("NTT", "KDDI", "SoftBank")),
    # Pakistan
    CityEntry("PK", "Karachi", "Asia/Karachi", 24.8607, 67.0011,
              ("Jazz", "Zong", "Telenor Pakistan", "Ufone", "PTCL")),
    CityEntry("PK", "Lahore", "Asia/Karachi", 31.5204, 74.3587,
              ("Jazz", "Zong", "Telenor Pakistan", "PTCL")),
    CityEntry("PK", "Islamabad", "Asia/Karachi", 33.6844, 73.0479,
              ("PTCL", "Jazz", "Zong", "Telenor Pakistan")),
    # Philippines
    CityEntry("PH", "Manila", "Asia/Manila", 14.5995, 120.9842,
              ("PLDT", "Globe Telecom", "Smart Communications",
               "Converge ICT")),
    CityEntry("PH", "Cebu", "Asia/Manila", 10.3157, 123.8854,
              ("PLDT", "Globe Telecom", "Smart Communications")),
    CityEntry("PH", "Davao", "Asia/Manila", 7.1907, 125.4553,
              ("PLDT", "Globe Telecom", "Smart Communications")),
    # Saudi Arabia
    CityEntry("SA", "Riyadh", "Asia/Riyadh", 24.7136, 46.6753,
              ("STC", "Mobily", "Zain KSA")),
    CityEntry("SA", "Jeddah", "Asia/Riyadh", 21.4858, 39.1925,
              ("STC", "Mobily", "Zain KSA")),
    CityEntry("SA", "Dammam", "Asia/Riyadh", 26.4207, 50.0888,
              ("STC", "Mobily", "Zain KSA")),
    # v0.12.155 — New Zealand (Adsterra Tier-1 for organic)
    CityEntry("NZ", "Auckland", "Pacific/Auckland", -36.8485, 174.7633,
              ("Spark NZ", "Vodafone NZ", "2degrees")),
    CityEntry("NZ", "Wellington", "Pacific/Auckland", -41.2865, 174.7762,
              ("Spark NZ", "Vodafone NZ", "2degrees")),
    CityEntry("NZ", "Christchurch", "Pacific/Auckland", -43.5321, 172.6362,
              ("Spark NZ", "Vodafone NZ", "Vocus")),
)


LANGUAGE_STACKS: dict[str, list[list[str]]] = {
    "US": [["en-US", "en"]],
    "GB": [["en-GB", "en"], ["en-GB", "en-US", "en"]],
    "CA": [["en-CA", "en"], ["fr-CA", "en-CA", "en"], ["en-US", "en"]],
    "AU": [["en-AU", "en"], ["en-AU", "en-GB", "en"]],
    # v0.12.140 — chef's SitePulse CSV (Dec 28) showed DE + FI profiles
    # sending Accept-Language: en-US which SitePulse read as "Language:
    # en-US" on a Germany/Finland geo = instant locale mismatch flag.
    # Fix: make native language ALWAYS primary. English-flavored options
    # keep en as secondary but never primary for non-English countries.
    "DE": [["de-DE", "de", "en-US", "en"], ["de-DE", "de"],
           ["de-DE", "de", "en"], ["de-AT", "de", "en"]],
    "BG": [["bg-BG", "bg", "en"], ["bg-BG", "bg"],
           ["bg-BG", "ru", "en"], ["bg-BG", "bg", "en-US", "en"]],
    "CH": [["de-CH", "de", "en"], ["fr-CH", "fr", "en"],
           ["it-CH", "it", "en"], ["de-CH", "de-DE", "en"]],
    "DJ": [["fr-DJ", "fr", "ar", "en"], ["ar-DJ", "ar", "fr"],
           ["fr-FR", "fr", "ar", "en"]],
    "FI": [["fi-FI", "fi", "en"], ["fi-FI", "fi"],
           ["fi-FI", "fi", "en-US", "en"], ["sv-FI", "sv", "fi", "en"]],
    # v0.12.140 — additional country stacks for _TIER1_DEFAULTS geos
    "FR": [["fr-FR", "fr", "en"], ["fr-FR", "fr"],
           ["fr-FR", "fr", "en-US", "en"]],
    "IT": [["it-IT", "it", "en"], ["it-IT", "it"],
           ["it-IT", "it", "en-US", "en"]],
    "ES": [["es-ES", "es", "en"], ["es-ES", "es"],
           ["es-ES", "ca", "es", "en"], ["es-ES", "es", "en-US", "en"]],
    "NL": [["nl-NL", "nl", "en"], ["nl-NL", "nl"],
           ["nl-NL", "en-US", "nl", "en"]],
    "SE": [["sv-SE", "sv", "en"], ["sv-SE", "sv"],
           ["sv-SE", "en-US", "sv", "en"]],
    "NO": [["nb-NO", "no", "en"], ["nb-NO", "no"],
           ["nn-NO", "nb", "no", "en"]],
    "JP": [["ja-JP", "ja", "en"], ["ja-JP", "ja"],
           ["ja-JP", "en-US", "ja", "en"]],
    # v0.12.148 — Adsterra TOP MAINSTREAM geos
    "PK": [["ur-PK", "ur", "en"], ["ur-PK", "ur"],
           ["en-PK", "en", "ur"]],
    "PH": [["en-PH", "en", "fil"], ["fil-PH", "fil", "en"],
           ["en-PH", "en"]],
    "SA": [["ar-SA", "ar", "en"], ["ar-SA", "ar"],
           ["ar-SA", "en-US", "ar", "en"]],
    "SG": [["en-SG", "en"], ["zh-SG", "en", "zh"],
           ["en-SG", "ms", "ta", "en"]],
    "NZ": [["en-NZ", "en"], ["en-NZ", "en-GB", "en"]],
    "IE": [["en-IE", "en"], ["en-IE", "en-GB", "en"], ["ga-IE", "en", "ga"]],
    "BE": [["nl-BE", "nl", "fr", "en"], ["fr-BE", "fr", "nl", "en"],
           ["nl-BE", "nl"]],
    "AT": [["de-AT", "de", "en"], ["de-AT", "de"]],
    "PT": [["pt-PT", "pt", "en"], ["pt-PT", "pt"]],
    "DK": [["da-DK", "da", "en"], ["da-DK", "da"]],
    "PL": [["pl-PL", "pl", "en"], ["pl-PL", "pl"]],
    "CZ": [["cs-CZ", "cs", "en"], ["cs-CZ", "cs", "sk", "en"]],
    "GR": [["el-GR", "el", "en"], ["el-GR", "el"]],
    "RO": [["ro-RO", "ro", "en"], ["ro-RO", "ro"]],
    "HU": [["hu-HU", "hu", "en"], ["hu-HU", "hu"]],
}


def build_accept_language(langs: list[str]) -> str:
    if not langs:
        return "en-US,en;q=0.9"
    parts = [langs[0]]
    for i, lang in enumerate(langs[1:], start=1):
        q = max(0.1, round(1.0 - (i * 0.1), 1))
        parts.append(f"{lang};q={q}")
    return ",".join(parts)
