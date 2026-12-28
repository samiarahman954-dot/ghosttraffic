"""v0.12.131 — navigator.deviceMemory spec-cap.

Per W3C Device Memory spec, navigator.deviceMemory returns ONLY
buckets 0.25, 0.5, 1, 2, 4, 8. Every real Chrome/Edge/Firefox caps
at 8 even on a 32 GB machine.

hw_variance.py had _DESKTOP_MEM = [..., 16, 16, 32] and
_ANDROID_MEM = [..., 12]. These 16/32/12 values would reach
`Object.defineProperty(Navigator.prototype, 'deviceMemory', ...)`
and produce a fingerprint IMPOSSIBLE via spec — instant bot tell.

(Earlier v0.12.69 added a snap in stealth.py but hw_variance's
later override wins because both run in the same init script.)
"""
import sys
sys.path.insert(0, "src")


def test_desktop_mem_pool_capped_at_8():
    from ghosttraffic.browser.hw_variance import _DESKTOP_MEM
    for m in _DESKTOP_MEM:
        assert m <= 8, f"desktop deviceMemory {m} impossible per W3C spec"


def test_android_mem_pool_capped_at_8():
    from ghosttraffic.browser.hw_variance import _ANDROID_MEM
    for m in _ANDROID_MEM:
        assert m <= 8, f"Android deviceMemory {m} impossible per W3C spec"


def test_ios_mem_pool_capped_at_8():
    from ghosttraffic.browser.hw_variance import _IOS_MEM
    for m in _IOS_MEM:
        assert m <= 8


def test_rendered_js_never_emits_above_8():
    """hw_variance JS output must never contain deviceMemory > 8."""
    import re
    from ghosttraffic.browser.hw_variance import build_hw_override_js
    for i in range(100):
        pid = f"test-profile-{i}"
        for osf in ("ios", "android", "desktop"):
            js = build_hw_override_js(pid, os_family=osf)
            # Find the value
            m = re.search(r"deviceMemory.*?=>\s*(\d+)", js)
            if m:
                val = int(m.group(1))
                assert val <= 8, (
                    f"{osf} profile {pid}: deviceMemory={val} > 8"
                )


def test_hardware_concurrency_within_real_cpu_range():
    """hardwareConcurrency 2-24 is realistic. 32+ or 1 are tells."""
    from ghosttraffic.browser.hw_variance import (
        _IOS_CPU, _ANDROID_CPU, _DESKTOP_CPU,
    )
    for pool, name in [(_IOS_CPU, "iOS"), (_ANDROID_CPU, "Android"),
                         (_DESKTOP_CPU, "Desktop")]:
        for c in pool:
            assert 2 <= c <= 24, (
                f"{name} hardwareConcurrency {c} outside realistic range"
            )
