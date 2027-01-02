"""Tests for the safe_click primitive.

We test the probe-JS logic by evaluating it in plain Python against a
simulated DOM dict — the JS itself is covered by the headed-integration
layer; here we lock in the Python wrapper's behaviour."""
from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from ghosttraffic.behavior.safe_click import safe_background_click


def _fake_page(viewport=(1280, 720), verdicts=None, click_ok=True):
    """Build a mock Playwright Page with scripted evaluate() verdicts.

    v0.12.185 — safe_background_click now calls dismiss_popups() as
    its first evaluate; the mock prepends a no-op dismiss response so
    the viewport / verdict responses line up with what the probe code
    actually reads."""
    page = MagicMock()
    page.evaluate = AsyncMock()
    responses = [
        {"dismissed": 0, "seen": []},  # popup_dismisser no-op
        {"w": viewport[0], "h": viewport[1]},  # viewport probe
    ]
    responses.extend(verdicts or [])
    page.evaluate.side_effect = responses
    page.mouse = MagicMock()
    page.mouse.click = AsyncMock(
        side_effect=(None if click_ok else Exception("fail")))
    page.url = "https://example.com/"
    page.context = MagicMock()
    return page


def test_safe_click_clicks_first_safe_point():
    page = _fake_page(
        verdicts=[{"safe": False, "reason": "interactive:a"},
                  {"safe": True}])

    async def _run():
        return await safe_background_click(page, attempts=8)

    assert asyncio.run(_run()) is True
    page.mouse.click.assert_awaited_once()


def test_safe_click_returns_false_when_no_safe_point():
    page = _fake_page(
        verdicts=[{"safe": False, "reason": "interactive:img"}] * 8)

    async def _run():
        return await safe_background_click(page, attempts=8)

    assert asyncio.run(_run()) is False
    page.mouse.click.assert_not_called()


def test_safe_click_bails_on_tiny_viewport():
    page = _fake_page(viewport=(50, 50))

    async def _run():
        return await safe_background_click(page)

    assert asyncio.run(_run()) is False
    page.mouse.click.assert_not_called()


def test_safe_click_handles_viewport_probe_crash():
    page = MagicMock()
    page.evaluate = AsyncMock(side_effect=Exception("page crashed"))
    page.mouse = MagicMock()
    page.mouse.click = AsyncMock()

    async def _run():
        return await safe_background_click(page)

    assert asyncio.run(_run()) is False
    page.mouse.click.assert_not_called()


def test_safe_click_skips_ad_classes():
    """JS verdict with reason=ad-ish must cause retry."""
    page = _fake_page(
        verdicts=[{"safe": False, "reason": "ad-ish"},
                  {"safe": False, "reason": "role:button"},
                  {"safe": True}])

    async def _run():
        return await safe_background_click(page, attempts=8)

    assert asyncio.run(_run()) is True
    assert page.mouse.click.await_count == 1
