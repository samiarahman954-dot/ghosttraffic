"""v0.12.119 — Unified URL pool field.

Chef wanted ONE field accepting 10-15 URLs (one per line). Random
per-session pick preserves backend behavior.
"""
import sys
sys.path.insert(0, "src")


def test_campaigns_ui_has_pool_field():
    body = open("ui/renderer/components/Campaigns.tsx", encoding="utf-8").read()
    assert "target_urls_pool" in body
    assert "one per line" in body.lower() or \
        "one per line" in body


def test_campaigns_ui_removed_old_two_fields():
    """The two separate Target URL + Extra URLs <Field> components
    should be gone from the render block (replaced by FieldTextarea)."""
    body = open("ui/renderer/components/Campaigns.tsx", encoding="utf-8").read()
    # Old rendering lines should be gone
    assert '<Field label="Target URL" tip={TIP.target_url}' not in body
    assert '<Field label="Extra target URLs' not in body


def test_campaigns_ui_has_textarea_component():
    body = open("ui/renderer/components/Campaigns.tsx", encoding="utf-8").read()
    assert "function FieldTextarea" in body or \
        "const FieldTextarea" in body
    assert "<FieldTextarea" in body


def test_campaigns_ui_split_url_pool_helper():
    body = open("ui/renderer/components/Campaigns.tsx", encoding="utf-8").read()
    assert "splitUrlPool" in body
    # Splits on both newlines AND commas
    assert "[\\n,]+" in body or r"/[\n,]+/" in body


def test_campaigns_ui_save_uses_first_as_primary():
    body = open("ui/renderer/components/Campaigns.tsx", encoding="utf-8").read()
    # First URL goes to target_url, rest to target_urls_extra
    assert "const [primary, ...extra]" in body
    assert "target_url: primary" in body
    assert "target_urls_extra: extra" in body


def test_campaigns_ui_load_combines_urls():
    body = open("ui/renderer/components/Campaigns.tsx", encoding="utf-8").read()
    # When loading existing campaign, combine target_url + extras into pool
    assert "target_urls_pool: pool" in body
    assert "target_urls_extra ?? []" in body


def test_backend_rotation_still_works():
    """Backend _pick_target_url stays unchanged — pool rotation works."""
    import random
    from ghosttraffic.journeys.planner import _pick_target_url

    class FakeCampaign:
        target_url = "https://example.com/"
        target_urls_extra = [
            "https://example.com/post-1/",
            "https://example.com/post-2/",
            "https://example.com/category/news/",
        ]

    rng = random.Random(42)
    picks = set()
    for _ in range(50):
        picks.add(_pick_target_url(FakeCampaign(), rng))
    # Should pick from all 4 (primary + 3 extras) — likely ≥3 in 50 draws
    assert len(picks) >= 3
    assert "https://example.com/" in picks or \
        "https://example.com/post-1/" in picks


def test_validation_rejects_empty_pool():
    body = open("ui/renderer/components/Campaigns.tsx", encoding="utf-8").read()
    # Save should error if urls.length === 0
    assert "urls.length === 0" in body
