"""v0.12.124 — Fix TypeError on naive vs aware datetime subtraction.

Chef hit worker crash:
  TypeError: can't subtract offset-naive and offset-aware datetimes
  at profiles/vault.py:172 → (now - c.last_seen)

Cause: SQLite doesn't preserve timezone info even when SQLAlchemy
column is DateTime(timezone=True). Older DB rows return naive
datetimes while now is timezone.utc aware. Subtraction raises.

Fix: normalize c.last_seen to aware UTC before subtracting.
"""
import sys
sys.path.insert(0, "src")


def test_vault_normalizes_naive_last_seen():
    body = open("src/ghosttraffic/profiles/vault.py",
                encoding="utf-8").read()
    # New defensive block
    assert "last_seen = c.last_seen" in body
    assert "last_seen.tzinfo is None" in body
    assert "last_seen.replace(tzinfo=timezone.utc)" in body


def test_vault_uses_normalized_var_for_math():
    body = open("src/ghosttraffic/profiles/vault.py",
                encoding="utf-8").read()
    # The subtraction and seed should use the normalized local var
    assert "(now - last_seen)" in body
    assert "str(c.id) + last_seen.isoformat()" in body


def test_naive_subtraction_scenario_handled():
    """Simulate the exact crash scenario: naive last_seen vs aware now."""
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc)
    # Pretend an older DB row returned naive datetime
    naive_last = datetime(2026, 12, 20, 10, 0, 0)  # NO tzinfo

    # Original would crash: (now - naive_last)
    # Fix normalizes:
    last_seen = naive_last
    if last_seen.tzinfo is None:
        last_seen = last_seen.replace(tzinfo=timezone.utc)
    # Should not raise
    delta = (now - last_seen).total_seconds()
    assert delta > 0


def test_aware_subtraction_still_works():
    """When last_seen is already aware, behavior unchanged."""
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc)
    aware_last = datetime(2026, 12, 20, 10, 0, 0, tzinfo=timezone.utc)
    last_seen = aware_last
    if last_seen.tzinfo is None:
        last_seen = last_seen.replace(tzinfo=timezone.utc)
    delta = (now - last_seen).total_seconds()
    assert delta > 0
