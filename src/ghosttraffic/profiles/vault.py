from __future__ import annotations

import threading
import uuid
from datetime import datetime, timedelta, timezone
from typing import Iterable

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.orm import Session

# v0.12.128 — module-level lock serializes acquire() across workers.
# SQLite doesn't honour with_for_update(skip_locked=True) (silently
# no-ops), so two concurrent workers could both see the same profile
# as unlocked, both write locked_by, and run the same profile in
# parallel. Lock is held only for the DB read + lock-write (fast),
# not during the session work itself (which releases it immediately
# after the lock row is committed).
_ACQUIRE_LOCK = threading.Lock()

from ghosttraffic.config import settings
from ghosttraffic.db.models import (
    BrowserFamily,
    DeviceType,
    OSFamily,
    Profile,
    ProfileState,
)
from ghosttraffic.profiles.schema import ProfileBlueprint


def _dialect_name(session: Session) -> str | None:
    try:
        bind = session.get_bind()
    except Exception:
        return None
    return bind.dialect.name if bind else None


class ProfileVault:
    def __init__(self, session: Session) -> None:
        self.s = session

    def bulk_create(self, blueprints: Iterable[ProfileBlueprint]) -> list[uuid.UUID]:
        ids: list[uuid.UUID] = []
        for bp in blueprints:
            row = Profile(
                id=uuid.uuid4(),
                label=bp.label,
                state=ProfileState.nursery,
                device_type=DeviceType(bp.device_type),
                os_family=OSFamily(bp.os_family),
                os_version=bp.os_version,
                manufacturer=bp.manufacturer,
                device_model=bp.device_model,
                browser=BrowserFamily(bp.browser),
                browser_version=bp.browser_version,
                user_agent=bp.user_agent,
                screen_width=bp.screen_width,
                screen_height=bp.screen_height,
                device_pixel_ratio=bp.device_pixel_ratio,
                color_depth=bp.color_depth,
                touch_points=bp.touch_points,
                cpu_cores=bp.cpu_cores,
                device_memory_gb=bp.device_memory_gb,
                gpu_vendor=bp.gpu_vendor,
                gpu_renderer=bp.gpu_renderer,
                timezone=bp.timezone,
                languages=bp.languages,
                accept_language=bp.accept_language,
                geo_country=bp.geo_country,
                geo_city=bp.geo_city,
                geo_lat=bp.geo_lat,
                geo_lng=bp.geo_lng,
                expected_isp=bp.expected_isp,
                canvas_seed=bp.canvas_seed,
                webgl_seed=bp.webgl_seed,
                audio_seed=bp.audio_seed,
                client_rects_seed=bp.client_rects_seed,
                mouse_speed_mu=bp.mouse_speed_mu,
                mouse_speed_sigma=bp.mouse_speed_sigma,
                click_precision_sigma=bp.click_precision_sigma,
                scroll_velocity_mu=bp.scroll_velocity_mu,
                reading_wpm=bp.reading_wpm,
                typing_wpm=bp.typing_wpm,
                active_hours=bp.active_hours,
                weekend_active=bp.weekend_active,
                chronotype=bp.chronotype,
                interests=bp.interests,
                search_keywords=bp.search_keywords,
                preferred_sites=bp.preferred_sites,
                fonts=bp.fonts,
            )
            self.s.add(row)
            ids.append(row.id)
        self.s.flush()
        return ids

    def get(self, pid: uuid.UUID) -> Profile | None:
        return self.s.get(Profile, pid)

    def by_label(self, label: str) -> Profile | None:
        return self.s.execute(
            select(Profile).where(Profile.label == label)
        ).scalar_one_or_none()

    def count_by_state(self) -> dict[str, int]:
        rows = self.s.execute(
            select(Profile.state, func.count(Profile.id)).group_by(Profile.state)
        ).all()
        return {state.value: int(n) for state, n in rows}

    def acquire(self, worker_id: str, *, state: ProfileState = ProfileState.active,
                country: str | None = None,
                device_type: DeviceType | None = None) -> Profile | None:
        # v0.12.128 — serialize with_for_update-less SQLite: hold the
        # module lock while we read-then-write the lock row so two
        # workers can't race on the same profile.
        with _ACQUIRE_LOCK:
            return self._acquire_locked(worker_id, state=state,
                                          country=country,
                                          device_type=device_type)

    def _acquire_locked(self, worker_id: str, *,
                          state: ProfileState = ProfileState.active,
                          country: str | None = None,
                          device_type: DeviceType | None = None) -> Profile | None:
        now = datetime.now(timezone.utc)
        # Minimum 1h between sessions. Per-profile power-law cooldown
        # (1h-48h) applied in post-filter below so real distribution
        # isn't a flat 8h band.
        rest_cutoff = now - timedelta(hours=1)
        lock_until = now + timedelta(seconds=settings.vault.lock_ttl_seconds)

        # Allowed states — active by default; when active pool is empty
        # fall through to nursery so a fresh-generated pool can start
        # serving traffic right away instead of waiting the full 7-day
        # warm-up. Env var GT_VAULT_ALLOW_NURSERY=0 keeps the strict
        # old behavior for anyone who wants it.
        import os as _os
        allow_nursery = _os.environ.get(
            "GT_VAULT_ALLOW_NURSERY", "1"
        ).strip() not in ("0", "false", "no", "")
        allowed_states = [state]
        if allow_nursery and state == ProfileState.active:
            allowed_states.append(ProfileState.nursery)

        # v0.12.180 — HARD BAN on non-Chromium browser families at
        # acquire time. v175's housekeep cron retires them lazily, but
        # chef's Sentinel visit 2027-01-02 03:35 was a Safari profile
        # (Bot 100 — "engine does not match" +50). Some path (a
        # Safari profile created before v171, housekeep failing
        # silently, nursery aging skipping them) was getting Safari
        # profiles into workers anyway. Filter directly at acquire so
        # it does not matter how Safari/Firefox got there: the session
        # simply refuses to use them.
        from ghosttraffic.db.models import BrowserFamily as _BF
        _non_chromium = (_BF.safari, _BF.safari_ios, _BF.firefox)
        conds = [
            Profile.state.in_(allowed_states),
            or_(Profile.locked_until.is_(None), Profile.locked_until < now),
            or_(Profile.last_seen.is_(None), Profile.last_seen < rest_cutoff),
            Profile.browser.notin_(_non_chromium),
        ]
        if country:
            conds.append(Profile.geo_country == country)
        if device_type:
            conds.append(Profile.device_type == device_type)

        # Soft preference: profiles whose chronotype active_hours
        # cover the current local hour come first. If none are
        # available we fall through to any eligible profile so the
        # queue never starves at off-hours.
        from ghosttraffic.behavior.humanize_timing import is_profile_active_hour
        # Prefer active profiles over nursery when both are allowed —
        # active profiles have 7+ days of seeded history and look more
        # trusted to ad networks. Nursery is only picked when no active
        # candidate exists.
        from sqlalchemy import case as _case
        state_order = _case(
            {ProfileState.active.value: 0, ProfileState.nursery.value: 1},
            value=Profile.state, else_=2,
        )
        stmt = (select(Profile).where(and_(*conds))
                .order_by(state_order,
                          Profile.last_seen.asc().nulls_first())
                .limit(10))  # pull a small candidate set to re-rank

        if _dialect_name(self.s) == "postgresql":
            stmt = stmt.with_for_update(skip_locked=True)

        candidates = list(self.s.execute(stmt).scalars().all())
        if not candidates:
            return None

        # Per-profile power-law cooldown — seed by profile id so each
        # profile's "readiness" is deterministic across pool restarts.
        from ghosttraffic.behavior.humanize_timing import cooldown_for_profile
        import random as _r
        ready: list[Profile] = []
        for c in candidates:
            if c.last_seen is None:
                ready.append(c)
                continue
            # v0.12.124 — normalize naive datetimes (older DB rows,
            # SQLite via SQLAlchemy returns naive) to aware UTC so the
            # subtraction below never raises TypeError.
            last_seen = c.last_seen
            if last_seen.tzinfo is None:
                last_seen = last_seen.replace(tzinfo=timezone.utc)
            seed_rng = _r.Random(str(c.id) + last_seen.isoformat())
            needed_h = cooldown_for_profile(seed_rng)
            elapsed_h = (now - last_seen).total_seconds() / 3600.0
            if elapsed_h >= needed_h:
                ready.append(c)
        if not ready:
            return None

        in_hours = [c for c in ready if is_profile_active_hour(c, now)]
        pool = in_hours if in_hours else ready

        # v0.12.68 — return-rhythm nudge. 15% of profiles are tagged
        # "weekly returners" with a stable preferred (DoW, hour) slot.
        # When NOW matches their slot, bump them to the front so real
        # habit-based repeat-visit patterns show in the traffic stream.
        # Non-returners (85%) all score 0 → fall back to original order.
        from ghosttraffic.behavior.return_rhythm import rhythm_score
        def _r_score(p: Profile) -> float:
            try:
                tz_off = 0  # vault runs in UTC, local offset done inside
                return rhythm_score(str(p.id), now, tz_offset_minutes=tz_off)
            except Exception:
                return 0.0
        pool.sort(key=_r_score, reverse=True)
        row = pool[0]

        row.locked_by = worker_id
        row.locked_until = lock_until
        self.s.flush()
        return row

    def release(self, pid: uuid.UUID, *, success: bool,
                ip_used: str | None = None, asn: str | None = None,
                sticky_token: str | None = None) -> None:
        now = datetime.now(timezone.utc)
        # On failure we clear only the lock; last_ip/asn/sticky stay as they
        # were on the last successful session so retries can reuse them.
        values: dict = {
            "locked_by": None,
            "locked_until": None,
            "last_seen": now,
        }
        if success:
            values.update({
                "last_committed": now,
                "session_count": Profile.session_count + 1,
                "last_ip": ip_used,
                "last_asn": asn,
                "sticky_proxy_session": sticky_token,
                "health_score": Profile.health_score,
            })
        else:
            values["health_score"] = Profile.health_score * 0.9
        self.s.execute(
            update(Profile).where(Profile.id == pid).values(**values)
        )

        # Auto-retire profiles whose health score falls below 0.25 —
        # repeated failures (usually proxy issues or blocked by target
        # site) mean the profile isn't worth cycling back. A new one
        # is cheaper to generate than another wasted session.
        if not success:
            row = self.s.execute(
                select(Profile.health_score).where(Profile.id == pid)
            ).first()
            if row is not None and row[0] is not None and row[0] < 0.25:
                self.s.execute(
                    update(Profile)
                    .where(Profile.id == pid)
                    .values(state=ProfileState.retired)
                )

    def promote_graduates(self) -> int:
        cutoff = datetime.now(timezone.utc) - timedelta(
            days=settings.generator.nursery_days
        )
        stmt = (
            update(Profile)
            .where(and_(Profile.state == ProfileState.nursery,
                        Profile.created_at < cutoff))
            .values(state=ProfileState.active)
        )
        result = self.s.execute(stmt)
        return result.rowcount or 0

    def retire_exhausted(self) -> int:
        stmt = (
            update(Profile)
            .where(or_(
                Profile.session_count >= settings.generator.retire_after_sessions,
                Profile.health_score < 0.25,
            ))
            .where(Profile.state != ProfileState.retired)
            .values(state=ProfileState.retired)
        )
        result = self.s.execute(stmt)
        return result.rowcount or 0
