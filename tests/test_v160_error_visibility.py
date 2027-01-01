"""v0.12.160 — error visibility on Traces tab.

Chef: "currently 50 e dici akta prblm hoye kicu sesoon err ashe
but kothao dekha jai na ki karone error hoyse"

The error_reason WAS being saved to the DB and returned by the
/traces endpoint since earlier versions, but it was only shown
in the detail pane AFTER clicking a row. Chef running 50
sessions/day couldn't spot which rows had errors or what they
said without clicking each one.

v160 fixes UI visibility:
1. Inline error snippet appears directly under the row when
   outcome != "success" (first 180 chars of error_reason)
2. "Show errors (N)" button filters to only failed sessions
3. Filter input now matches against error text too
"""
from __future__ import annotations

import pathlib


TRACES_TSX = pathlib.Path("ui/renderer/components/Traces.tsx")


def test_only_errors_state_exists():
    src = TRACES_TSX.read_text(encoding="utf-8")
    assert "onlyErrors" in src
    assert "setOnlyErrors" in src


def test_show_errors_button_rendered():
    src = TRACES_TSX.read_text(encoding="utf-8")
    assert "Show errors (" in src
    assert "Only errors (" in src


def test_error_count_computed():
    src = TRACES_TSX.read_text(encoding="utf-8")
    assert "errorCount =" in src
    assert 'r.outcome !== \'success\'' in src


def test_filter_includes_error_text():
    src = TRACES_TSX.read_text(encoding="utf-8")
    # Filter should match against r.error too
    assert "(r.error || '')" in src


def test_error_inline_row_rendered():
    src = TRACES_TSX.read_text(encoding="utf-8")
    # Under each failed row, render the error message inline
    assert "r.outcome !== 'success' && r.error" in src
    assert "↳" in src  # arrow prefix for inline error


def test_error_row_uses_fragment_wrapper():
    """Each data row + optional error row must be wrapped in
    React.Fragment so they render as two TRs."""
    src = TRACES_TSX.read_text(encoding="utf-8")
    assert "React.Fragment" in src


def test_error_truncated_to_180_chars():
    src = TRACES_TSX.read_text(encoding="utf-8")
    # Avoid bloating the list with 5KB stack traces
    assert "r.error.length > 180" in src
    assert "r.error.slice(0, 180)" in src


def test_filter_placeholder_mentions_error():
    src = TRACES_TSX.read_text(encoding="utf-8")
    assert "filter (campaign, entry, keyword, error)" in src
