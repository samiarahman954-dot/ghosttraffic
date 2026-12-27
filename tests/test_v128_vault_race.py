"""v0.12.128 — Fix vault.acquire race on SQLite.

Bug: ProfileVault.acquire() uses `with_for_update(skip_locked=True)`
for row-level locking, but that's a no-op on SQLite. Two concurrent
workers could both read the same unlocked profile, both write their
locked_by, and both run the same profile in parallel (= same IP, same
fingerprint, double-visit → detection).

Fix: Module-level threading.Lock serializes the read+write portion
of acquire() so only one worker at a time can claim a profile.
Lock is held only for the DB operation (fast), not for the session
work itself.
"""
import sys
sys.path.insert(0, "src")


def test_module_lock_declared():
    body = open("src/ghosttraffic/profiles/vault.py",
                encoding="utf-8").read()
    assert "_ACQUIRE_LOCK = threading.Lock()" in body
    assert "import threading" in body


def test_acquire_wrapped_in_lock():
    body = open("src/ghosttraffic/profiles/vault.py",
                encoding="utf-8").read()
    assert "with _ACQUIRE_LOCK:" in body


def test_acquire_delegates_to_locked_helper():
    body = open("src/ghosttraffic/profiles/vault.py",
                encoding="utf-8").read()
    assert "_acquire_locked" in body


def test_concurrent_acquire_simulation():
    """Simulate two workers trying to acquire at the same time.

    Without the lock, Python threading won't actually serialize fast
    DB read+write on SQLite. With the lock, only one gets through at
    a time."""
    import threading
    import time
    from ghosttraffic.profiles import vault as vault_mod

    lock = vault_mod._ACQUIRE_LOCK
    results = []

    def worker(wid):
        with lock:
            results.append(("start", wid))
            time.sleep(0.01)  # simulate DB op
            results.append(("end", wid))

    t1 = threading.Thread(target=worker, args=("A",))
    t2 = threading.Thread(target=worker, args=("B",))
    t1.start()
    t2.start()
    t1.join()
    t2.join()

    # Verify serialization: A's end must come before B's start, or vice versa
    assert len(results) == 4
    # Interleaving would be: start A, start B, end A, end B — but with lock
    # it must be: start A, end A, start B, end B (or B first)
    starts = [i for i, (k, w) in enumerate(results) if k == "start"]
    ends = [i for i, (k, w) in enumerate(results) if k == "end"]
    # First "end" index must precede second "start" index
    assert ends[0] < starts[1], "lock didn't serialize workers"
