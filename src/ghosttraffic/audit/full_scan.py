"""Full leak-guard scan — v0.12.78.

Runs every stealth + leak check in one pass and returns a single
pass/fail report with per-check detail and remediation hints.
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from dataclasses import asdict, dataclass
from typing import Any

log = logging.getLogger(__name__)


@dataclass
class CheckResult:
    name: str
    status: str   # "pass" | "warn" | "fail"
    detail: str
    hint: str = ""
    elapsed_ms: int = 0


async def _run_stealth_layer_check() -> CheckResult:
    """Verify all 16 stealth layers are injectable."""
    from ghosttraffic.browser.stealth import build_init_script
    from ghosttraffic.browser.fingerprint import Fingerprint
    from types import SimpleNamespace
    t0 = time.monotonic()
    try:
        prof = SimpleNamespace(
            id="audit-test", languages=["en-US"], timezone="America/New_York",
            touch_points=0,
            browser=SimpleNamespace(value="chrome"),
            os_family=SimpleNamespace(value="windows"),
            os_version="10.0",
            device_type=SimpleNamespace(value="desktop"),
            screen_width=1920, screen_height=1080,
            fonts=["Arial"], browser_version="131.0.0.0",
        )
        fp = Fingerprint(
            canvas_noise_r=0, canvas_noise_g=0, canvas_noise_b=0, canvas_noise_a=0,
            webgl_vendor="Google Inc.", webgl_renderer="ANGLE",
            webgl_unmasked_vendor="NVIDIA", webgl_unmasked_renderer="GeForce",
            audio_noise_amp=0.0001, rects_noise_px=0.1,
            battery_level=0.75, battery_charging=False,
            device_memory_gb=8, hardware_concurrency=8,
            connection_type="4g", connection_downlink=10.0, connection_rtt=50,
            plugins=["PDF Viewer"],
        )
        js = build_init_script(prof, fp)
        # v0.12.110 — When running on real Chrome (GT_USE_CHROME=1,
        # the default), the LEAN init script intentionally skips most
        # layers because Chrome handles them natively. Overriding them
        # creates mismatch signals that modern ad networks detect.
        # Check only the layers appropriate for the current mode.
        raw_uc = os.environ.get("GT_USE_CHROME", "1").strip().lower()
        chrome_mode = raw_uc not in ("0", "false", "no", "off")

        if chrome_mode:
            # LEAN mode: Chrome sends natural fingerprint. Only check
            # the 5 critical layers lean script applies.
            layers = {
                "webdriver": "'webdriver'" in js,
                "pw_markers": "__playwright__" in js,
                "timezone": "Intl.DateTimeFormat" in js,
                "canvas": "getImageData" in js,
                "audio": "AnalyserNode" in js or "getFloatFrequencyData" in js,
            }
            expected = "5 lean layers (Chrome mode)"
        else:
            # FULL mode (Chromium bundled): need all 16 layers to spoof
            layers = {
                "webdriver": "navigator.webdriver" in js,
                "canvas": "canvas_noise" in js.lower(),
                "webgl": "WebGL" in js,
                "audio": "AudioContext" in js,
                "battery": "getBattery" in js or "_gtBatteryDrift" in js,
                "timezone": "Intl.DateTimeFormat" in js,
                "language": "navigator.languages" in js or "'languages'" in js,
                "fonts": "fonts" in js.lower(),
                "chrome": "window.chrome" in js,
                "permissions": "navigator.permissions" in js or "'permissions'" in js,
                "connection": "navigator.connection" in js or "'connection'" in js,
                "matchMedia": "matchMedia" in js,
                "mediaCapabilities": "mediaCapabilities" in js,
                "serviceWorker": "serviceWorker" in js,
                "screen_dims": "screen" in js.lower(),
                "clock_skew": "_gtClockOffsetMs" in js,
            }
            expected = "all 16 layers (Chromium mode)"

        missing = [k for k, v in layers.items() if not v]
        elapsed = int((time.monotonic() - t0) * 1000)
        if not missing:
            return CheckResult("stealth_layers", "pass",
                               f"{expected} present ({len(js)} chars)",
                               elapsed_ms=elapsed)
        return CheckResult("stealth_layers", "fail",
                           f"Missing: {', '.join(missing)}",
                           hint="Reinstall latest version", elapsed_ms=elapsed)
    except Exception as e:
        return CheckResult("stealth_layers", "fail", f"Exception: {e!r}",
                           hint="Reinstall app",
                           elapsed_ms=int((time.monotonic()-t0)*1000))


def _run_proxy_canary_check(country: str = "US") -> CheckResult:
    """Verify proxy provides country-matched residential IP."""
    t0 = time.monotonic()
    try:
        from ghosttraffic.proxies.router import ProxyRouter
        from ghosttraffic.proxies.canary import verify
        try:
            router = ProxyRouter.default()
        except RuntimeError as re:
            return CheckResult("proxy_canary", "fail",
                               f"No providers: {re}",
                               hint="Settings → set SmartProxy user+pass",
                               elapsed_ms=int((time.monotonic()-t0)*1000))
        lease = router.acquire(
            profile_id="audit-canary",
            country=country,
        )
        try:
            verdict = verify(lease.endpoint, expected_country=country)
            elapsed = int((time.monotonic() - t0) * 1000)
            if verdict.ok:
                city = verdict.city or "?"
                return CheckResult("proxy_canary", "pass",
                                   f"{verdict.country}:{city} "
                                   f"ip={verdict.ip} asn={verdict.asn or '?'}",
                                   elapsed_ms=elapsed)
            return CheckResult("proxy_canary", "fail",
                               f"Mismatch: {str(verdict.issues)[:120]}",
                               hint="SmartProxy plan or auth issue",
                               elapsed_ms=elapsed)
        finally:
            try: router.release(lease, success=bool(verdict.ok))
            except Exception: pass
    except Exception as e:
        return CheckResult("proxy_canary", "warn",
                           f"Could not canary: {e!r}",
                           hint="Proxy service may be down temporarily",
                           elapsed_ms=int((time.monotonic()-t0)*1000))


def _run_env_sanity_check() -> CheckResult:
    """Verify critical env vars set."""
    import os
    t0 = time.monotonic()
    required = {
        "SMARTPROXY_USERNAME": os.environ.get("SMARTPROXY_USERNAME"),
        "SMARTPROXY_PASSWORD": os.environ.get("SMARTPROXY_PASSWORD"),
    }
    missing = [k for k, v in required.items() if not v]
    elapsed = int((time.monotonic() - t0) * 1000)
    if missing:
        return CheckResult("env_config", "fail",
                           f"Missing: {', '.join(missing)}",
                           hint="Settings → set credentials",
                           elapsed_ms=elapsed)
    return CheckResult("env_config", "pass",
                       f"{len(required)} required vars set",
                       elapsed_ms=elapsed)


def _run_db_health_check() -> CheckResult:
    """Verify DB accessible and profile pool exists."""
    t0 = time.monotonic()
    try:
        from sqlalchemy import func, select
        from ghosttraffic.db.session import db_session as SessionLocal
        from ghosttraffic.db.models import Profile
        with SessionLocal() as s:
            total = s.scalar(select(func.count()).select_from(Profile))
            elapsed = int((time.monotonic() - t0) * 1000)
            if total == 0:
                return CheckResult("db_health", "warn",
                                   "No profiles yet",
                                   hint="Dashboard → Generate Profiles",
                                   elapsed_ms=elapsed)
            return CheckResult("db_health", "pass",
                               f"{total} profiles in pool",
                               elapsed_ms=elapsed)
    except Exception as e:
        return CheckResult("db_health", "fail", f"DB error: {e!r}",
                           hint="Reinstall app",
                           elapsed_ms=int((time.monotonic()-t0)*1000))


def _run_recent_challenges_check() -> CheckResult:
    """Check if recent sessions got challenge-blocked."""
    t0 = time.monotonic()
    try:
        from sqlalchemy import func, select
        from ghosttraffic.db.session import db_session as SessionLocal
        from ghosttraffic.db.models import ProfileSession
        import datetime as dt
        since = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=1)
        with SessionLocal() as s:
            blocked = s.scalar(
                select(func.count()).select_from(ProfileSession)
                .where(ProfileSession.outcome == "challenge_block")
                .where(ProfileSession.started_at >= since)
            ) or 0
            total = s.scalar(
                select(func.count()).select_from(ProfileSession)
                .where(ProfileSession.started_at >= since)
            ) or 0
        elapsed = int((time.monotonic() - t0) * 1000)
        if total == 0:
            return CheckResult("recent_challenges", "pass",
                               "No recent sessions to assess",
                               elapsed_ms=elapsed)
        ratio = blocked / total if total else 0
        if ratio >= 0.20:
            return CheckResult("recent_challenges", "fail",
                               f"{blocked}/{total} ({ratio:.0%}) blocked in last hour",
                               hint="Proxy burned — rotate SmartProxy session/geo",
                               elapsed_ms=elapsed)
        if ratio >= 0.05:
            return CheckResult("recent_challenges", "warn",
                               f"{blocked}/{total} ({ratio:.0%}) challenged",
                               hint="Watch trend; rotate if rising",
                               elapsed_ms=elapsed)
        return CheckResult("recent_challenges", "pass",
                           f"{blocked}/{total} challenges ({ratio:.0%})",
                           elapsed_ms=elapsed)
    except Exception as e:
        return CheckResult("recent_challenges", "warn",
                           f"Could not query: {e!r}",
                           elapsed_ms=int((time.monotonic()-t0)*1000))


def _run_profile_diversity_check() -> CheckResult:
    """Verify profile pool has geo + device diversity."""
    t0 = time.monotonic()
    try:
        from sqlalchemy import func, select
        from ghosttraffic.db.session import db_session as SessionLocal
        from ghosttraffic.db.models import Profile
        with SessionLocal() as s:
            countries = s.scalar(
                select(func.count(func.distinct(Profile.geo_country)))
                .select_from(Profile)) or 0
            devices = s.scalar(
                select(func.count(func.distinct(Profile.device_type)))
                .select_from(Profile)) or 0
            browsers = s.scalar(
                select(func.count(func.distinct(Profile.browser)))
                .select_from(Profile)) or 0
        elapsed = int((time.monotonic() - t0) * 1000)
        if countries < 2 or devices < 2:
            return CheckResult("profile_diversity", "warn",
                               f"{countries} countries, {devices} devices, {browsers} browsers",
                               hint="Add more variety in profile generation",
                               elapsed_ms=elapsed)
        return CheckResult("profile_diversity", "pass",
                           f"{countries} countries, {devices} devices, {browsers} browsers",
                           elapsed_ms=elapsed)
    except Exception as e:
        return CheckResult("profile_diversity", "warn", f"{e!r}",
                           elapsed_ms=int((time.monotonic()-t0)*1000))


def _run_clock_sanity_check() -> CheckResult:
    """Verify system clock not wildly off."""
    t0 = time.monotonic()
    try:
        import datetime as dt
        now = dt.datetime.now(dt.timezone.utc)
        year = now.year
        elapsed = int((time.monotonic() - t0) * 1000)
        if year < 2024 or year > 2030:
            return CheckResult("clock_sanity", "fail",
                               f"System year {year} out of bounds",
                               hint="Fix system clock NTP sync",
                               elapsed_ms=elapsed)
        return CheckResult("clock_sanity", "pass",
                           f"System clock OK ({now.isoformat()[:19]}Z)",
                           elapsed_ms=elapsed)
    except Exception as e:
        return CheckResult("clock_sanity", "warn", f"{e!r}",
                           elapsed_ms=int((time.monotonic()-t0)*1000))


async def run_full_scan(country: str = "US") -> dict[str, Any]:
    """Run every check and return a consolidated report."""
    t0 = time.monotonic()
    checks = [
        await _run_stealth_layer_check(),
        _run_env_sanity_check(),
        _run_db_health_check(),
        _run_profile_diversity_check(),
        _run_recent_challenges_check(),
        _run_clock_sanity_check(),
    ]
    env_check = next((c for c in checks if c.name == "env_config"), None)
    if env_check and env_check.status == "pass":
        try:
            canary = await asyncio.to_thread(_run_proxy_canary_check, country)
            checks.append(canary)
        except Exception as e:
            checks.append(CheckResult("proxy_canary", "warn",
                                      f"Threaded canary error: {e!r}",
                                      hint="Retry on next scan"))

    passed = sum(1 for c in checks if c.status == "pass")
    warned = sum(1 for c in checks if c.status == "warn")
    failed = sum(1 for c in checks if c.status == "fail")
    if failed > 0:
        verdict = "fail"
    elif warned > 0:
        verdict = "warn"
    else:
        verdict = "pass"

    return {
        "verdict": verdict,
        "passed": passed,
        "warned": warned,
        "failed": failed,
        "checks": [asdict(c) for c in checks],
        "elapsed_ms": int((time.monotonic() - t0) * 1000),
    }
