"""Settings endpoints — read + write the user-scope .env file.

Credentials file lives at ~/.ghosttraffic/.env — that path works on any OS
(the home dir is writable; Program Files is not) and uvicorn/dotenv both
read it on backend start if GT_CONFIG_PATH points there, which
backend_entry.py does in the frozen build.

GET /settings returns a mask-safe snapshot: non-secret flags are plain,
secret fields show either empty string (unset) or '***' (set), never the
real value. POST /settings takes any subset of known fields and rewrites
the .env file atomically; it also sets os.environ so the running process
picks up the change without a restart for anything that re-reads the env
each call (Adsterra API key, alert webhooks, RAM mode)."""

from __future__ import annotations

import functools
import logging
import os
import tempfile
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ghosttraffic.security.auth import require_token

_log = logging.getLogger(__name__)


def _safe(fn):
    """Convert unexpected errors to 422 with a readable message so UI toast
    isn't a mystery '500'."""
    @functools.wraps(fn)
    def wrap(*a, **kw):
        try:
            return fn(*a, **kw)
        except HTTPException:
            raise
        except Exception as e:
            _log.exception("settings route %s failed", fn.__name__)
            raise HTTPException(422, f"{fn.__name__}: {type(e).__name__}: {e}")
    return wrap


settings_router = APIRouter(prefix="/settings", tags=["settings"],
                             dependencies=[Depends(require_token)])


# Every field the Settings UI can read/write. Secrets are masked in GET.
# Order here is the order they appear in the generated .env file.
_SECRET_KEYS = {
    "PACKETSTREAM_PASSWORD", "IPROYAL_PASSWORD", "BRIGHTDATA_PASSWORD",
    "OXYLABS_PASSWORD", "SMARTPROXY_PASSWORD",
    "ADSTERRA_API_KEY", "GT_API_TOKEN", "GT_SECRET_KEY",
    "GT_POSTBACK_SECRET", "GT_STATE_KEY",
    "SLACK_ALERT_WEBHOOK_URL", "DISCORD_ALERT_WEBHOOK_URL",
    "TELEGRAM_BOT_TOKEN", "ALERT_WEBHOOK_URL",
}

