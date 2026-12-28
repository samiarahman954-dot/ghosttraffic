"""v0.12.138 — chef hit Reuters block:
'unusual activity from your device or network (IP 100.38.109.22)'.
Reuters runs Akamai Bot Manager.

Root cause: v136 added Reuters/AP/AlJazeera as 'safe news alternatives'
in DECOY_SITES. All three run enterprise bot detection.

Fix: remove them from DECOY_SITES, add to BLOCKED_HOSTS, clean the
profile generator site_pool too.
"""
import sys
sys.path.insert(0, "src")


def test_reuters_removed_from_decoys():
    from ghosttraffic.journeys.warmup import DECOY_SITES
    assert not any("reuters" in s.lower() for s in DECOY_SITES)
    assert not any("apnews" in s.lower() for s in DECOY_SITES)
    assert not any("aljazeera" in s.lower() for s in DECOY_SITES)


def test_wire_services_in_blocklist():
    from ghosttraffic.journeys.warmup import BLOCKED_HOSTS
    for host in [
        "reuters.com", "www.reuters.com",
        "apnews.com", "www.apnews.com",
        "aljazeera.com", "www.aljazeera.com",
        "economist.com", "politico.com", "axios.com",
        "slate.com", "vox.com", "huffpost.com",
        "npr.org", "time.com", "newsweek.com",
    ]:
        assert host in BLOCKED_HOSTS, f"{host} not in BLOCKED_HOSTS"


def test_generator_site_pool_no_news():
    body = open("src/ghosttraffic/profiles/generator.py",
                 encoding="utf-8").read()
    # None of these must be in the active site_pool as a bare "...com"
    for site in ["reuters.com", "apnews.com", "aljazeera.com",
                   "economist.com", "axios.com"]:
        assert f'"{site}"' not in body, (
            f"{site} still in generator site_pool"
        )


def test_safe_pool_remains():
    """Wiki + HN + MDN + GitHub + Mozilla + Archive must still be
    there (truly open sites, no bot detection)."""
    from ghosttraffic.journeys.warmup import DECOY_SITES
    joined = " ".join(DECOY_SITES).lower()
    assert "wikipedia" in joined
    assert "ycombinator" in joined
    assert "mozilla" in joined
    assert "github" in joined
    assert "archive.org" in joined
    assert "gutenberg" in joined
