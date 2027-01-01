"""v0.12.170 — FIM OFF by default.

Chef's report after v168+v169: "ulata palta kaj korse bar bar
refresh hocce page" + "properly kicube work korse na". Even with
the loop guards in v169, the underlying issue — FIM captures a
wrong target_url snapshot when the entry phase lands on the wrong
page — kept firing false-positive recoveries that refreshed the
page 5-6 times per session.

v170 response: disable FIM by default. The older popunder_guard
(tab-swap only, no forced goto) has been stable since v0.12.163
and handles the real nav-push popunder case. FIM can be opted in
with GT_FIM_ENABLED=1.

Chef's session flow without FIM:
  entry → target → dwell + multi_page (internal only) →
  smartlink (Ctrl+Click → new tab) → exit.

No background monitor loop, no forced goto, no page refresh
churn. Only the original popunder_guard's tab-swap recovery when
a popup tab of the publisher is found in the context.
"""
from __future__ import annotations

import pathlib


def test_fim_gated_by_env_var():
    src = pathlib.Path(
        "src/ghosttraffic/journeys/target.py"
    ).read_text(encoding="utf-8")
    assert 'GT_FIM_ENABLED' in src
    # Default must be "0" (off)
    assert '_os.environ.get("GT_FIM_ENABLED", "0")' in src


def test_fim_not_started_when_env_off():
    """Verify the conditional wrap: FIM init is INSIDE the if-block
    for GT_FIM_ENABLED. Without the env var set, none of the
    Monitor init code runs."""
    src = pathlib.Path(
        "src/ghosttraffic/journeys/target.py"
    ).read_text(encoding="utf-8")
    start = src.find('if _os.environ.get("GT_FIM_ENABLED"')
    assert start > 0
    # The import + instantiation + start call must all come after this
    init_idx = src.find("FlowIntegrityMonitor(", start)
    start_call_idx = src.find("await fim.start()", start)
    assert init_idx > start
    assert start_call_idx > start


def test_popunder_guard_still_wired():
    """popunder_guard tab-swap recovery stays on — it's the stable
    v163 fallback for the real nav-push popunder case."""
    src = pathlib.Path(
        "src/ghosttraffic/journeys/target.py"
    ).read_text(encoding="utf-8")
    assert "popunder_guard.attach" in src
    assert "popunder_guard.ensure_on_target" in src


def test_fim_uses_campaign_target_url_when_enabled():
    """When opted in, FIM must prefer the captured target_url over
    actor.page.url for the target snapshot — otherwise the same
    v169 'wrong snapshot' bug would resurface."""
    src = pathlib.Path(
        "src/ghosttraffic/journeys/target.py"
    ).read_text(encoding="utf-8")
    assert "target_url_for_fim" in src
    assert 'target_url.startswith(' in src