_KNOWN_KEYS = [
    # Proxy
    "PACKETSTREAM_USERNAME", "PACKETSTREAM_PASSWORD",
    "IPROYAL_USERNAME", "IPROYAL_PASSWORD",
    "BRIGHTDATA_USERNAME", "BRIGHTDATA_PASSWORD",
    "OXYLABS_USERNAME", "OXYLABS_PASSWORD",
    "SMARTPROXY_USERNAME", "SMARTPROXY_PASSWORD",
    "SMARTPROXY_HOST", "SMARTPROXY_PORT",
    # v0.12.151 — comma-separated ASN whitelist for residential ISP
    # selection (e.g. "7922,701,7018,21928,20115,22773,209"). Empty
    # = SmartProxy pool default (any ASN, includes datacenter leaks).
    "SMARTPROXY_ASN_WHITELIST",
    # Adsterra
    "ADSTERRA_API_KEY",
    # Alerts
    "SLACK_ALERT_WEBHOOK_URL", "DISCORD_ALERT_WEBHOOK_URL",
    "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID",
    "ALERT_WEBHOOK_URL",
    # Postback
    "GT_POSTBACK_SECRET",
    # Runtime flags (non-secret)
    "GT_RAM_MODE", "GT_RESOURCE_BLOCK_MODE",
    "GT_CURL_IMPERSONATE_FLAVOR",
    "GT_DIRECT_MODE",  # test mode: use local WiFi, no proxy
    "GT_HEADLESS",     # 0 = show Chromium windows; 1 = run hidden
    "GT_SPREAD_MODE",  # v0.12.141 — timing spread for daily sessions.
                        #     "natural" (default): peak-weighted diurnal
                        #     curve matching real blog traffic.
                        #     "waking": flat 8am-10pm local per visitor.
                        #     "even": uniform 24-hour spread.
                        #     "aggressive": concentrated evening peak.
    "GT_USE_CHROME",   # 1 = use real Google Chrome (not Chromium);
                        #     requires Chrome installed on the user's PC.
                        #     Fixes "ads not showing" on Adsterra/Monetag
                        #     because they detect Playwright-Chromium as bot.
    "GT_MOBILE_SHARE", # 0.0-1.0; fraction of new profiles that are
                        #     mobile (iOS/Android) vs desktop. Default 0.90.
                        #     Real web is ~60% mobile — bump higher if chef
                        #     wants mostly mobile traffic.
    "GT_FULL_SPOOF",   # 1 = per-profile spoof UA/Sec-CH-UA/WebGL/fonts/
                        #     codecs for max uniqueness (default on).
                        #     0 = lean natural fingerprint only (safer if
                        #     ads show "no-fill" after spoof enabled).
    # Maintenance cron
    "GT_CRON_ENABLED",        # default "1"
    "GT_BACKUP_RETENTION",    # daily DB backups to keep, default 7
    # Per-domain rate limiter
    "GT_DEFAULT_DOMAIN_RPM",  # per-hostname requests per minute cap
    # Realism toggles
    "GT_COOKIE_WARMUP",       # 1 = warm up fresh profile cookie jar
    "GT_MULTI_TAB",           # 1 = open 1-2 background tabs per session
    "GT_FORM_FILL_PROB",      # 0..1, chance of typing in a search box
    "GT_POPUNDER_CLICK_PROB", # 0..1, chance of safe page-click per session
    # Warmup tuning (visits to 1-2 decoy sites before target, for realism)
    "GT_WARMUP_SKIP",         # 1 = skip decoys entirely (fastest test)
    "GT_WARMUP_DWELL_MIN",    # seconds per decoy, min (default 20)
    "GT_WARMUP_DWELL_MAX",    # seconds per decoy, max (default 45)
    # Intent simulation + multi-page browsing (CPM boosters)
    "GT_MULTI_PAGE",          # 1 = click 1-3 internal links per session
    "GT_INTENT_SIM",          # 1 = hover products + use site search box
    "GT_TARGET_DWELL_MIN",    # seconds on target page, min (default 90)
    "GT_TARGET_DWELL_MAX",    # seconds on target page, max (default 300)
    # Post-click landing behavior (CPA signal booster, safe — no form fill)
    "GT_POST_CLICK_SIM",      # 1 = run landing-page sim after smartlink
    "GT_CTA_CLICK_PROB",      # 0..1, chance of clicking Download/Install
    "GT_RETURN_TO_ORIGIN_PROB", # 0..1, chance of going back to target
    # Auto profile restock (keep pool at target without manual Generate)
    "GT_PROFILE_AUTO_RESTOCK",  # 1 = auto-generate when pool drops
    "GT_PROFILE_POOL_TARGET",   # desired size of active+nursery pool
    "GT_PROFILE_RESTOCK_BATCH", # max profiles created per restock run
]


def _env_path() -> Path:
    override = os.environ.get("GT_ENV_FILE")
    if override:
        return Path(override)
    return Path.home() / ".ghosttraffic" / ".env"


def _read_env() -> dict[str, str]:
    p = _env_path()
    if not p.exists():
        return {}
    out: dict[str, str] = {}
    for raw in p.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            continue
        k, _, v = line.partition("=")
        k = k.strip()
        v = v.strip()
        if v.startswith(("'", '"')) and v.endswith(v[0]) and len(v) >= 2:
            v = v[1:-1]
        out[k] = v
    return out


def _atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # Write to sibling tmp file then os.replace — atomic on POSIX and Windows.
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8",
                                      dir=path.parent, delete=False,
                                      prefix=".env.", suffix=".tmp") as tf:
        tf.write(content)
        tmp = Path(tf.name)
    try:
        tmp.chmod(0o600)
    except OSError:
        pass  # Windows ignores
    # Windows file-lock retry: Defender / Search indexer briefly opens
    # the new tmp file for scanning, which makes os.replace() raise
    # PermissionError("The process cannot access the file because it is
    # being used by another process."). Retry with growing backoff up
    # to ~4s — chef's Defender scan has been seen to hold the file
    # longer than our original 400ms window.
    import time
    last_err: Exception | None = None
    delays = [0.05, 0.1, 0.2, 0.3, 0.5, 0.5, 0.5, 0.75, 1.0, 1.0]
    for d in delays:
        try:
            os.replace(tmp, path)
            return
        except PermissionError as e:
            last_err = e
            time.sleep(d)
    # Last-ditch fallback: write the file in place instead of swapping.
    # Not atomic, but the file does get the new contents, and chef's
    # Save stops failing. Better than a hard error.
    try:
        path.write_text(content, encoding="utf-8")
        try:
            tmp.unlink()
        except OSError:
            pass
        return
    except Exception:
        pass
    # Really gave up — clean up tmp and raise with a helpful hint.
    try:
        tmp.unlink()
    except OSError:
        pass
    hint = (" — Windows Defender is scanning " + str(path.name)
            + ". Add " + str(path.parent)
            + " to Defender exclusions, or edit the .env file manually.")
    raise PermissionError(str(last_err) + hint)  # type: ignore[arg-type]


