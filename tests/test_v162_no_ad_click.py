"""v0.12.162 — chef order: "direct kono ads e click dibe na".

Expanded safe_click's ad-element filter to block every known ad
network's rendering pattern:
- More ad tags: ins, canvas, picture, source
- More ad networks in class/id regex: outbrain, taboola, mgid,
  adsbygoogle, adsterra, monetag, propeller, popads, doubleclick,
  googlesyn, googlead, promo, affil, interstitial, native-ad
- NEW: data-ad-*, data-google-ad-*, data-aa-*, data-zone-id,
  data-adsbygoogle-status, data-ad-slot, data-ad-client attributes

Popunder clicks still fire (they're click-triggered by design,
hook into page-level mousedown listener, NOT into the ad iframe
itself). So: safe click lands on empty article body → popunder
script opens a new tab → revenue without touching an ad.
"""
from __future__ import annotations

import pathlib


def test_safe_click_blocks_ins_tag():
    """AdSense renders ads inside <ins class='adsbygoogle'>."""
    src = pathlib.Path(
        "src/ghosttraffic/behavior/safe_click.py"
    ).read_text(encoding="utf-8")
    assert "'ins'" in src, "safe_click must block <ins> (AdSense tag)"


def test_safe_click_blocks_canvas_tag():
    """Video ads / rich media use <canvas>."""
    src = pathlib.Path(
        "src/ghosttraffic/behavior/safe_click.py"
    ).read_text(encoding="utf-8")
    assert "'canvas'" in src


def test_safe_click_blocks_extra_roles():
    """Ad containers sometimes use role=option or role=tab."""
    src = pathlib.Path(
        "src/ghosttraffic/behavior/safe_click.py"
    ).read_text(encoding="utf-8")
    assert "'option'" in src
    assert "'tab'" in src


def test_safe_click_blocks_ad_network_classes():
    """Explicit ad network names in class/id are blocked."""
    src = pathlib.Path(
        "src/ghosttraffic/behavior/safe_click.py"
    ).read_text(encoding="utf-8")
    for network in [
        "outbrain", "taboola", "mgid", "adsbygoogle",
        "adsterra", "monetag", "propeller", "popads",
        "doubleclick", "googlead"
    ]:
        assert network in src, f"{network} not in safe_click filter"


def test_safe_click_blocks_data_ad_attributes():
    """Elements with data-ad-*, data-ad-slot, etc. are blocked."""
    src = pathlib.Path(
        "src/ghosttraffic/behavior/safe_click.py"
    ).read_text(encoding="utf-8")
    assert "data-ad" in src
    assert "data-zone-id" in src


def test_safe_click_walks_deeper_ancestor_chain():
    """Was 6 levels, v162 extends to 8 (modern ad wrappers nest deep)."""
    src = pathlib.Path(
        "src/ghosttraffic/behavior/safe_click.py"
    ).read_text(encoding="utf-8")
    assert "i < 8" in src


def test_v162_comment_marker_present():
    src = pathlib.Path(
        "src/ghosttraffic/behavior/safe_click.py"
    ).read_text(encoding="utf-8")
    assert "v0.12.162" in src
