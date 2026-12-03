"""Unit test for unique sender and channel counts in hybrid history selection metric (ADR-002)."""
from __future__ import annotations

from unittest.mock import MagicMock

from app.services.twin_engine import TwinEngineService
from app.models.message import Message


def _make_message(
    content: str,
    sender_name: str | None = None,
    channel: str | None = None,
) -> Message:
    msg = MagicMock(spec=Message)
    msg.content = content
    msg.sender_name = sender_name
    msg.channel = channel
    msg.created_at = None
    msg.id = "test"
    return msg


def test_load_hybrid_history_emits_unique_sender_and_channel_counts(caplog):
    """Selection metric includes unique_sender_count and unique_channel_count."""
    pool = [
        _make_message("pro plan pricing $49", sender_name="Alice", channel="gmail"),
        _make_message("thanks for the info", sender_name="Bob", channel="gmail"),
        _make_message("follow up on enterprise", sender_name="Alice", channel="instagram"),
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
    unique_senders = getattr(rec, "unique_sender_count", None)
    unique_channels = getattr(rec, "unique_channel_count", None)
    if unique_senders is None:
        assert "unique_sender_count=" in rec.message
    else:
        assert unique_senders >= 1
    if unique_channels is None:
        assert "unique_channel_count=" in rec.message
    else:
        assert unique_channels >= 1