def _mask(k: str, v: str) -> str:
    if not v:
        return ""
    if k in _SECRET_KEYS:
        return "***"
    return v


@settings_router.get("")
@_safe
def get_settings() -> dict:
    env = _read_env()
    live = {k: env.get(k, os.environ.get(k, "")) for k in _KNOWN_KEYS}
    return {
        "path": str(_env_path()),
        "env_file_exists": _env_path().exists(),
        "values": {k: _mask(k, live[k]) for k in _KNOWN_KEYS},
        "secret_keys": sorted(_SECRET_KEYS),
    }


class SettingsUpdate(BaseModel):
    # Every field is optional; only passed keys are updated.
    # '***' sent back untouched means "don't change this one" (UI echo of mask).
    values: dict[str, str] = Field(default_factory=dict)


@settings_router.post("")
@_safe
def post_settings(upd: SettingsUpdate) -> dict:
    existing = _read_env()
    for k, v in upd.values.items():
        if k not in _KNOWN_KEYS:
            # Reject unknown — prevents writing arbitrary env from UI.
            raise HTTPException(status_code=400, detail=f"unknown key: {k}")
        if v == "***":
            # UI echoed back the mask — keep the existing value untouched.
            continue
        # Defensive: an older UI version (<= 0.12.18) pre-filled the
        # masked field with "***", so if chef typed on top of it the
        # payload arrived as "***realvalue". Strip any leading mask
        # tokens so what lands in .env is the actual credential. If the
        # entire input was mask tokens (chef retyped nothing), keep the
        # existing value rather than blanking it.
        was_masked = v.startswith("***")
        while v.startswith("***"):
            v = v[3:]
        if was_masked and v == "":
            continue
        if v == "":
            existing.pop(k, None)
            os.environ.pop(k, None)
        else:
            existing[k] = v
            os.environ[k] = v

    # Keep file ordered: KNOWN_KEYS first in canonical order, then any
    # extras we didn't write (so hand-added keys survive).
    lines = [
        "# GhostTraffic configuration — edited from Settings tab.",
        "# Secrets live here; do not share this file.",
        "",
    ]
    for k in _KNOWN_KEYS:
        if k in existing:
            v = existing[k]
            # Quote if value has whitespace, #, or quote chars.
            if any(ch in v for ch in (" ", "\t", "#", '"', "'")):
                v = '"' + v.replace('"', '\\"') + '"'
            lines.append(f"{k}={v}")
    extras = [k for k in existing if k not in _KNOWN_KEYS]
    if extras:
        lines.extend(["", "# Extra keys (hand-added, preserved):"])
        for k in extras:
            v = existing[k]
            if any(ch in v for ch in (" ", "\t", "#", '"', "'")):
                v = '"' + v.replace('"', '\\"') + '"'
            lines.append(f"{k}={v}")
    lines.append("")
    _atomic_write(_env_path(), "\n".join(lines))
    # v0.12.66 — lifecycle marker so chef sees "settings saved" in
    # Debug tab (useful when a save silently fails to persist on disk,
    # e.g. previously the .env.tmp PermissionError bug).
    try:
        from ghosttraffic.obs.debug import activity as _act
        changed = [k for k in upd.values if k != "***"]
        _act("settings.save", changed=changed, path=str(_env_path()))
    except Exception:
        pass
    return {"ok": True, "path": str(_env_path()),
            "written_keys": [k for k in upd.values if k != "***"]}


