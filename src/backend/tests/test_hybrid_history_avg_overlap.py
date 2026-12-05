"""Unit test for average overlap score in hybrid history selection metric (ADR-002)."""
from __future__ import annotations

from unittest.mock import MagicMock

from app.services.twin_engine import TwinEngineService
from app.models.message import Message


def _make_message(content: str) -> Message:
    msg = MagicMock(spec=Message)
    msg.content = content
    msg.sender_name = None
    msg.channel = "gmail"
    msg.created_at = None
    msg.id = "test"
    return msg


def test_load_hybrid_history_emits_avg_overlap_score(caplog):
    """Selection metric includes avg_overlap_score for the similarity component."""
    pool = [
        _make_message("pro plan pricing $49 per month"),
        _make_message("thanks for the info on the plan"),
        _make_message("follow up on enterprise features"),
    ]
    mock_db = MagicMock()
    mock_db.query.return_value.filter.return_value.order_by.return_value.limit.return_value.all.return_value = pool

    incoming_msg = _make_message("pro plan?")
    incoming_msg.user_id = "u"
    incoming_msg.id = "in"
    incoming_msg.channel = "gmail"

    with caplog.at_level("INFO"):
        TwinEngineService._load_hybrid_history(mock_db, incoming_msg, "u")

    metric_recs = [rec for rec in caplog.records if "hybrid_history_selection" in rec.message]
    assert metric_recs
    rec = metric_recs[0]
    # Prefer extra payload; fall back to message text
    avg_overlap = getattr(rec, "avg_overlap_score", None)
    if avg_overlap is None:
        assert "avg_overlap_score=" in rec.message
    else:
        assert isinstance(avg_overlap, (int, float))
        assert 0.0 <= avg_overlap <= 1.0
