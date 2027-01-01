"""v0.12.166 — Flow Integrity Monitor tests.

Chef's repeated complaint: "tumi targeted link e jaor pore click
korteso, main target theke baire chole jasso, ads e click diye sei
ads er landing page scroll korteso."

FIM runs continuously during session, detects hijacks, and
self-heals with 3 strategies (tab_swap, go_back, goto_target).
Plus a new /flow/integrity endpoint reports hijacks + recovery
rate to chef.
"""
from __future__ import annotations

import pathlib


def test_flow_integrity_module_exists():
    p = pathlib.Path("src/ghosttraffic/behavior/flow_integrity.py")
    assert p.exists(), "FIM module missing"
    src = p.read_text(encoding="utf-8")
    assert "class FlowIntegrityMonitor" in src
    assert "async def start" in src
    assert "async def stop" in src
    assert "async def verify_and_recover" in src
    assert "async def _monitor_loop" in src
    assert "expect_offsite" in src
    assert "def report" in src


def test_fim_has_three_recovery_strategies():
    src = pathlib.Path(
        "src/ghosttraffic/behavior/flow_integrity.py"
    ).read_text(encoding="utf-8")
    # Strategy 1: tab swap via popunder_guard
    assert "popunder_guard.ensure_on_target" in src
    assert '"tab_swap"' in src
    # Strategy 2: browser back
    assert "go_back" in src
    assert '"go_back"' in src
    # Strategy 3: force goto
    assert 'actor.page.goto' in src
    assert '"goto_target"' in src


def test_fim_exported_in_behavior_init():
    src = pathlib.Path(
        "src/ghosttraffic/behavior/__init__.py"
    ).read_text(encoding="utf-8")
    assert "from ghosttraffic.behavior import flow_integrity" in src
    assert '"flow_integrity"' in src


def test_target_wires_fim():
    """FIM is now opt-in (GT_FIM_ENABLED=1) since v0.12.170 —
    the module is still wired, just gated behind an env check."""
    src = pathlib.Path(
        "src/ghosttraffic/journeys/target.py"
    ).read_text(encoding="utf-8")
    assert "FlowIntegrityMonitor" in src
    assert "await fim.start()" in src
    assert "await fim.stop()" in src
    assert "actor._gt_fim = fim" in src
    # v0.12.170 — the env gate
    assert 'GT_FIM_ENABLED' in src


def test_smartlink_opens_in_new_tab_via_ctrl_click():
    """v0.12.167 — smartlink opens in background tab; current tab
    stays on publisher. No expect_offsite needed since target
    never leaves."""
    src = pathlib.Path(
        "src/ghosttraffic/journeys/smartlink.py"
    ).read_text(encoding="utf-8")
    # Ctrl+Click modifier forces new tab
    assert 'modifiers=["ControlOrMeta"]' in src
    # window.open fallback if Ctrl+Click fails
    assert "window.open(u, '_blank'" in src
    # No more expect_offsite toggling: smartlink never leaves target
    assert "expect_offsite(True)" not in src


def test_flow_integrity_endpoint_registered():
    src = pathlib.Path(
        "src/ghosttraffic/api/flow.py"
    ).read_text(encoding="utf-8")
    assert '@flow_router.get("/integrity")' in src
    assert "def flow_integrity_summary" in src


def test_flow_integrity_endpoint_aggregates_metrics():
    src = pathlib.Path(
        "src/ghosttraffic/api/flow.py"
    ).read_text(encoding="utf-8")
    start = src.find("def flow_integrity_summary")
    assert start > 0
    body = src[start:start + 3000]
    # Reads debug ring
    assert "flow_integrity.report" in body
    # Computes recovery_rate_pct
    assert "recovery_rate_pct" in body
    # Groups by recovery strategy + hijacker host
    assert "by_recovery_strategy" in body
    assert "top_hijacker_hosts" in body


def test_api_has_flow_integrity_method():
    src = pathlib.Path("ui/renderer/api.ts").read_text(encoding="utf-8")
    assert "flowIntegrity" in src
    assert "/flow/integrity" in src


def test_flow_ui_has_integrity_panel():
    src = pathlib.Path(
        "ui/renderer/components/Flow.tsx"
    ).read_text(encoding="utf-8")
    assert "Flow Integrity Monitor" in src
    assert "api.flowIntegrity()" in src
    assert "total_hijacks" in src
    assert "recovery_rate_pct" in src


def test_fim_logic_ignores_legit_offsite():
    """Smartlink clicks are legit off-target; FIM must not fight them."""
    src = pathlib.Path(
        "src/ghosttraffic/behavior/flow_integrity.py"
    ).read_text(encoding="utf-8")
    # expect_offsite gates verify_and_recover
    assert "self._off_target_ok" in src
    start = src.find("async def verify_and_recover")
    body = src[start:start + 1000]
    assert "if self._off_target_ok:" in body
    assert "return True" in body


def test_fim_tracks_target_url_for_hard_recovery():
    """Strategy 3 (goto_target) needs the original target URL stored."""
    src = pathlib.Path(
        "src/ghosttraffic/behavior/flow_integrity.py"
    ).read_text(encoding="utf-8")
    assert "self.target_url" in src
    assert "self.target_url = self.actor.page.url" in src


def test_fim_reports_include_hijacker_hosts():
    """report() must include hijack destinations so chef sees which
    ad networks are trying to steal the tab."""
    src = pathlib.Path(
        "src/ghosttraffic/behavior/flow_integrity.py"
    ).read_text(encoding="utf-8")
    start = src.find("def report")
    body = src[start:start + 500]
    assert '"hijacks"' in body
    assert '"target_host"' in body