class ProxyTestRequest(BaseModel):
    provider: str   # "packetstream" | "iproyal" | "brightdata" | "oxylabs" | "smartproxy"
    country: str = "US"


@settings_router.post("/test-proxy")
@_safe
def test_proxy(req: ProxyTestRequest) -> dict:
    """Chef clicks 'Test connection' in Settings → this mints one proxy
    URL using the stored creds for the chosen provider, fetches an IP
    probe through it, and returns a diagnosis chef can act on (success
    with IP+country+ISP, or the specific error — 407 auth, 403 banned,
    timeout). Without this, the only feedback on bad creds is a cryptic
    canary_fail line buried in Debug. 15s max."""
    import importlib
    from ghosttraffic.proxies.canary import verify as _verify
    provider_name = (req.provider or "").lower().strip()
    mapping = {
        "packetstream": ("ghosttraffic.proxies.packetstream", "PacketStreamProvider"),
        "iproyal":      ("ghosttraffic.proxies.iproyal",      "IPRoyalProvider"),
        "brightdata":   ("ghosttraffic.proxies.brightdata",   "BrightDataProvider"),
        "oxylabs":      ("ghosttraffic.proxies.oxylabs",      "OxylabsProvider"),
        "smartproxy":   ("ghosttraffic.proxies.smartproxy",   "SmartProxyProvider"),
    }
    if provider_name not in mapping:
        return {"ok": False, "error": f"unknown provider: {req.provider}"}
    mod_name, cls_name = mapping[provider_name]
    try:
        mod = importlib.import_module(mod_name)
        provider = getattr(mod, cls_name)()
    except Exception as e:
        return {"ok": False, "error": f"provider init failed: "
                                        f"{type(e).__name__}: {e}"}
    # v0.12.65 — residential proxy pools (SmartProxy especially)
    # occasionally return a territory IP (AS/GU/PR/VI/MP for US,
    # IM/GG/JE for GB, etc.) even when the plan DOES cover the
    # requested country — it's a pool-rotation artefact, not a
    # plan issue. A single probe can fail even on a healthy plan.
    # Retry up to 3 times with fresh session tokens; only report
    # mismatch when every retry failed.
    import secrets as _sec
    tries = 3
    res = None
    endpoint = None
    attempts: list[str] = []
    for attempt in range(1, tries + 1):
        tok = f"test{_sec.token_hex(3)}"  # 10 alnum, within SmartProxy 4–12
        try:
            endpoint = provider.mint(req.country, city=None,
                                      session_token=tok)
        except Exception as e:
            return {"ok": False, "provider": provider_name,
                    "error": f"mint failed (credentials missing?): "
                              f"{type(e).__name__}: {e}"}
        try:
            res = _verify(endpoint, expected_country=req.country)
        except Exception as e:
            return {"ok": False, "provider": provider_name,
                    "error": f"probe crashed: {type(e).__name__}: {e}"}
        if res.ok:
            break  # perfect probe, stop retrying
        # record what we got on this attempt for the hint
        attempts.append(f"{res.country or '?'}/{res.ip or '?'}")
        # Only retry on country mismatch — 407/timeout/datacenter etc.
        # don't improve with more tries, so fail fast on those.
        country_ok = (not res.country) or res.country == req.country.upper()
        if country_ok:
            break

    # v0.12.64 — surface the exact sub-account username and proxy host
    # used for the test, so chef can diff against the SmartProxy
    # dashboard's "Proxy Setup" tab when a country mismatch comes back.
    used_user = endpoint.username.split("_")[0] if endpoint.username else ""
    used_host = endpoint.host

    # Country-mismatch diagnosis: translate the ISO code chef is
    # seeing into a readable hint so they can act without decoding
    # "AS = American Samoa" themselves.
    hint = None
    actual = res.country or ""
    if actual and actual != req.country.upper():
        _COUNTRY_NAMES = {
            "AS": "American Samoa", "GU": "Guam", "PR": "Puerto Rico",
            "VI": "US Virgin Islands", "MP": "Northern Mariana Islands",
            "CA": "Canada", "MX": "Mexico", "GB": "United Kingdom",
            "DE": "Germany", "FR": "France", "RU": "Russia",
            "IN": "India", "JP": "Japan", "KR": "South Korea",
            "CN": "China", "BR": "Brazil",
        }
        name = _COUNTRY_NAMES.get(actual, actual)
        tried_str = " → ".join(attempts) if attempts else actual
        hint = (
            f"Got {actual} ({name}) instead of {req.country} after "
            f"{tries} tries ({tried_str}). "
            f"Sub-account: '{used_user}' · host: '{used_host}'. "
            f"If ALL tries returned a non-{req.country} IP, your "
            f"SmartProxy plan likely doesn't include the {req.country} "
            f"pool (dashboard → Plans / Add Geo). "
            f"If the username looks wrong, dashboard → Proxy Setup → "
            f"copy Username EXACTLY and paste in Settings."
        )

    return {
        "ok": bool(res.ok),
        "provider": provider_name,
        "expected_country": req.country,
        "ip": res.ip,
        "actual_country": res.country,
        "city": res.city,
        "isp": res.isp,
        "asn": res.asn,
        "issues": res.issues,
        "sub_account_used": used_user,
        "host_used": used_host,
        "tries": tries,
        "attempts": attempts,
        "hint": hint,
    }


