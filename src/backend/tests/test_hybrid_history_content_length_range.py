"""Unit test for min_content_chars and max_content_chars in hybrid history selection metric (ADR-002)."""
from __future__ import annotations

from unittest.mock import MagicMock

from app.services.twin_engine import TwinEngineService
from app.models.message import Message


def _make_message(content: str) -> Message:
    msg = MagicMock(spec=Message)
    msg.content = content
    msg.sender_name = "Test"
    msg.channel = "gmail"
    msg.created_at = None
    msg.id = "test"
    return msg


def test_load_hybrid_history_emits_content_length_range(caplog):
    """Selection metric includes min_content_chars and max_content_chars."""
    pool = [
        _make_message("short"),
        _make_message("medium length message here"),
        _make_message("this is a much longer message that should be the max"),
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
    assert metric_recs, "Expected hybrid_history_selection metric"
    rec = metric_recs[0]

    # Prefer structured extra payload when available
    min_chars = getattr(rec, "min_content_chars", None)
    max_chars = getattr(rec, "max_content_chars", None)
    if min_chars is None:
        assert "min_content_chars=" in rec.message
    else:
        assert min_chars >= 0
    if max_chars is None:
        assert "max_content_chars=" in rec.message
    else:
        assert max_chars >= min_chars if min_chars is not None else True
