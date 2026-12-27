"""v0.12.111 — Returning visitor simulation.

Fix: All profiles look like fresh first-time visitors (aggregate
tell: real sites have 30-50% returning traffic).

Soln: Mark a percentage of sessions as "returning" based on profile
visit history. For returning sessions:
  - Pre-populate basic cookies (consent banner acknowledged, etc.)
  - Set localStorage items a real returning user would have
  - Shorter dwell on same page they've seen before (bounce-ish)
  - Scroll depth deeper (already know what's below)

Profile visit tracking kept in DB table added via migration.
"""
from __future__ import annotations

import hashlib
import json
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ghosttraffic.db.models import Profile


# Target: ~35% returning visitors across sessions (real site average)
# Determined by profile.id hash + per-domain visit counter so same
# profile looks like returning on repeat visits to same domain
_RETURNING_THRESHOLD_PCT = 35


def is_returning_visitor(profile_id: str | None,
                          domain: str | None,
                          visit_count: int = 0) -> bool:
    """Decide if this session should act as a returning visitor."""
    if visit_count > 0:
        return True  # Already visited this domain before
    if not profile_id or not domain:
        return False
    h = int(hashlib.sha256(f"{profile_id}|{domain}".encode()).hexdigest(), 16)
    return (h % 100) < _RETURNING_THRESHOLD_PCT


def returning_cookies(domain: str) -> list[dict]:
    """Common cookies a returning visitor would have on this domain."""
    if not domain:
        return []
    # Strip subdomain for cookie scope
    base_domain = domain
    if base_domain.startswith("www."):
        base_domain = base_domain[4:]
    return [
        {
            "name": "cookieconsent_status",
            "value": "dismiss",
            "domain": f".{base_domain}",
            "path": "/",
        },
        {
            "name": "visited_before",
            "value": "1",
            "domain": f".{base_domain}",
            "path": "/",
        },
    ]


def returning_local_storage(profile_id: str) -> dict:
    """localStorage items a returning user would have accumulated."""
    return {
        "_visit_count": "3",
        "_last_visit_ts": str(1700000000 + (hash(profile_id) % 10000000)),
        "cookieconsent_accepted": "true",
    }


async def apply_returning_state(context, domain: str,
                                 profile_id: str,
                                 visit_count: int = 0) -> bool:
    """Pre-populate browser context as a returning visitor.

    Returns True if applied, False if session should remain fresh.
    """
    if not is_returning_visitor(profile_id, domain, visit_count):
        return False
    try:
        cookies = returning_cookies(domain)
        if cookies:
            await context.add_cookies(cookies)
    except Exception:
        pass
    # localStorage must be set via init script (context doesn't have it yet)
    ls = returning_local_storage(profile_id)
    ls_js = "; ".join(
        f"try {{ localStorage.setItem('{k}', {json.dumps(v)}); }} catch(e) {{}}"
        for k, v in ls.items())
    try:
        await context.add_init_script(f"(() => {{ {ls_js} }})();")
    except Exception:
        pass
    return True
