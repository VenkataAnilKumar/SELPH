"""Unit test for geom_age_days and geom_content_chars in hybrid history selection."""
from __future__ import annotations

from datetime import datetime, UTC, timedelta
from unittest.mock import MagicMock

import pytest

from app.services.twin_engine import TwinEngineService
from app.models.message import Message


def _make_message(content: str, rank_hint: int = 0, created_at: datetime | None = None) -> Message:
    msg = MagicMock(spec=Message)
    msg.content = content
    msg.id = f"msg-{rank_hint}"
    msg.created_at = created_at or datetime.now(UTC)
    return msg


def test_compute_selection_metrics_includes_geom():
    """_compute_selection_metrics includes geometric mean for ages and content lengths."""
    now = datetime.now(UTC)
    selected = [
        _make_message("short", created_at=now - timedelta(days=1)),
        _make_message("medium length message here", created_at=now - timedelta(days=2)),
        _make_message("a bit longer content for testing geometric mean", created_at=now - timedelta(days=3)),
    ]

    metrics = TwinEngineService._compute_selection_metrics(selected)

    assert "geom_age_days" in metrics
    assert "geom_content_chars" in metrics
    assert isinstance(metrics["geom_age_days"], float)
    assert isinstance(metrics["geom_content_chars"], float)
    assert metrics["geom_age_days"] > 0
    assert metrics["geom_content_chars"] > 0
