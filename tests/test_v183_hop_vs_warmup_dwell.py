"""v0.12.183 — hop and warmup dwell separated.

Chef's audit (Jan 2): every referrer-chain hop AND the warmup step
used the same 45-120s dwell, so sessions spent 4-8 MINUTES on
decoys before reaching the target. Real users on an intermediate
referrer (Pinterest, Reddit, news) spend 5-20s before clicking
through, not two minutes scrolling. Hops now use their own short
dwell; warmup keeps the cookie-bank dwell at 30-60s.
"""
from __future__ import annotations

import importlib
import os
import sys


def _ensure_path():
    if "src" not in sys.path:
        sys.path.insert(0, "src")


def _reload_quality():
    import ghosttraffic.behavior.quality_mode as qm
    importlib.reload(qm)
    return qm


def test_quality_profile_has_hop_dwell_fields():
    _ensure_path()
    qm = _reload_quality()
    q = qm.quality()
    assert hasattr(q, "hop_dwell_min")
    assert hasattr(q, "hop_dwell_max")
    assert hasattr(q, "warmup_dwell_min")
    assert hasattr(q, "warmup_dwell_max")


def test_hop_dwell_default_shorter_than_warmup():
    _ensure_path()
    # Strip any env overrides so we see baseline
    for k in ("GT_HOP_DWELL_MIN", "GT_HOP_DWELL_MAX",
              "GT_WARMUP_DWELL_MIN", "GT_WARMUP_DWELL_MAX"):
        os.environ.pop(k, None)
    qm = _reload_quality()
    q = qm.quality()
    # Hop range (5-20) must be strictly below warmup range (30-60)
    assert q.hop_dwell_min == 5
    assert q.hop_dwell_max == 20
    assert q.warmup_dwell_min == 30
    assert q.warmup_dwell_max == 60
    assert q.hop_dwell_max < q.warmup_dwell_min


def test_env_overrides_hop_dwell():
    _ensure_path()
    os.environ["GT_HOP_DWELL_MIN"] = "8"
    os.environ["GT_HOP_DWELL_MAX"] = "25"
    try:
        qm = _reload_quality()
        q = qm.quality()
        assert q.hop_dwell_min == 8
        assert q.hop_dwell_max == 25
    finally:
        os.environ.pop("GT_HOP_DWELL_MIN", None)
        os.environ.pop("GT_HOP_DWELL_MAX", None)


def test_warmup_fixed_url_uses_hop_dwell():
    """The warmup() function takes fixed_url to mean 'this is a
    referrer-chain hop, use the short dwell'."""
    import pathlib
    src = pathlib.Path(
        "src/ghosttraffic/journeys/warmup.py"
    ).read_text(encoding="utf-8")
    # The branch must check fixed_url and pick the right dwell.
    assert "if fixed_url:" in src
    assert "q.hop_dwell_min" in src
    assert "q.hop_dwell_max" in src


def test_describe_mode_includes_hop_dwell():
    _ensure_path()
    qm = _reload_quality()
    d = qm.describe_mode()
    assert "hop_dwell_s" in d
    assert isinstance(d["hop_dwell_s"], list)
    assert len(d["hop_dwell_s"]) == 2


def test_hop_dwell_not_longer_than_warmup_default():
    """Sanity: no one reads Pinterest for 2 minutes before clicking
    through. The envelope is a real-user bound."""
    _ensure_path()
    for k in ("GT_HOP_DWELL_MAX", "GT_WARMUP_DWELL_MIN"):
        os.environ.pop(k, None)
    qm = _reload_quality()
    q = qm.quality()
    # Hop max must stay at or below warmup min so they don't overlap
    assert q.hop_dwell_max <= q.warmup_dwell_min
