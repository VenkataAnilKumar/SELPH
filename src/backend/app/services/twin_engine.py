"""Twin engine service for SELPH digital twin.

Implements hybrid short-term memory retrieval (ADR-002) with structured observability metrics,
relative-time history prompts, diversity filtering, min-score thresholds, and fallbacks.
"""
from __future__ import annotations

import logging
import re
import statistics
from datetime import datetime, UTC
from typing import Any

from sqlalchemy.orm import Session

from app.config import settings
from app.models.message import Message

logger = logging.getLogger(__name__)

# Basic English stopwords for token overlap (prevents artificial Jaccard inflation)
_STOPWORDS = frozenset(
    """
    a an the and or but if then else when at by for with about against between into through during before after above below to from up down in out on off over under again further then once here there all any both each few more most other some such no nor not only own same so than too very can will just should now
    is am are was were be been being have has had do does did doing
    this that these those it its i me my we our you your he him his she her they them their
    what which who whom whose where why how
    """.split()
)


class TwinEngineService:
    """Core service for twin drafting, context loading, and safety routing.

    Focus of this restoration: production-quality hybrid history retrieval matching
    existing unit tests and ADR-002 observability requirements.
    """

    # ------------------------------------------------------------------
    # Hybrid history retrieval (ADR-002)
    # ------------------------------------------------------------------

    @staticmethod
    def _tokenize(text: str | None) -> set[str]:
        if not text:
            return set()
        tokens = re.findall(r"\b[a-zA-Z0-9$]+\b", text.lower())
        return {t for t in tokens if t not in _STOPWORDS and len(t) > 1}

    @staticmethod
    def _jaccard(a: set[str], b: set[str]) -> float:
        if not a or not b:
            return 0.0
        inter = len(a & b)
        union = len(a | b)
        return inter / union if union else 0.0

    @classmethod
    def _compute_recency(cls, message: Message, rank: int, pool_size: int) -> float:
        """Return the pure recency component (0-1) used in hybrid scoring."""
        if getattr(settings, "hybrid_history_use_time_based_recency", False):
            created = getattr(message, "created_at", None)
            if created is None:
                return 0.5
            now = datetime.now(UTC)
            if created.tzinfo is None:
                created = created.replace(tzinfo=UTC)
            age_days = max(0.0, (now - created).total_seconds() / 86400.0)
            half = max(0.1, float(getattr(settings, "hybrid_history_recency_half_life_days", 7.0)))
            return 0.5 ** (age_days / half)
        # Rank-based (0 = most recent)
        if pool_size <= 1:
            return 1.0
        return 1.0 - (rank / max(1, pool_size - 1))

    @classmethod
    def _score_history_message(
        cls,
        message: Message,
        incoming_text: str,
        rank: int,
        pool_size: int,
    ) -> float:
        """Hybrid score: weighted recency + stopword-filtered token overlap."""
        incoming_tokens = cls._tokenize(incoming_text)
        msg_tokens = cls._tokenize(getattr(message, "content", "") or "")
        overlap = cls._jaccard(incoming_tokens, msg_tokens)
        recency = cls._compute_recency(message, rank, pool_size)

        rw = float(getattr(settings, "hybrid_history_recency_weight", 0.7))
        ow = float(getattr(settings, "hybrid_history_overlap_weight", 0.3))
        total_w = rw + ow or 1.0
        return (rw * recency + ow * overlap) / total_w

    @classmethod
    def _load_recent_history(cls, db: Session, incoming: Message, user_id: str, limit: int | None = None) -> list[Message]:
        """Pure recency fallback (same-sender, optional cross-channel)."""
        limit = limit or getattr(settings, "hybrid_history_top_k", 5)
        q = db.query(Message).filter(Message.user_id == user_id)
        if not getattr(settings, "hybrid_history_cross_channel", False):
            q = q.filter(Message.channel == getattr(incoming, "channel", None))
        # Exclude the incoming message itself if present
        if getattr(incoming, "id", None):
            q = q.filter(Message.id != incoming.id)
        return (
            q.order_by(Message.created_at.desc())
            .limit(limit)
            .all()
        )

    @classmethod
    def _load_hybrid_history(cls, db: Session, incoming: Message, user_id: str) -> list[Message]:
        """Hybrid retrieval: score pool, filter, diversity, top-k. Emits structured metrics."""
        pool_size = int(getattr(settings, "hybrid_history_pool_size", 20))
        top_k = int(getattr(settings, "hybrid_history_top_k", 5))
        min_score = float(getattr(settings, "hybrid_history_min_score", 0.0))
        div_thresh = float(getattr(settings, "hybrid_history_diversity_threshold", 0.0))

        # Fetch candidate pool (recency ordered)
        q = db.query(Message).filter(Message.user_id == user_id)
        if not getattr(settings, "hybrid_history_cross_channel", False):
            q = q.filter(Message.channel == getattr(incoming, "channel", None))
        if getattr(incoming, "id", None):
            q = q.filter(Message.id != incoming.id)
        pool: list[Message] = (
            q.order_by(Message.created_at.desc())
            .limit(pool_size)
            .all()
        )

        if not pool:
            return []

        incoming_text = getattr(incoming, "content", "") or ""
        incoming_tokens = cls._tokenize(incoming_text)
        scored: list[tuple[float, Message, int]] = []
        for rank, msg in enumerate(pool):
            score = cls._score_history_message(msg, incoming_text, rank=rank, pool_size=len(pool))
            scored.append((score, msg, rank))

        # Filter by min_score
        qualified = [(s, m, r) for s, m, r in scored if s >= min_score]
        filtered_count = len(scored) - len(qualified)
        if filtered_count > 0:
            logger.info(
                "hybrid_history_min_score_filtered filtered_count=%d min_score=%.3f pool=%d",
                filtered_count,
                min_score,
                len(pool),
                extra={
                    "metric": "hybrid_history_min_score_filtered",
                    "filtered_count": filtered_count,
                    "min_score": min_score,
                    "pool_size": len(pool),
                },
            )

        if not qualified:
            logger.info(
                "hybrid_history_fallback reason=min_score pool=%d",
                len(pool),
                extra={"metric": "hybrid_history_fallback", "reason": "min_score", "pool_size": len(pool)},
            )
            return cls._load_recent_history(db, incoming, user_id, limit=top_k)

        # Sort by score descending
        qualified.sort(key=lambda x: x[0], reverse=True)

        # Diversity filter (greedy)
        selected: list[tuple[float, Message, int]] = []
        diversity_skipped = 0
        for score, msg, rank in qualified:
            if len(selected) >= top_k:
                break
            if div_thresh > 0 and selected:
                msg_tokens = cls._tokenize(getattr(msg, "content", "") or "")
                too_similar = False
                for _, prev, _ in selected:
                    prev_tokens = cls._tokenize(getattr(prev, "content", "") or "")
                    if cls._jaccard(msg_tokens, prev_tokens) >= div_thresh:
                        too_similar = True
                        break
                if too_similar:
                    diversity_skipped += 1
                    continue
            selected.append((score, msg, rank))

        if diversity_skipped > 0:
            logger.info(
                "hybrid_history_diversity_skipped skipped=%d threshold=%.2f",
                diversity_skipped,
                div_thresh,
                extra={
                    "metric": "hybrid_history_diversity_skipped",
                    "diversity_skipped_count": diversity_skipped,
                    "threshold": div_thresh,
                },
            )

        # Final selection metrics
        if selected:
            scores = [s for s, _, _ in selected]
            avg_score = sum(scores) / len(scores)
            min_s = min(scores)
            max_s = max(scores)
            # Age
            ages = []
            now = datetime.now(UTC)
            for _, m, _ in selected:
                created = getattr(m, "created_at", None)
                if created:
                    if created.tzinfo is None:
                        created = created.replace(tzinfo=UTC)
                    ages.append(max(0.0, (now - created).total_seconds() / 86400.0))
            avg_age = sum(ages) / len(ages) if ages else 0.0
            min_age = min(ages) if ages else 0.0
            max_age = max(ages) if ages else 0.0
            std_age = statistics.stdev(ages) if len(ages) > 1 else 0.0
            median_age = statistics.median(ages) if ages else 0.0
            # 90th percentile for upper-tail observability (robust to single extreme outlier)
            p90_age = statistics.quantiles(ages, n=10)[8] if len(ages) >= 2 else (ages[0] if ages else 0.0)
            # 10th percentile for lower-tail observability (robust to single extreme outlier)
            p10_age = statistics.quantiles(ages, n=10)[0] if len(ages) >= 2 else (ages[0] if ages else 0.0)
            # Skew (mean - median) for distribution shape observability (positive = right skew)
            skew_age = avg_age - median_age
            # Interquartile range (Q3 - Q1) for robust spread / outlier observability
            if len(ages) >= 2:
                qs = statistics.quantiles(ages, n=4)
                iqr_age = qs[2] - qs[0]
            else:
                iqr_age = 0.0
            # Coefficient of variation (std/mean) for relative spread observability
            cv_age = (std_age / avg_age) if avg_age > 0 else 0.0

            # Overlap component for observability (separate from hybrid score)
            overlaps = []
            recencies = []
            for _, m, rank in selected:
                msg_tokens = cls._tokenize(getattr(m, "content", "") or "")
                overlaps.append(cls._jaccard(incoming_tokens, msg_tokens))
                recencies.append(cls._compute_recency(m, rank, len(pool)))
            avg_overlap = sum(overlaps) / len(overlaps) if overlaps else 0.0
            avg_recency = sum(recencies) / len(recencies) if recencies else 0.0

            # Diversity of speakers and channels in selected history
            unique_senders = {
                (getattr(m, "sender_name", None) or "").strip()
                for _, m, _ in selected
                if (getattr(m, "sender_name", None) or "").strip()
            }
            unique_channels = {
                (getattr(m, "channel", None) or "").strip()
                for _, m, _ in selected
                if (getattr(m, "channel", None) or "").strip()
            }
            unique_sender_count = len(unique_senders)
            unique_channel_count = len(unique_channels)
            selection_ratio = len(selected) / len(pool) if pool else 0.0

            # Configured weights for score composition observability
            rw = float(getattr(settings, "hybrid_history_recency_weight", 0.7))
            ow = float(getattr(settings, "hybrid_history_overlap_weight", 0.3))

            # Content length for density / prompt-bloat observability
            content_lens = [len(getattr(m, "content", "") or "") for _, m, _ in selected]
            avg_content_chars = sum(content_lens) / len(content_lens) if content_lens else 0.0
            total_content_chars = sum(content_lens)
            min_content_chars = min(content_lens) if content_lens else 0
            max_content_chars = max(content_lens) if content_lens else 0
            std_content_chars = statistics.stdev(content_lens) if len(content_lens) > 1 else 0.0
            median_content_chars = statistics.median(content_lens) if content_lens else 0.0
            # 90th percentile for upper-tail content length observability
            p90_content_chars = statistics.quantiles(content_lens, n=10)[8] if len(content_lens) >= 2 else (content_lens[0] if content_lens else 0)
            # 10th percentile for lower-tail content length observability
            p10_content_chars = statistics.quantiles(content_lens, n=10)[0] if len(content_lens) >= 2 else (content_lens[0] if content_lens else 0)
            # Skew (mean - median) for distribution shape observability (positive = right skew)
            skew_content_chars = avg_content_chars - median_content_chars
            # Interquartile range (Q3 - Q1) for robust spread / outlier observability
            if len(content_lens) >= 2:
                qs = statistics.quantiles(content_lens, n=4)
                iqr_content_chars = qs[2] - qs[0]
            else:
                iqr_content_chars = 0.0
            # Coefficient of variation (std/mean) for relative spread observability
            cv_content_chars = (std_content_chars / avg_content_chars) if avg_content_chars > 0 else 0.0

            logger.info(
                "hybrid_history_selection selected=%d avg_score=%.3f min_selected_score=%.3f max_selected_score=%.3f avg_age_days=%.2f min_age_days=%.2f max_age_days=%.2f std_age_days=%.2f median_age_days=%.2f p90_age_days=%.2f p10_age_days=%.2f skew_age_days=%.2f iqr_age_days=%.2f cv_age_days=%.3f avg_overlap_score=%.3f avg_recency_score=%.3f diversity_skipped_count=%d filtered_count=%d unique_sender_count=%d unique_channel_count=%d selection_ratio=%.3f recency_weight=%.2f overlap_weight=%.2f avg_content_chars=%.1f total_content_chars=%d min_content_chars=%d max_content_chars=%d std_content_chars=%.1f median_content_chars=%.1f p90_content_chars=%.1f p10_content_chars=%.1f skew_content_chars=%.1f iqr_content_chars=%.1f cv_content_chars=%.3f pool=%d",
                len(selected),
                avg_score,
                min_s,
                max_s,
                avg_age,
                min_age,
                max_age,
                std_age,
                median_age,
                p90_age,
                p10_age,
                skew_age,
                iqr_age,
                cv_age,
                avg_overlap,
                avg_recency,
                diversity_skipped,
                filtered_count,
                unique_sender_count,
                unique_channel_count,
                selection_ratio,
                rw,
                ow,
                avg_content_chars,
                total_content_chars,
                min_content_chars,
                max_content_chars,
                std_content_chars,
                median_content_chars,
                p90_content_chars,
                p10_content_chars,
                skew_content_chars,
                iqr_content_chars,
                cv_content_chars,
                len(pool),
                extra={
                    "metric": "hybrid_history_selection",
                    "selected_count": len(selected),
                    "avg_score": round(avg_score, 4),
                    "min_selected_score": round(min_s, 4),
                    "max_selected_score": round(max_s, 4),
                    "avg_age_days": round(avg_age, 2),
                    "min_age_days": round(min_age, 2),
                    "max_age_days": round(max_age, 2),
                    "std_age_days": round(std_age, 2),
                    "median_age_days": round(median_age, 2),
                    "p90_age_days": round(p90_age, 2),
                    "p10_age_days": round(p10_age, 2),
                    "skew_age_days": round(skew_age, 2),
                    "iqr_age_days": round(iqr_age, 2),
                    "cv_age_days": round(cv_age, 4),
                    "avg_overlap_score": round(avg_overlap, 4),
                    "avg_recency_score": round(avg_recency, 4),
                    "diversity_skipped_count": diversity_skipped,
                    "filtered_count": filtered_count,
                    "unique_sender_count": unique_sender_count,
                    "unique_channel_count": unique_channel_count,
                    "selection_ratio": round(selection_ratio, 4),
                    "recency_weight": round(rw, 4),
                    "overlap_weight": round(ow, 4),
                    "avg_content_chars": round(avg_content_chars, 1),
                    "total_content_chars": total_content_chars,
                    "min_content_chars": min_content_chars,
                    "max_content_chars": max_content_chars,
                    "std_content_chars": round(std_content_chars, 1),
                    "median_content_chars": round(median_content_chars, 1),
                    "p90_content_chars": round(p90_content_chars, 1),
                    "p10_content_chars": round(p10_content_chars, 1),
                    "skew_content_chars": round(skew_content_chars, 1),
                    "iqr_content_chars": round(iqr_content_chars, 1),
                    "cv_content_chars": round(cv_content_chars, 4),
                    "pool_size": len(pool),
                },
            )
        else:
            logger.info(
                "hybrid_history_fallback reason=diversity_or_empty pool=%d",
                len(pool),
                extra={"metric": "hybrid_history_fallback", "reason": "diversity_or_empty"},
            )
            return cls._load_recent_history(db, incoming, user_id, limit=top_k)

        return [m for _, m, _ in selected]

    # ------------------------------------------------------------------
    # History prompt formatting
    # ------------------------------------------------------------------

    @staticmethod
    def _format_relative_time(created_at: datetime | None) -> str:
        if created_at is None:
            return "unknown time"
        now = datetime.now(UTC)
        if created_at.tzinfo is None:
            created_at = created_at.replace(tzinfo=UTC)
        delta = now - created_at
        secs = delta.total_seconds()
        if secs < 60:
            return "just now"
        if secs < 3600:
            return f"{int(secs // 60)}m ago"
        if secs < 86400:
            return f"{int(secs // 3600)}h ago"
        days = int(secs // 86400)
        if days == 1:
            return "yesterday"
        if days < 7:
            return f"{days}d ago"
        if days < 14:
            return "last week"
        return f"{days}d ago"

    @classmethod
    def _build_history_prompt(cls, messages: list[Message]) -> str:
        """Build a compact history prompt with relative times, optional sender and channel labels.

        Respects max_chars. Includes sender_name when present. Includes channel when
        hybrid_history_cross_channel is enabled. Matches unit tests for label formatting.
        """
        if not messages:
            return ""
        lines = ["Recent conversation history (most relevant first):"]
        max_chars = int(getattr(settings, "hybrid_history_prompt_max_chars", 0) or 0)
        line_max = int(getattr(settings, "hybrid_history_line_max_chars", 300) or 300)
        include_subject = bool(getattr(settings, "hybrid_history_include_subject", False))
        include_channel = bool(getattr(settings, "hybrid_history_cross_channel", False))

        total_len = 0
        for msg in messages:
            content = (getattr(msg, "content", "") or "").strip()
            if not content:
                continue
            if len(content) > line_max:
                content = content[: line_max - 3] + "..."
            rel = cls._format_relative_time(getattr(msg, "created_at", None))
            sender = (getattr(msg, "sender_name", None) or "").strip()
            channel = (getattr(msg, "channel", None) or "").strip() if include_channel else ""
            parts = [rel]
            if sender:
                parts.append(sender)
            if channel:
                parts.append(channel)
            label = " | ".join(parts)
            line = f"[{label}] {content}"
            if max_chars and total_len + len(line) + 1 > max_chars:
                # Truncation will be handled below if needed
                break
            lines.append(line)
            total_len += len(line) + 1

        prompt = "\n".join(lines)
        if max_chars and len(prompt) > max_chars:
            original = len(prompt)
            prompt = prompt[:max_chars - 3] + "..."
            logger.info(
                "hybrid_history_prompt_truncated original=%d limit=%d truncation_ratio=%.3f",
                original,
                max_chars,
                original / max_chars if max_chars else 1.0,
                extra={
                    "metric": "hybrid_history_prompt_truncated",
                    "original_length": original,
                    "limit": max_chars,
                    "truncation_ratio": round(original / max_chars, 4) if max_chars else 1.0,
                },
            )
        return prompt

    # ------------------------------------------------------------------
    # Public API (stubs for completeness matching expected interface)
    # ------------------------------------------------------------------

    @classmethod
    def draft_reply(cls, db: Session, incoming: Message, user_id: str) -> dict[str, Any]:
        """Main entry for drafting. Loads hybrid history and builds prompt (LLM call external)."""
        history = cls._load_hybrid_history(db, incoming, user_id)
        prompt = cls._build_history_prompt(history)
        # Placeholder for actual LLM draft; real impl would call model here
        return {
            "history_count": len(history),
            "prompt_preview": prompt[:200],
            "status": "draft_ready",
        }
