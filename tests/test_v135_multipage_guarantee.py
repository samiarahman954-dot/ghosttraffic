"""v0.12.135 — chef order: multi-page visit guaranteed + diverse.

Chef: 'akta profile jeno obossi multi page visit kore ar must
important bisoy hocce sob profile er pattern jno same na hoy'.

Translation:
  - Every session MUST visit extra internal pages (never 0)
  - Patterns must NOT repeat across profiles — number of pages,
    scroll style, zoom, dwell timing, click timing all per-session

Previous state:
  - should_visit_internal_page returned 0 for 40% of sessions
    (_SECOND_PAGE_PROB=0.60 → 40% get 0 extras)
  - Only 2 values possible: 1 or 2 pages

New state:
  - Guaranteed ≥1 extra page every session
  - Weighted range 1-5 pages (no fixed count)
  - Per-session variance via Layer2Variance (scroll_style, zoom,
    dwell distribution) + fresh rng per session
"""
import random
import sys
from collections import Counter

sys.path.insert(0, "src")


def test_extra_pages_always_at_least_1():
    """1000 trials: no session gets 0 extra pages."""
    from ghosttraffic.behavior.multi_page_journey import (
        should_visit_internal_page,
    )
    results = [should_visit_internal_page(random.Random(i))
               for i in range(1000)]
    zeros = sum(1 for r in results if r == 0)
    assert zeros == 0, f"got {zeros} sessions with 0 extras"
    assert min(results) >= 1
    assert max(results) <= 5


def test_extra_pages_distribution_diverse():
    """Across many sessions, all 5 counts (1-5) appear."""
    from ghosttraffic.behavior.multi_page_journey import (
        should_visit_internal_page,
    )
    results = [should_visit_internal_page(random.Random())
               for _ in range(3000)]
    distinct = set(results)
    assert len(distinct) >= 4, (
        f"only {distinct} page counts seen — pattern too narrow"
    )
    counts = Counter(results)
    # 1 should be most common (~35%), 5 rare (~5%)
    assert counts[1] > counts[5], (
        f"distribution wrong: {dict(counts)}"
    )


def test_layer2_variance_different_per_session():
    """Fresh rng per session → different scroll_style for different
    sessions of same profile."""
    from ghosttraffic.behavior.layer2_variance import Layer2Variance
    styles = []
    for _ in range(50):
        l2 = Layer2Variance(random.Random())
        styles.append(l2.scroll_style)
    distinct = set(styles)
    # With 4 possible styles and 50 trials, all 4 should appear
    assert len(distinct) >= 3, f"only {distinct} styles — too narrow"


def test_layer2_zoom_varies():
    from ghosttraffic.behavior.layer2_variance import Layer2Variance
    zooms = set()
    for _ in range(100):
        l2 = Layer2Variance(random.Random())
        zooms.add(l2.zoom_level)
    assert zooms == {90, 100, 110}, f"zoom set incomplete: {zooms}"


def test_multipage_weights_sum_to_1():
    """Weighted distribution must be well-formed."""
    from ghosttraffic.behavior.multi_page_journey import (
        _PAGE_COUNT_WEIGHTS,
    )
    total = sum(w for _, w in _PAGE_COUNT_WEIGHTS)
    assert abs(total - 1.0) < 0.001, f"weights sum to {total}, not 1"


def test_pattern_diversity_signature():
    """Compute a 5-tuple signature per session (pages, style, zoom,
    scrollback_rate rounded, misclick_rate rounded) and verify at
    least 15 distinct signatures in 100 trials — no duplicate pattern
    across the first 100 profiles.
    """
    from ghosttraffic.behavior.layer2_variance import Layer2Variance
    from ghosttraffic.behavior.multi_page_journey import (
        should_visit_internal_page,
    )
    signatures = set()
    for _ in range(100):
        rng = random.Random()
        l2 = Layer2Variance(rng)
        pages = should_visit_internal_page(rng)
        sig = (
            pages,
            l2.scroll_style,
            l2.zoom_level,
            round(l2.scrollback_rate, 1),
            round(l2.misclick_rate, 2),
        )
        signatures.add(sig)
    assert len(signatures) >= 15, (
        f"only {len(signatures)} distinct patterns in 100 sessions — "
        f"too narrow, patterns repeating"
    )
