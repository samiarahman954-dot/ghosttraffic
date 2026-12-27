"""v0.12.112 — Google bot wall handling fixes."""
import pathlib
import sys
sys.path.insert(0, "src")


def test_google_weight_lowered():
    """Google weight must be <= 15 (was 28 in v111)."""
    from ghosttraffic.journeys.registry import SOURCES
    assert SOURCES["google"].default_weight <= 15, (
        f"Google weight still high: {SOURCES['google'].default_weight}")


def test_direct_sources_bumped():
    """short_url + bookmark bumped to absorb Google reduction."""
    from ghosttraffic.journeys.registry import SOURCES
    assert SOURCES["short_url"].default_weight >= 8
    assert SOURCES["bookmark"].default_weight >= 6


def test_runner_skips_to_direct_on_search_block():
    """Runner must skip other search engines when first search blocked."""
    body = pathlib.Path(
        "src/ghosttraffic/journeys/runner.py").read_text()
    assert "search_blocked" in body
    assert 'retry_pool = ["short_url", "bookmark"' in body


def test_block_detector_catches_unusual_traffic():
    """Google 'unusual traffic' phrase must be in block patterns."""
    from ghosttraffic.behavior.block_detector import _BLOCK_BODY_PATTERNS
    joined = " ".join(_BLOCK_BODY_PATTERNS).lower()
    assert "unusual traffic" in joined


def test_block_detector_catches_sorry_url():
    """Google /sorry/ URL must be in URL fragments."""
    from ghosttraffic.behavior.block_detector import _BLOCK_URL_FRAGMENTS
    assert any("/sorry/" in f for f in _BLOCK_URL_FRAGMENTS)


def test_mobile_share_default_90():
    """v0.12.112 — mobile share should default to 90% per chef's request."""
    import os
    os.environ.pop("GT_MOBILE_SHARE", None)
    from ghosttraffic.config import _env_mobile_share, GeneratorCfg
    assert abs(_env_mobile_share() - 0.90) < 0.001
    cfg = GeneratorCfg()
    assert cfg.mobile_share == 0.90
    assert cfg.desktop_share == 0.10


def test_mobile_share_env_override(monkeypatch):
    """GT_MOBILE_SHARE env should override default."""
    monkeypatch.setenv("GT_MOBILE_SHARE", "0.75")
    from ghosttraffic.config import _env_mobile_share
    assert abs(_env_mobile_share() - 0.75) < 0.001


def test_mobile_share_env_clamped(monkeypatch):
    """Invalid or out-of-range values must clamp/fall back."""
    from ghosttraffic.config import _env_mobile_share
    monkeypatch.setenv("GT_MOBILE_SHARE", "1.5")
    assert _env_mobile_share() == 1.0
    monkeypatch.setenv("GT_MOBILE_SHARE", "-0.5")
    assert _env_mobile_share() == 0.0
    monkeypatch.setenv("GT_MOBILE_SHARE", "not_a_number")
    assert _env_mobile_share() == 0.90


def test_settings_includes_mobile_share():
    """Settings _KNOWN_KEYS must include GT_MOBILE_SHARE."""
    from ghosttraffic.api.settings_routes import _KNOWN_KEYS
    assert "GT_MOBILE_SHARE" in _KNOWN_KEYS
