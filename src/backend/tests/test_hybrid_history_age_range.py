"""Unit test for min_age_days and max_age_days in hybrid history selection metric (ADR-002)."""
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


def test_load_hybrid_history_emits_age_range(caplog):
    """Selection metric includes min_age_days and max_age_days."""
    pool = [
        _make_message("recent", 0.5),
        _make_message("medium", 3.0),
        _make_message("older", 10.0),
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

    # Prefer structured extra payload when available
    min_age = getattr(rec, "min_age_days", None)
    max_age = getattr(rec, "max_age_days", None)
    if min_age is None:
        assert "min_age_days=" in rec.message
    else:
        assert min_age >= 0
    if max_age is None:
        assert "max_age_days=" in rec.message
    else:
        assert max_age >= min_age if min_age is not None else True
