"""Unit test for range_age_days and range_content_chars in hybrid history selection metric (ADR-002)."""
from __future__ import annotations

from datetime import datetime, UTC, timedelta
from unittest.mock import MagicMock

from app.services.twin_engine import TwinEngineService
from app.models.message import Message


def _make_message(content: str, age_days: float) -> Message:
    msg = MagicMock(spec=Message)
    msg.content = content
    msg.sender_name = "Test"
    msg.channel = "gmail"
    msg.created_at = datetime.now(UTC) - timedelta(days=age_days)
    msg.id = "test"
    return msg


def test_load_hybrid_history_emits_range_metrics(caplog):
    """Selection metric includes range_age_days and range_content_chars (max - min)."""
    pool = [
        _make_message("short", 1.0),
        _make_message("medium length message", 3.0),
        _make_message("a much longer message that varies the content length significantly", 7.0),
        _make_message("another medium one", 5.0),
    ]
    mock_db = MagicMock()
    mock_db.query.return_value.filter.return_value.order_by.return_value.limit.return_value.all.return_value = pool

    incoming_msg = _make_message("pro plan?", 0.0)
    incoming_msg.user_id = "u"
    incoming_msg.id = "in"
    incoming_msg.channel = "gmail"

    with caplog.at_level("INFO"):
        TwinEngineService._load_hybrid_history(mock_db, incoming_msg, "u")

    metric_recs = [rec for rec in caplog.records if "hybrid_history_selection" in rec.message]
    assert metric_recs, "Expected hybrid_history_selection metric"
    rec = metric_recs[0]

    range_age = getattr(rec, "range_age_days", None)
    range_content = getattr(rec, "range_content_chars", None)
    if range_age is None:
        assert "range_age_days=" in rec.message
    else:
        assert isinstance(range_age, (int, float))
        assert range_age >= 0
    if range_content is None:
        assert "range_content_chars=" in rec.message
    else:
        assert isinstance(range_content, (int, float))
        assert range_content >= 0
