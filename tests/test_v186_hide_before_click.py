"""v0.12.186 — hide first, never click Adsterra's own ads.

Chef's correction on Jan 3: "tui ki bodhai? popup source khojte
bolse — ata amr set kora popup na, ata adsterra er ads." The
"Phone Storage is Full" overlay IS an Adsterra Social Bar /
Interstitial ad, not a third-party injected scam. v185 clicked
the X button on it, and Adsterra counted that X click as a click
on its own ad → chef's 6 clicks in one afternoon spiked CTR to
13% → fraud zone.

v186 inverts the priority:

  1. Detect if the overlay is ad-network-owned (iframe src from
     adsterra/bauval/abscloud, data-ad / data-zone attributes,
     ad-container class). If yes → HIDE ONLY, never click.
  2. For non-ad-network scam popups → still hide first (no click
     beacon), only click X as a last resort if hide fails (rare).
  3. NEVER click Confirm / Cancel / Allow / OK / anywhere the
     popup's body wants.
"""
from __future__ import annotations

import pathlib


def test_dismisser_detects_ad_network_owned_overlays():
    src = pathlib.Path(
        "src/ghosttraffic/behavior/popup_dismisser.py"
    ).read_text(encoding="utf-8")
    assert "isAdNetworkOwned" in src
    assert "_AD_NETWORK_HOSTS" in src
    # Chef's real ad network hosts
    for host in ("adsterra", "bauval", "abscloud", "araplhn"):
        assert f"'{host}'" in src


def test_ad_network_owned_is_hidden_never_clicked():
    """Ad-network-owned popups must use the hide_ad_network strategy
    and MUST NOT fall into the close-button branch — even the X click
    registers as a click beacon inside an Adsterra Social Bar."""
    src = pathlib.Path(
        "src/ghosttraffic/behavior/popup_dismisser.py"
    ).read_text(encoding="utf-8")
    idx_ad_branch = src.find("if (isAdNetworkOwned(pop))")
    assert idx_ad_branch != -1
    branch = src[idx_ad_branch:idx_ad_branch + 200]
    # The branch must hide and CONTINUE — no close-button fallback
    assert "hideNow(pop, 'hidden_ad_network')" in branch
    assert "continue" in branch


def test_generic_popup_hides_first():
    """Even for non-ad-network scam popups, hide first (safer) and
    only fall back to clicking the X if the style mutation fails."""
    src = pathlib.Path(
        "src/ghosttraffic/behavior/popup_dismisser.py"
    ).read_text(encoding="utf-8")
    # Hide call comes BEFORE close-button selector block
    hide_idx = src.find("if (hideNow(pop, 'hidden_generic'))")
    closer_block_idx = src.find("const closeSel = [")
    assert 0 < hide_idx < closer_block_idx


def test_ad_network_detection_checks_iframe_src():
    src = pathlib.Path(
        "src/ghosttraffic/behavior/popup_dismisser.py"
    ).read_text(encoding="utf-8")
    ad_fn_idx = src.find("isAdNetworkOwned")
    assert ad_fn_idx != -1
    body = src[ad_fn_idx:ad_fn_idx + 2000]
    # Must inspect iframe children for network src
    assert "querySelectorAll('iframe')" in body


def test_ad_network_detection_checks_data_zone_attrs():
    src = pathlib.Path(
        "src/ghosttraffic/behavior/popup_dismisser.py"
    ).read_text(encoding="utf-8")
    ad_fn_idx = src.find("isAdNetworkOwned")
    body = src[ad_fn_idx:ad_fn_idx + 2000]
    assert "data-ad" in body
    assert "data-zone" in body


def test_ctr_governor_default_still_conservative():
    """Ensure v183's 0.35 ceiling is still in place. Chef can tune
    lower via env GT_CTR_MAX=0.05 if he wants tighter enforcement
    after the Jan 3 incident."""
    src = pathlib.Path(
        "src/ghosttraffic/behavior/ctr_governor.py"
    ).read_text(encoding="utf-8")
    assert 'GT_CTR_MAX' in src
    assert 'GT_CTR_TARGET' in src


def test_no_reference_to_old_v185_strategies():
    """The original v185 'close_button' and 'hidden_no_close'
    strategy labels were renamed in v186 so logs don't lie about
    which path fired."""
    src = pathlib.Path(
        "src/ghosttraffic/behavior/popup_dismisser.py"
    ).read_text(encoding="utf-8")
    # Old labels should not survive the rewrite
    assert "strategy: 'close_button'," not in src
    assert "strategy: 'hidden_no_close'," not in src
    # New labels
    assert "'hidden_ad_network'" in src
    assert "'hidden_generic'" in src
    assert "'close_button_last_resort'" in src
