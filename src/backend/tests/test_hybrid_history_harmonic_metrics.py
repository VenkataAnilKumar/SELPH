"""Unit test for harmonic_mean_age_days and harmonic_mean_content_chars in hybrid history selection metric (ADR-002)."""
from __future__ import annotations

from datetime import datetime, UTC, timedelta
from unittest.mock import MagicMock

from app.services.twin_engine import TwinEngineService
from app.models.message import Message


def _make_message(content: str, age_days: float | None = None) -> Message:
    msg = MagicMock(spec=Message)
    msg.content = content
    msg.id = "test"
    if age_days is not None:
        msg.created_at = datetime.now(UTC) - timedelta(days=age_days)
    else:
        msg.created_at = None
    return msg


def test_load_hybrid_history_emits_harmonic_metrics(caplog):
    """Selection metric includes harmonic_mean_age_days and harmonic_mean_content_chars."""
    pool = [
        _make_message("relevant pricing info", age_days=1.0),
        _make_message("another relevant point", age_days=5.0),
        _make_message("unrelated", age_days=10.0),
    ]
    mock_db = MagicMock()
    mock_db.query.return_value.filter.return_value.order_by.return_value.limit.return_value.all.return_value = pool

    incoming_msg = _make_message("pricing question")
    incoming_msg.user_id = "u"
    incoming_msg.id = "in"

    with caplog.at_level("INFO"):
        TwinEngineService._load_hybrid_history(mock_db, incoming_msg, "u")

    metric_recs = [rec for rec in caplog.records if "hybrid_history_selection" in rec.message]
    assert metric_recs, "Expected hybrid_history_selection metric"
    rec = metric_recs[0]

    harm_age = getattr(rec, "harmonic_age_days", None)
    harm_len = getattr(rec, "harmonic_content_chars", None)

    if harm_age is None:
        assert "harmonic_age_days=" in rec.message
    else:
        assert harm_age >= 0.0

    if harm_len is None:
        assert "harmonic_content_chars=" in rec.message
    else:
        assert harm_len >= 0.0
