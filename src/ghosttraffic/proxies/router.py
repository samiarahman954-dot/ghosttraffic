from __future__ import annotations

import logging
from typing import Iterable

from ghosttraffic.obs.metrics_prom import prom
from ghosttraffic.proxies.base import ProxyProvider
from ghosttraffic.proxies.brightdata import BrightDataProvider
from ghosttraffic.proxies.canary import verify
from ghosttraffic.proxies.circuit import breaker
from ghosttraffic.proxies.iproyal import IPRoyalProvider
from ghosttraffic.proxies.models import ProxyEndpoint, ProxyLease
from ghosttraffic.proxies.oxylabs import OxylabsProvider
from ghosttraffic.proxies.packetstream import PacketStreamProvider
from ghosttraffic.proxies.smartproxy import SmartProxyProvider
from ghosttraffic.proxies.store import StickyStore

log = logging.getLogger(__name__)


class ProxyRouter:
    def __init__(self, providers: Iterable[ProxyProvider],
                 store: StickyStore | None = None) -> None:
        self._providers = list(providers)
        if not self._providers:
            raise RuntimeError("ProxyRouter needs at least one provider")
        self._store = store or StickyStore()

    @classmethod
    def default(cls) -> "ProxyRouter":
        providers: list[ProxyProvider] = []
        for cls_ in (PacketStreamProvider, IPRoyalProvider,
                     BrightDataProvider, OxylabsProvider, SmartProxyProvider):
            try:
                providers.append(cls_())
            except RuntimeError as e:
                log.info("%s disabled: %s", cls_.__name__, e)
        if not providers:
            raise RuntimeError(
                "No proxy providers configured — set credentials in .env"
            )
        return cls(providers)

    def acquire(self, *, profile_id: str, country: str,
                city: str | None = None, expected_isp: str | None = None,
                ttl_seconds: int | None = None, reuse_sticky: bool = True,
                verify_leak: bool = True,
                verify_city: str | None = None) -> ProxyLease:
        # Default sticky 30 min (was 10) — SmartProxy sometimes rotates
        # IP after 2-3 min TCP idle despite sticky setting. 30 min
        # tolerance keeps the same IP across the whole visit, so a
        # detector doesn't see "same fingerprint + 2 different IPs" mid-
        # visit (the classic proxy-swap signal).
        ttl = ttl_seconds or 1800
        prev = self._store.get(profile_id) if reuse_sticky else None
        prev_token = prev.get("token") if prev else None
        prev_provider = prev.get("provider") if prev else None

        tried: list[str] = []
        last_err: Exception | None = None

        for provider in self._providers:
            if not provider.supports_country(country):
                continue
            if not breaker.allow(provider.name, country):
                tried.append(f"{provider.name}:circuit_open")
                continue

            token = prev_token if provider.name == prev_provider else None
            try:
                endpoint = provider.mint(country=country, city=city,
                                         session_token=token, ttl_seconds=ttl)
            except Exception as e:
                last_err = e
                tried.append(f"{provider.name}:{e!r}")
                breaker.record(provider.name, country, False)
                continue

            if not verify_leak:
                return self._finish(profile_id, endpoint)

            # v0.12.65 — residential pools occasionally rotate to a
            # territory IP (US→AS/GU/PR/VI, GB→IM/GG/JE). The plan is
            # fine, the pool is fine, it's just one unlucky IP. Retry
            # up to 3 times with fresh session tokens on country
            # mismatch BEFORE declaring the provider dead for this
            # profile. Permanent errors (407, timeout, datacenter)
            # fail immediately — those don't improve with retries.
            canary = verify(endpoint, expected_country=country,
                            expected_isp=expected_isp,
                            expected_city=verify_city or city)
            if (not canary.ok) and canary.country \
                    and canary.country != country.upper() \
                    and not canary.is_datacenter \
                    and not any("407" in str(i) or "auth" in str(i).lower()
                                or "timeout" in str(i).lower()
                                for i in canary.issues):
                import secrets as _sec
                for _ in range(2):  # 2 retries = 3 total attempts
                    retry_token = f"r{_sec.token_hex(3)}"
                    try:
                        endpoint = provider.mint(country=country, city=city,
                                                  session_token=retry_token,
                                                  ttl_seconds=ttl)
                    except Exception:
                        break
                    canary = verify(endpoint, expected_country=country,
                                    expected_isp=expected_isp,
                                    expected_city=verify_city or city)
                    if canary.ok:
                        break
            key = f"{provider.name}:{country}"
            self._store.health_mark(key, canary.ok)
            breaker.record(provider.name, country, canary.ok)
            prom.inc("gt_proxy_canary_total", {
                "provider": provider.name, "country": country,
                "ok": "1" if canary.ok else "0",
            })

            # v0.12.88 — reputation second-pass: even if canary says ok
            # (geo matches), reject if ASN/ISP looks like a datacenter
            # or cloud-hosting network. Those are tier-1 bot blocks
            # on sight at Akamai/DataDome.
            if canary.ok:
                from ghosttraffic.proxies.reputation import is_datacenter_asn
                if is_datacenter_asn(getattr(canary, "asn", None),
                                     getattr(canary, "isp", None)):
                    canary.ok = False
                    canary.issues = list(canary.issues) + [
                        f"datacenter ASN/ISP flagged: "
                        f"asn={getattr(canary, 'asn', None)} "
                        f"isp={getattr(canary, 'isp', None)}"
                    ]
                    log.warning(
                        "reputation reject provider=%s country=%s asn=%s "
                        "isp=%s — would trigger tier-1 bot blocks",
                        provider.name, country,
                        getattr(canary, "asn", None),
                        getattr(canary, "isp", None),
                    )

            # v0.12.92: burn check — if canary IP is in the 24h burn
            # list (prior session hit a block page on it), reject and
            # try the next provider. Prevents re-handing out contaminated
            # IPs that will fail a tier-1 detection again.
            if canary.ok:
                try:
                    from ghosttraffic.proxies.ip_burn import is_burned
                    if canary.ip and is_burned(canary.ip):
                        canary.ok = False
                        canary.issues = list(canary.issues) + [
                            f"IP {canary.ip} on 24h burn list"
                        ]
                        log.warning(
                            "ip_burn reject provider=%s country=%s ip=%s "
                            "— previously hit block page",
                            provider.name, country, canary.ip,
                        )
                except Exception:
                    pass

            if not canary.ok:
                tried.append(f"{provider.name}:canary_fail:{canary.issues}")
                log.warning("canary fail provider=%s country=%s issues=%s",
                            provider.name, country, canary.issues)
                # v0.12.48: Surface 407 (proxy auth) failures loud and
                # early — chef's typo in SmartProxy password previously
                # produced only a cryptic "canary fail" line in logs
                # that was easy to miss. Now a Telegram alert fires
                # once per provider per 10 min cooldown.
                _maybe_alert_proxy_auth(
                    provider.name, country, canary.issues)
                self._store.drop(profile_id)
                continue

            lease = ProxyLease(
                profile_id=profile_id, endpoint=endpoint,
                verified_ip=canary.ip, verified_asn=canary.asn,
                verified_isp=canary.isp, verified_country=canary.country,
            )
            # v0.12.66 — Debug-tab timeline marker (not a log line, so
            # stdout stays quiet; chef sees it in-app).
            try:
                from ghosttraffic.obs.debug import activity as _act
                _act("proxy.mint",
                     provider=provider.name,
                     country=canary.country or country,
                     city=canary.city or "?",
                     ip=canary.ip,
                     asn=canary.asn or "",
                     isp=(canary.isp or "")[:50])
            except Exception:
                pass
            self._finish(profile_id, endpoint, lease)
            return lease

        raise ProxyUnavailable(
            f"no provider could serve country={country} tried={tried} last_err={last_err!r}"
        )

    def release(self, lease: ProxyLease, *, success: bool) -> None:
        key = f"{lease.endpoint.provider}:{lease.endpoint.country}"
        self._store.health_mark(key, success)
        breaker.record(lease.endpoint.provider, lease.endpoint.country, success)
        if not success:
            self._store.drop(lease.profile_id)

    def health(self) -> dict[str, dict[str, int]]:
        out: dict[str, dict[str, int]] = {}
        for p in self._providers:
            for country in ("US", "GB", "CA", "AU", "DE",
                            "BG", "CH", "DJ", "FI"):
                ok, err = self._store.health_read(f"{p.name}:{country}")
                if ok or err:
                    out[f"{p.name}:{country}"] = {"ok": ok, "err": err}
        return out

    def circuit_status(self) -> dict:
        return breaker.status()

    def _finish(self, profile_id: str, endpoint: ProxyEndpoint,
                lease: ProxyLease | None = None) -> ProxyLease:
        self._store.put(
            profile_id,
            {
                "provider": endpoint.provider,
                "token": endpoint.sticky_token,
                "country": endpoint.country,
                "city": endpoint.city,
                "ip": lease.verified_ip if lease else None,
            },
            ttl_seconds=endpoint.ttl_seconds,
        )
        if lease is None:
            lease = ProxyLease(profile_id=profile_id, endpoint=endpoint)
        return lease


