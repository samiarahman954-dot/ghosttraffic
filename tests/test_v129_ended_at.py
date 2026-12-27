"""v0.12.129 — ProfileSession.ended_at now set on finish.

Found during round 12 audit. Worker created session rows without
setting ended_at, leaving it NULL. Flow Check panel saw ended_at:null
for every session, and future duration queries would be unusable.

Fix: worker sets ended_at=datetime.now(timezone.utc) at the moment
the row is created (session has just finished).
"""


def test_worker_sets_ended_at():
    body = open("src/ghosttraffic/scheduler/worker.py",
                encoding="utf-8").read()
    # The ProfileSession() call must include ended_at
    # Find the ProfileSession( block
    idx = body.find("session_row = ProfileSession(")
    assert idx > 0, "worker must create ProfileSession"
    # Find the matching closing paren
    block = body[idx:idx + 1500]
    assert "ended_at=" in block, "ProfileSession must set ended_at"


def test_ended_at_uses_timezone_aware():
    body = open("src/ghosttraffic/scheduler/worker.py",
                encoding="utf-8").read()
    # Verify aware datetime, not naive
    assert "datetime.now(timezone.utc)" in body


def test_flow_endpoint_handles_ended_at():
    """Flow endpoint already handled None gracefully — verify still does."""
    body = open("src/ghosttraffic/api/flow.py",
                encoding="utf-8").read()
    assert "r.ended_at.isoformat() if r.ended_at else None" in body
