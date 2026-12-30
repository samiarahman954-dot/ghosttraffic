"""v0.12.144 — Bot detection bypass fixes.

From chef's Traffic Sentinel 54-point audit:

  #15 (35 pt) — "Mittha referrer: onno site theke eshechi bole,
                 kintu link click hoy ni"
  Fix: visit_referrer_then_target actually navigates to the
  referrer URL briefly (creates real history + performance timing)
  before going to target. Falls back to header-only on failure.

  #35 (30 pt) — "Notification permission-e ulta-palta uttor dey"
  Fix: Notification.permission and navigator.permissions.query
  ('notifications') now compute from the same _gtH / _gtNH hash
  (identical choice list) so the two APIs always agree.
"""
import inspect

from ghosttraffic.journeys.entries import (
    instagram,
    pinterest,
    quora,
    reddit,
)
from ghosttraffic.journeys.entries._referrer_visit import (
    visit_referrer_then_target,
)


def test_referrer_visit_helper_exists():
    assert callable(visit_referrer_then_target)


def test_pinterest_uses_visit_referrer_then_target():
    src = inspect.getsource(pinterest.enter_via_pinterest)
    assert "visit_referrer_then_target" in src, (
        "v144: Pinterest must actually visit referrer"
    )


def test_reddit_uses_visit_referrer_then_target():
    src = inspect.getsource(reddit.enter_via_reddit)
    assert "visit_referrer_then_target" in src


def test_instagram_uses_visit_referrer_then_target():
    src = inspect.getsource(instagram.enter_via_instagram)
    assert "visit_referrer_then_target" in src


def test_quora_uses_visit_referrer_then_target():
    src = inspect.getsource(quora.enter_via_quora)
    assert "visit_referrer_then_target" in src


def test_reddit_uses_old_reddit_for_lower_detection():
    """old.reddit.com has lower bot detection than www.reddit.com."""
    src = inspect.getsource(reddit.enter_via_reddit)
    assert "old.reddit.com" in src, (
        "v144: Reddit entry should use old.reddit.com (less detection)"
    )


def test_referrer_visit_has_fallback():
    """Helper must fall back to goto_with_referrer if real visit fails."""
    src = inspect.getsource(visit_referrer_then_target)
    assert "goto_with_referrer" in src, "fallback missing"


def test_referrer_visit_has_dwell():
    """Must dwell 2-5s on referrer to create real page timing."""
    src = inspect.getsource(visit_referrer_then_target)
    assert "2_000" in src or "2000" in src
    assert "5_000" in src or "5000" in src


def test_notification_permission_matches_query():
    """v0.12.144 — Notification.permission and permissions.query must
    return the same value per profile (Traffic Sentinel #35, 30 pt)."""
    import pathlib
    stealth = pathlib.Path(__file__).parent.parent / "src" / "ghosttraffic" / "browser" / "stealth.py"
    src = stealth.read_text()
    # The Notification.permission block should reference the same
    # choice list as permissions.query('notifications').
    assert "_gtNotifState" in src, "notification state var missing"
    assert "_gtNPick(0, ['default', 'default', 'denied'])" in src, (
        "Notification.permission must use same choice list as "
        "permissions.query('notifications')"
    )
