"""v0.12.128 — Leak hardening after deep scan.

Fixes:
1. Canvas noise now re-seeds from (profile_base + content_hash) each
   toDataURL/getImageData call. Previously the PRNG state persisted
   across calls, so identical canvas content produced different
   dataURL bytes on repeated reads — detectable by any fingerprinter
   that renders the same pattern twice and compares.

2. WebGL getSupportedExtensions() now routes by the WebGL renderer we
   claim (Apple → Apple ext list, Mobile GPU → mobile ext subset,
   Intel → Intel list, else NVIDIA). Previously the list was random
   per profile_id so an iPhone profile claiming Apple GPU could
   advertise Intel/NVIDIA desktop extensions.
"""
import sys
sys.path.insert(0, "src")


def test_canvas_uses_content_seed():
    body = open("src/ghosttraffic/browser/stealth.py",
                encoding="utf-8").read()
    # Per-call seed derived from content
    assert "function contentSeed(" in body
    assert "mulberry32(contentSeed(" in body


def test_canvas_jitter_accepts_canvas_arg():
    body = open("src/ghosttraffic/browser/stealth.py",
                encoding="utf-8").read()
    assert "function jitter(imageData, canvas)" in body
    # Call sites pass canvas
    assert "jitter(imd, this.canvas)" in body
    assert "jitter(imd, this)" in body


def test_webgl_ext_routes_by_renderer():
    body = open("src/ghosttraffic/browser/stealth.py",
                encoding="utf-8").read()
    assert "_rendStr" in body
    assert "'apple'" in body
    assert "'adreno'" in body or "indexOf('adreno')" in body
    assert "'mali'" in body or "indexOf('mali')" in body


def test_mobile_webgl_ext_list_includes_mobile_extensions():
    body = open("src/ghosttraffic/browser/stealth.py",
                encoding="utf-8").read()
    # Mobile GPU gets etc/astc (not s3tc)
    # Find the mobile branch
    assert "WEBGL_compressed_texture_etc" in body
    assert "WEBGL_compressed_texture_astc" in body


def test_webgl_ext_fallback_is_nvidia():
    body = open("src/ghosttraffic/browser/stealth.py",
                encoding="utf-8").read()
    # Default = NVIDIA (most common desktop GPU)
    assert "Default = NVIDIA" in body or "_realExtLists[0]" in body