@settings_router.get("/readiness")
@_safe
def readiness() -> dict:
    """Quick health gate for the UI: does the backend have what it needs
    to actually run sessions? Returns a list of blocking issues so the
    Dashboard can show a prominent banner before a chef hits Start and
    gets confused by silent 'no proxy router; skipping job' errors."""
    env = {**_read_env(), **{k: os.environ.get(k, "")
                              for k in _KNOWN_KEYS}}
    issues: list[dict] = []

    direct = env.get("GT_DIRECT_MODE", "").strip() in ("1", "true", "yes")
    proxy_pairs = [
        ("PacketStream", "PACKETSTREAM_USERNAME", "PACKETSTREAM_PASSWORD"),
        ("IPRoyal",      "IPROYAL_USERNAME",      "IPROYAL_PASSWORD"),
        ("BrightData",   "BRIGHTDATA_USERNAME",   "BRIGHTDATA_PASSWORD"),
        ("Oxylabs",      "OXYLABS_USERNAME",      "OXYLABS_PASSWORD"),
        ("SmartProxy",   "SMARTPROXY_USERNAME",   "SMARTPROXY_PASSWORD"),
    ]
    any_proxy = any(env.get(u) and env.get(p) for _, u, p in proxy_pairs)

    if not any_proxy and not direct:
        issues.append({
            "level": "error",
            "key": "proxy_or_direct_mode",
            "message": "No proxy credentials AND direct mode is OFF — "
                       "workers will refuse every job.",
            "fix": "Settings → paste SmartProxy (or any provider) "
                   "username + password, OR set GT_DIRECT_MODE=1 for "
                   "WiFi test mode.",
        })

    if not env.get("ADSTERRA_API_KEY"):
        issues.append({
            "level": "warn",
            "key": "adsterra_api_key",
            "message": "ADSTERRA_API_KEY unset — Guard sweep (auto "
                       "throttle/pause) won't run; revenue stats stay "
                       "offline.",
            "fix": "Settings → paste Adsterra API key.",
        })

    return {
        "ready": not any(i["level"] == "error" for i in issues),
        "mode": "direct" if direct else ("proxy" if any_proxy
                                          else "unconfigured"),
        "issues": issues,
    }


@settings_router.get("/postback-url/{campaign_id}")
@_safe
def postback_url(campaign_id: str, host: str = "http://localhost:8787") -> dict:
    """Build the Adsterra S2S URL for a campaign — no CLI needed."""
    import hmac
    import hashlib
    secret = os.environ.get("GT_POSTBACK_SECRET", "")
    base = f"{host.rstrip('/')}/postback/{campaign_id}"
    qs = "clickid={subid}&revenue={revenue}&status={status}&geo={geo}"
    if secret:
        # Adsterra-side sig uses the campaign_id as the signable payload.
        sig = hmac.new(secret.encode(), campaign_id.encode(),
                       hashlib.sha256).hexdigest()[:16]
        qs += f"&sig={sig}"
    return {"url": f"{base}?{qs}"}
