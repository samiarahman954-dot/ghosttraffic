"""v0.12.134 — chef order: 10s min wait + guaranteed popunder click.

Chef: 'target link e land howar por obossi minimum 10 sec wait korba
..tarpor kicu scroll kore must kothao click diba jeno popunder e
trigger hoy'.

Translation:
  - After landing on target URL, wait MINIMUM 10 seconds
  - Then scroll
  - MUST click somewhere (guaranteed, not probability) to trigger
    Adsterra/Monetag popunder

Previous state:
  - first_pause = rng.uniform(3.5, 8.0)  → below 10s floor
  - popunder_trigger_at = ... if rng.random() < 0.75 else -1  → 25%
    of sessions skipped popunder entirely = no revenue
  - Popunder click fired at TOP of loop iteration (could be before
    first scroll)

New state:
  - first_pause = rng.uniform(10.5, 16.0)
  - popunder_trigger_at always set (no probability gate, no -1)
  - popunder click moved to AFTER scroll in the loop
  - Safety: if loop exited without firing (short session), force one
    click before return
"""
import inspect
import sys

sys.path.insert(0, "src")


def test_first_pause_min_10_seconds():
    """Source has first_pause >= 10 seconds."""
    from ghosttraffic.journeys import target
    src = inspect.getsource(target)
    assert "first_pause = rng.uniform(10.5" in src
    # Must NOT still have the old 3.5-8.0 range
    assert "first_pause = rng.uniform(3.5, 8.0)" not in src


def test_popunder_trigger_is_guaranteed():
    """popunder_trigger_at must NOT be gated by probability."""
    from ghosttraffic.journeys import target
    src = inspect.getsource(target)
    # Old pattern (probability gate):
    assert "if rng.random() < _popunder_click_prob()" not in src
    # New pattern (always set):
    assert "popunder_trigger_at = max(" in src


def test_popunder_fires_after_first_scroll():
    """Trigger must be clamped above the longest possible first_pause."""
    from ghosttraffic.journeys import target
    src = inspect.getsource(target)
    # 18s floor is 2s above the max first_pause (16s)
    assert "max(\n        18.0" in src or "max(18.0" in src


def test_forced_exit_click_present():
    """If loop ends without firing popunder, force one on exit."""
    from ghosttraffic.journeys import target
    src = inspect.getsource(target)
    # The safety block comment + force block
    assert "forced-exit popunder click" in src
    assert "if not popunder_clicked:" in src


def test_popunder_click_is_after_scroll_in_loop():
    """In the while loop, scroll must come BEFORE the popunder click
    check — otherwise the click fires during the 10s read window."""
    from ghosttraffic.journeys import target
    src = inspect.getsource(target)
    # Find positions in the source
    loop_start = src.find("while elapsed < duration_s:")
    scroll_idx = src.find("await actor.scroll", loop_start)
    click_check = src.find("popunder_trigger_at", loop_start + 100)
    assert scroll_idx > 0 and click_check > scroll_idx, (
        "popunder click check must come after scroll in the loop"
    )
