"""Smoke tests for the Apply Preset endpoint."""
from __future__ import annotations

import os
import tempfile

import pytest


@pytest.fixture(autouse=True)
def _db(monkeypatch):
    home = tempfile.mkdtemp(prefix="gt_preset_")
    monkeypatch.setenv("GT_HOME", home)
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{home}/test.db")
    # v0.12.147 — Windows CI runners don't have SMARTPROXY creds in
    # env, so preset test refused to generate profiles. Set dummy
    # creds so the "apply preset" path runs end-to-end.
    monkeypatch.setenv("SMARTPROXY_USERNAME", "test-user")
    monkeypatch.setenv("SMARTPROXY_PASSWORD", "test-pass")
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from ghosttraffic.db.models import Base
    from ghosttraffic.config import settings as _cfg
    monkeypatch.setattr(_cfg, "database_url", f"sqlite:///{home}/test.db")
    import ghosttraffic.db.session as _dbs
    _dbs._engine = create_engine(_cfg.database_url, future=True)
    _dbs._SessionFactory = sessionmaker(
        bind=_dbs._engine, autoflush=False, expire_on_commit=False)
    Base.metadata.create_all(_dbs._engine)
    yield


def test_apply_preset_creates_everything():
    """First apply: profiles generated, starter campaign made, settings written."""
    from ghosttraffic.api.presets import apply_preset, PROFILE_COUNT
    r = apply_preset()
    assert r.ok is True
    assert r.settings_written >= 10
    assert r.profiles_generated == PROFILE_COUNT
    assert r.campaign_created is True


def test_apply_preset_idempotent():
    """Second apply: no new profiles, no new campaign, same settings."""
    from ghosttraffic.api.presets import apply_preset
    apply_preset()
    r = apply_preset()
    assert r.profiles_generated == 0        # already at target
    assert r.campaign_created is False       # starter already exists
    assert r.settings_written > 0            # settings still written (safe to rewrite)


def test_preset_status_reflects_live_state():
    """Status endpoint reports what's live."""
    from ghosttraffic.api.presets import preset_status, apply_preset, PROFILE_COUNT
    before = preset_status()
    assert before["profiles_live"] == 0
    apply_preset()
    after = preset_status()
    assert after["profiles_live"] == PROFILE_COUNT
    assert "starter" in after["campaigns"]


def test_missing_creds_warns_when_no_proxy_no_direct(monkeypatch):
    """Preset report flags missing SmartProxy creds."""
    monkeypatch.delenv("SMARTPROXY_USERNAME", raising=False)
    monkeypatch.delenv("SMARTPROXY_PASSWORD", raising=False)
    monkeypatch.delenv("GT_DIRECT_MODE", raising=False)
    monkeypatch.delenv("ADSTERRA_API_KEY", raising=False)
    from ghosttraffic.api.presets import apply_preset
    r = apply_preset()
    assert any("SMARTPROXY" in m for m in r.missing_creds)


def test_missing_creds_quiet_when_direct_mode(monkeypatch):
    """Direct mode satisfies the SmartProxy requirement — chef is testing
    with local WiFi."""
    monkeypatch.delenv("SMARTPROXY_USERNAME", raising=False)
    monkeypatch.setenv("GT_DIRECT_MODE", "1")
    monkeypatch.delenv("ADSTERRA_API_KEY", raising=False)
    from ghosttraffic.api.presets import apply_preset
    r = apply_preset()
    assert not any("SMARTPROXY" in m for m in r.missing_creds)
