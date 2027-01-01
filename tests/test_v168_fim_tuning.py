"""v0.12.168 — FIM tuning based on chef's real report.

Chef's 2027-01-01 FIM report showed 31.6% recovery rate with 19
hijacks in one session. Root cause dissection:

1. Many "hijacks" were actually Chromium error pages (chromewebdata)
   from failed goto/load — not real ad hijacks. Each one was logged
   as a hijack and tried 3 recovery strategies that all failed
   (because the error wasn't an ad; it was a proxy/DNS issue).

2. safe_background_click fired many times per session; each click
   triggered publisher's popunder nav-push, which hijacked the tab,
   which FIM tried to recover from. Net: 19 hijack-recovery cycles
   where 2 would have been enough.

3. "ALL RECOVERY FAILED" messages spammed the log because after
   strategy 3 (goto_target) failed, we kept trying on every poll.

4. "ZERO internal links" on /tag/backup-recovery/ — multi_page
   rejected the homepage-style tag index because of the "/" path
   check even though we were clearly on a tag list page.

Fixes in v168:

- FIM recognizes chrome-error / chromewebdata / about: / data: /
  file: as browser-internal states, not hijacks. Silent goto retry,
  no hijack log.

- FIM backs off after 3 failed recoveries per session.

- goto_target failure captures the exception type + message into
  hijack.goto_error so chef's Flow tab shows the real root cause.

- safe_background_click is rate-limited to 2 clicks per page URL
  per context. Prevents runaway hijack-recover churn.

- multi_page normalizes www. on both sides of the same-domain
  check. The "home / path == /" rejection only fires when we are
  actually on the bare home URL (tag/category index stays
  browsable).
"""
from __future__ import annotations

import pathlib


def test_fim_ignores_chromewebdata_as_hijack():
    src = pathlib.Path(
        "src/ghosttraffic/behavior/flow_integrity.py"
    ).read_text(encoding="utf-8")
    assert "chromewebdata" in src
    assert "chrome-error:" in src
    assert "about:" in src
    assert "is_browser_internal" in src


def test_fim_silent_retry_on_browser_internal():
    """Browser-internal states MUST NOT be counted as hijacks."""
    src = pathlib.Path(
        "src/ghosttraffic/behavior/flow_integrity.py"
    ).read_text(encoding="utf-8")
    start = src.find("is_browser_internal = (")
    body = src[start:start + 1500]
    # The early-return path after is_browser_internal does NOT append
    # to self.hijacks
    assert "self.hijacks.append" not in body


def test_fim_backs_off_after_three_failures():
    src = pathlib.Path(
        "src/ghosttraffic/behavior/flow_integrity.py"
    ).read_text(encoding="utf-8")
    assert "self.recovery_failures >= 3" in src


def test_fim_captures_goto_error_detail():
    """goto_target failures now carry the exception class + message
    so chef's Flow tab shows the real cause (proxy, DNS, cert, etc)
    instead of a blank 'FAILED'."""
    src = pathlib.Path(
        "src/ghosttraffic/behavior/flow_integrity.py"
    ).read_text(encoding="utf-8")
    assert 'goto_err = f"{type(e).__name__}: {str(e)[:120]}"' in src
    assert 'hijack["goto_error"] = goto_err' in src


def test_safe_click_rate_limited_per_page():
    """safe_background_click caps at 2 fires per unique page URL."""
    src = pathlib.Path(
        "src/ghosttraffic/behavior/safe_click.py"
    ).read_text(encoding="utf-8")
    assert "_gt_safeclick_count" in src
    assert "n >= 2" in src
    assert "budget exhausted" in src


def test_multi_page_normalizes_www():
    """Same-domain check must treat www.X and X as equivalent."""
    src = pathlib.Path(
        "src/ghosttraffic/behavior/multi_page_journey.py"
    ).read_text(encoding="utf-8")
    assert 'want = same_domain[4:] if same_domain.startswith("www.")' in src
    assert 'host = host[4:]' in src


def test_multi_page_allows_tag_index_links():
    """The '/' path rejection only fires when we are currently on
    the bare home URL — tag/category index pages (which link to
    the home or other index pages) should browse fine."""
    src = pathlib.Path(
        "src/ghosttraffic/behavior/multi_page_journey.py"
    ).read_text(encoding="utf-8")
    assert "page.url.rstrip" in src


def test_fim_report_schema_includes_goto_error():
    """When hijack records exist with a goto_error field, the
    aggregation endpoint passes them through to chef's UI (no
    filtering). Tested indirectly via structure."""
    src = pathlib.Path(
        "src/ghosttraffic/api/flow.py"
    ).read_text(encoding="utf-8")
    # The endpoint uses the raw hijack dicts, so goto_error flows
    # through automatically. Sanity check that we don't strip it.
    assert 'detail.get("hijacks"' in src
