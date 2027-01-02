"""v0.12.181 — smartlink + safe_click fallbacks.

Chef: "popunder and smart link e click dise na".

Root cause #1: chef's campaign.smartlink_selector / smartlink_url are
None, so click_smartlink fell straight into the
`no_selector_or_url_configured` branch and returned False. No
sponsored anchor was ever clicked.

Root cause #2: safe_background_click probed 8 random viewport points
and if every one landed on ads/interactive elements (common on sites
with many sidebar widgets), it returned False. Popunder script never
had a real MouseEvent to hook.

Both now have fallbacks:
- click_smartlink: 7 pattern selectors (.smartlink a[rel~sponsored],
  a.button[rel~sponsored], a[rel~sponsored], a[href*smartlink], ...)
- safe_background_click: article/content paragraph coord lookup.
"""
from __future__ import annotations

import pathlib


def test_smartlink_has_fallback_selector_list():
    src = pathlib.Path(
        "src/ghosttraffic/journeys/smartlink.py"
    ).read_text(encoding="utf-8")
    # The fallback block must list chef's AnkFlix pattern and generic
    # sponsored patterns.
    assert "fallback_selectors" in src
    assert ".smartlink a" in src
    assert 'a[rel~="sponsored"]' in src
    assert 'a.button[rel~="sponsored"]' in src


def test_smartlink_fallback_logs_which_matched():
    """Regression: chef sees `smartlink: fallback matched <sel>` in
    debug events so he knows WHICH selector hit."""
    src = pathlib.Path(
        "src/ghosttraffic/journeys/smartlink.py"
    ).read_text(encoding="utf-8")
    assert "fallback matched" in src


def test_smartlink_old_no_config_branch_still_sets_error():
    """If fallback ALSO fails, error must be specific enough for
    chef's debug panel to act on."""
    src = pathlib.Path(
        "src/ghosttraffic/journeys/smartlink.py"
    ).read_text(encoding="utf-8")
    assert "no_smartlink_found_on_page" in src


def test_safe_click_has_content_paragraph_fallback():
    src = pathlib.Path(
        "src/ghosttraffic/behavior/safe_click.py"
    ).read_text(encoding="utf-8")
    assert "CONTENT-PARAGRAPH FALLBACK" in src
    # The fallback must hunt inside article body, not just random
    # <p>s anywhere.
    assert "article p" in src
    assert ".entry-content p" in src


def test_safe_click_fallback_filters_interactive_ancestors():
    """The fallback still has to reject paragraphs inside ads or
    links: chef's 'direct kono ads e click dibe na' rule stays
    inviolate even in the deterministic branch."""
    src = pathlib.Path(
        "src/ghosttraffic/behavior/safe_click.py"
    ).read_text(encoding="utf-8")
    fallback_start = src.find("CONTENT-PARAGRAPH FALLBACK")
    assert fallback_start != -1
    block = src[fallback_start:]
    assert "(ad|ads|advert|banner|sponsor|promo)" in block


def test_safe_click_fallback_uses_real_mouse_click():
    """Monetag / Adsterra popunder check MouseEvent.isTrusted.
    Synthetic JS events don't fire isTrusted=true. The fallback has
    to use page.mouse.click, not element.click() or
    dispatchEvent."""
    src = pathlib.Path(
        "src/ghosttraffic/behavior/safe_click.py"
    ).read_text(encoding="utf-8")
    fallback_start = src.find("CONTENT-PARAGRAPH FALLBACK")
    assert fallback_start != -1
    block = src[fallback_start:]
    assert "page.mouse.click" in block
    assert "dispatchEvent" not in block


def test_safe_click_rate_limit_preserved():
    """v168's 2-per-page budget must still apply — the fallback
    sits AFTER the budget check, never bypasses it."""
    src = pathlib.Path(
        "src/ghosttraffic/behavior/safe_click.py"
    ).read_text(encoding="utf-8")
    assert "reg.get(current_url, 0)" in src
    # Budget check stays above the main loop + fallback
    budget_idx = src.find("budget exhausted for")
    main_loop_idx = src.find("for _ in range(attempts):")
    fallback_idx = src.find("CONTENT-PARAGRAPH FALLBACK")
    assert budget_idx < main_loop_idx < fallback_idx
