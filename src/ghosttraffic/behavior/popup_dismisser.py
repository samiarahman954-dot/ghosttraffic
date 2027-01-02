"""v0.12.187 — simple popup dismisser.

Chef's rule, said plain:
  "target load hole popup ashle hide kore dao, real ads e click
   NEVER."

No pattern matching. No 'is this Adsterra vs a scam' branching.
No clicking anywhere. Just: find any visible overlay that covers
a chunk of the viewport with a high z-index, hide it via inline
styles. Done.
"""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING

log = logging.getLogger(__name__)

if TYPE_CHECKING:
    from patchright.async_api import Page


_DISMISS_JS = r"""
() => {
  const w = window.innerWidth, h = window.innerHeight;
  // Anything covering 5% of the viewport is a real overlay, not a
  // sticky bottom bar or tooltip.
  const minArea = w * h * 0.05;
  let hidden = 0;
  const seen = [];

  const all = document.querySelectorAll(
    'div, section, aside, dialog, body > *');
  for (const el of all) {
    try {
      const cs = getComputedStyle(el);
      if (cs.display === 'none' || cs.visibility === 'hidden'
          || cs.opacity === '0') continue;
      if (cs.position !== 'fixed' && cs.position !== 'absolute') continue;
      const z = parseInt(cs.zIndex, 10);
      if (!isFinite(z) || z < 10) continue;
      const r = el.getBoundingClientRect();
      if (r.width * r.height < minArea) continue;
      if (r.bottom <= 0 || r.right <= 0) continue;
      if (r.top >= h || r.left >= w) continue;

      // Hide — no click anywhere, ever.
      el.style.setProperty('display', 'none', 'important');
      el.style.setProperty('visibility', 'hidden', 'important');
      el.style.setProperty('pointer-events', 'none', 'important');
      hidden++;
      seen.push({
        tag: el.tagName,
        id: (el.id || '').slice(0, 30),
        area_pct: Math.round((r.width * r.height) / (w * h) * 100),
        z: z,
      });
    } catch (e) { continue; }
  }
  return {hidden, seen};
}
"""


async def dismiss_popups(page: "Page") -> int:
    """Hide any visible fixed/absolute overlay that covers >=5% of
    the viewport and has z-index >= 10. Never clicks anything.
    Returns the number hidden."""
    try:
        result = await page.evaluate(_DISMISS_JS)
    except Exception as e:
        log.debug("popup_dismisser: probe failed: %r", e)
        return 0
    n = int(result.get("hidden", 0)) if isinstance(result, dict) else 0
    if n:
        seen = result.get("seen", []) if isinstance(result, dict) else []
        summary = ",".join(
            f"{s.get('tag')}#{s.get('id','') or '-'}:{s.get('area_pct')}%"
            for s in seen
        )
        log.info(
            "popup_dismisser: hid %d overlay(s) [%s] on %s",
            n, summary, (page.url or "")[:60],
        )
    return n