class ProxyUnavailable(RuntimeError):
    pass


# v0.12.48: proxy auth alert cooldown map (provider -> last fire epoch)
_last_auth_alert: dict[str, float] = {}
_AUTH_ALERT_COOLDOWN_S = 600  # 10 min — don't spam chef every canary


def _maybe_alert_proxy_auth(provider: str, country: str,
                             issues: list[str] | None) -> None:
    """Fire an alert if canary issues look like a credential problem
    (407 Proxy Authentication Required, bad user/pass, host mismatch).

    Rate-limited per provider to avoid spamming chef's Telegram when
    every session fails back-to-back from the same wrong password."""
    import time
    if not issues:
        return
    joined = " | ".join(str(i) for i in issues).lower()
    auth_markers = ("407", "proxy authentication",
                    "authentication required",
                    "access denied", "invalid credentials")
    # v0.12.55: ALSO treat 429 / "rate limit" / "too many requests" as a
    # reportable signal so chef knows SmartProxy is throttling (usually
    # means the account hit its parallel-session quota for the plan).
    rate_markers = ("429", "too many requests", "rate limit",
                    "rate_limit", "quota exceeded")
    is_auth = any(m in joined for m in auth_markers)
    is_rate = any(m in joined for m in rate_markers)
    if not (is_auth or is_rate):
        return  # canary failed for a different reason (geo, latency)
    now = time.time()
    last = _last_auth_alert.get(provider, 0)
    if now - last < _AUTH_ALERT_COOLDOWN_S:
        return
    _last_auth_alert[provider] = now
    # v0.12.49: evict stale entries (> 24h) so the dict stays tiny
    # even under long-running sessions with many providers.
    stale_cutoff = now - 24 * 3600
    for stale_key in [k for k, t in _last_auth_alert.items() if t < stale_cutoff]:
        _last_auth_alert.pop(stale_key, None)
    if is_rate:
        msg = (f"Proxy RATE-LIMITED: provider={provider} country={country} — "
               f"SmartProxy throttle hit. Lower concurrency in Dashboard "
               f"or wait a few minutes. Detail: "
               f"{issues[0] if issues else 'unknown'}")
    else:
        msg = (f"Proxy AUTH FAIL: provider={provider} country={country} — "
               f"check SmartProxy user/password in Settings. "
               f"Detail: {issues[0] if issues else 'unknown'}")
    try:
        import asyncio
        from ghosttraffic.obs.alerts import alert_sink
        try:
            loop = asyncio.get_event_loop()
            if loop.is_running():
                loop.create_task(alert_sink.emit(
                    ("proxy_rate_limit" if is_rate else "proxy_auth_fail"),
                    "ghosttraffic", msg))
            else:
                asyncio.run(alert_sink.emit(
                    ("proxy_rate_limit" if is_rate else "proxy_auth_fail"),
                    "ghosttraffic", msg))
        except RuntimeError:
            asyncio.run(alert_sink.emit(
                ("proxy_rate_limit" if is_rate else "proxy_auth_fail"),
                "ghosttraffic", msg))
    except Exception as e:
        log.warning("proxy auth alert dispatch failed: %r", e)
