"""v0.12.185 — fake-popup dismisser.

Chef's 2027-01-03 screenshot: a fake "Phone Storage is Full —
Google Photos" popup appeared on cyberanowar.xyz. It was styled
like a system notification with Confirm / Cancel buttons and a
small X in the top-right. safe_click had detected the popup body
as not-interactive-enough and clicked Confirm, which navigated to
the scam ad's landing page — the exact thing chef has repeatedly
told me never to do.

The popup isn't using any of the `ad`/`popup`/`advert` class names
safe_click filters on; it masquerades as a legitimate modal. Need
a DEDICATED popup dismisser that:

  1. Scans for fixed/absolute overlays covering significant
     viewport area.
  2. Matches scam patterns in the text (Phone Storage is Full,
     Notification, Confirm, Allow, Continue, Download, etc.).
  3. Clicks the CLOSE control (X button, class contains close,
     aria-label close) if present; otherwise presses Escape.
  4. NEVER clicks the Confirm / Cancel / Allow / OK buttons.

Runs at:
  - Start of target_dwell (after first_pause)
  - Before every safe_background_click call
  - After multi_page navigation to a new internal page
"""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING

log = logging.getLogger(__name__)

if TYPE_CHECKING:
    from patchright.async_api import Page


# Patterns that mark a popup as a scam/fake-notification ad. Matches
# the VISIBLE text content of the overlay. Case-insensitive.
_SCAM_PATTERNS = [
    # Fake system notifications
    "phone storage is full",
    "storage is full",
    "storage almost full",
    "your system is infected",
    "your device is at risk",
    "your pc needs optimization",
    "recommended action",
    "critical alert",
    "virus detected",
    "malware detected",
    # Fake Google/Apple/Microsoft branding
    "google photos",
    "google drive",
    "icloud",
    "microsoft defender",
    "windows defender",
    # Fake OS notifications
    "new message",
    "unread message",
    "new notification",
    "you have won",
    "congratulations, you won",
    # Push permission scam prompts
    "allow notifications",
    "subscribe to notifications",
    "enable notifications",
    "click allow to continue",
    "allow to confirm you are not a robot",
]


_DISMISS_JS = r"""
(patterns) => {
  const haystack = patterns.map(s => s.toLowerCase());
  const isScamText = (txt) => {
    const t = (txt || '').toLowerCase().slice(0, 500);
    return haystack.some(p => t.includes(p));
  };

  // Find top-level fixed/absolute overlays covering significant area
  const w = window.innerWidth, h = window.innerHeight;
  const minArea = w * h * 0.04;  // 4% of viewport = worth inspecting
  const cands = [];
  const all = document.querySelectorAll('div, section, aside, dialog, body > *');
  for (const el of all) {
    try {
      const cs = getComputedStyle(el);
      if (cs.display === 'none' || cs.visibility === 'hidden') continue;
      if (cs.position !== 'fixed' && cs.position !== 'absolute') continue;
      const z = parseInt(cs.zIndex, 10);
      if (!isFinite(z) || z < 10) continue;
      const r = el.getBoundingClientRect();
      if (r.width * r.height < minArea) continue;
      if (r.bottom <= 0 || r.right <= 0) continue;
      if (r.top >= h || r.left >= w) continue;
      // Must contain scam text
      const t = el.textContent || '';
      if (!isScamText(t)) continue;
      cands.push(el);
    } catch (e) { continue; }
  }

  let dismissed = 0;
  const seen = [];
  for (const pop of cands) {
    // Look for close control inside this popup
    const closeSel = [
      '[aria-label*="close" i]',
      '[aria-label*="dismiss" i]',
      'button[title*="close" i]',
      '.close',
      '.modal-close',
      '.popup-close',
      '.dismiss',
      '[class*="close"]',
      '[role="button"][aria-label*="close" i]',
    ];
    let closer = null;
    for (const sel of closeSel) {
      try {
        const c = pop.querySelector(sel);
        if (c) { closer = c; break; }
      } catch (e) { continue; }
    }
    // Fallback: look for × / ⨯ / ✕ text in a clickable child that
    // is NOT the main Confirm/Cancel button (short text, top-right)
    if (!closer) {
      const kids = pop.querySelectorAll('button, a, [role="button"], span, div');
      for (const k of kids) {
        const t = (k.textContent || '').trim();
        if (t.length > 2) continue;
        if (/^[x×⨯✕✖╳✗]$/i.test(t)) { closer = k; break; }
      }
    }
    if (closer) {
      try {
        const r = closer.getBoundingClientRect();
        seen.push({
          rect: [Math.round(r.x), Math.round(r.y),
                 Math.round(r.width), Math.round(r.height)],
          text: (closer.textContent || '').slice(0, 20),
          strategy: 'close_button',
        });
        closer.click();
        dismissed++;
        continue;
      } catch (e) {}
    }

    // No close control: hide the overlay so it cannot intercept
    // clicks. Safer than pressing Escape (which may close dev tools
    // or other modals).
    try {
      pop.style.setProperty('display', 'none', 'important');
      pop.style.setProperty('visibility', 'hidden', 'important');
      pop.style.setProperty('pointer-events', 'none', 'important');
      seen.push({
        rect: null,
        text: (pop.textContent || '').slice(0, 30),
        strategy: 'hidden_no_close',
      });
      dismissed++;
    } catch (e) {}
  }
  return {dismissed, seen};
}
"""


async def dismiss_popups(page: "Page") -> int:
    """Scan for scam-pattern popups on the current page, click their
    close (X) control, or hide them with inline styles if no close
    control exists. Returns the number dismissed. Never clicks
    Confirm / Cancel / Allow / OK.
    """
    try:
        result = await page.evaluate(_DISMISS_JS, _SCAM_PATTERNS)
    except Exception as e:
        log.debug("popup_dismisser: probe failed: %r", e)
        return 0
    n = int(result.get("dismissed", 0)) if isinstance(result, dict) else 0
    if n:
        seen = result.get("seen", []) if isinstance(result, dict) else []
        log.info(
            "popup_dismisser: dismissed %d scam popup(s) via %s on %s",
            n,
            ",".join(s.get("strategy", "?") for s in seen),
            (page.url or "")[:60],
        )
    return n
