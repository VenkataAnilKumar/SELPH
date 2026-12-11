"""Unit test for selection_ratio, avg_recency_score, score weights, and avg_content_chars in hybrid history selection metric (ADR-002)."""
from __future__ import annotations

from unittest.mock import MagicMock

from app.services.twin_engine import TwinEngineService
from app.models.message import Message


def _make_message(content: str, rank_hint: int = 0) -> Message:
    msg = MagicMock(spec=Message)
    msg.content = content
    msg.id = f"msg-{rank_hint}"
    msg.created_at = None
    msg.sender_name = None
    msg.channel = None
    return msg


def test_load_hybrid_history_emits_selection_ratio_and_avg_recency(caplog):
    """Selection metric includes selection_ratio, avg_recency_score, configured weights, and avg_content_chars."""
    pool = [
        _make_message("pro plan pricing $49", rank_hint=0),
        _make_message("unrelated weather chat", rank_hint=1),
        _make_message("follow up on enterprise pricing", rank_hint=2),
    ]
    mock_db = MagicMock()
    mock_db.query.return_value.filter.return_value.order_by.return_value.limit.return_value.all.return_value = pool

    incoming_msg = _make_message("pro plan price?")
    incoming_msg.user_id = "u"
    incoming_msg.id = "in"
    incoming_msg.channel = "gmail"

    with caplog.at_level("INFO"):
        TwinEngineService._load_hybrid_history(mock_db, incoming_msg, "u")

    metric_recs = [rec for rec in caplog.records if "hybrid_history_selection" in rec.message]
    assert metric_recs, "Expected hybrid_history_selection metric"
    rec = metric_recs[0]

    # Prefer structured extra payload when available
    selection_ratio = getattr(rec, "selection_ratio", None)
    avg_recency = getattr(rec, "avg_recency_score", None)
    recency_weight = getattr(rec, "recency_weight", None)
    overlap_weight = getattr(rec, "overlap_weight", None)
    avg_content = getattr(rec, "avg_content_chars", None)

    if selection_ratio is None:
        assert "selection_ratio=" in rec.message
    else:
        assert 0.0 <= selection_ratio <= 1.0

    if avg_recency is None:
        assert "avg_recency_score=" in rec.message
    else:
        assert 0.0 <= avg_recency <= 1.0

    if recency_weight is None:
        assert "recency_weight=" in rec.message
    else:
        assert 0.0 <= recency_weight <= 1.0

    if overlap_weight is None:
        assert "overlap_weight=" in rec.message
    else:
        assert 0.0 <= overlap_weight <= 1.0

    if avg_content is None:
        assert "avg_content_chars=" in rec.message
    else:
        assert avg_content >= 0.0
