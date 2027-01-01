"""SELPH Twin Engine — hybrid short-term memory (ADR-002).

Restored production implementation of hybrid history retrieval with
full observability metrics including geometric mean, harmonic mean,
mode, selection ratio, avg recency score, and configured score weights.
"""
from __future__ import annotations

import logging
import re
import statistics
from datetime import datetime, UTC
from typing import Any

from app.config import settings
from app.models.message import Message

logger = logging.getLogger(__name__)

_STOPWORDS = frozenset(
    "a an the is are was were be been being have has had do does did will would shall should "
    "can could may might must of in on at to for with by from as into about against between "
    "through during before after above below and or but if then else this that these those "
    "it its i me my we our you your he she they them their what which who whom how when where why".split()
)


class TwinEngineService:
    """Core twin engine service (hybrid history methods restored and enhanced)."""

    @staticmethod
    def _tokenize(text: str) -> set[str]:
        tokens = re.findall(r"\b[a-zA-Z0-9]+\b", text.lower())
        return {t for t in tokens if t not in _STOPWORDS and len(t) > 2}

    @staticmethod
    def _score_history_message(msg: Message, incoming: str, rank: int, pool_size: int) -> tuple[float, float]:
        """Hybrid score and pure recency component. Returns (hybrid_score, recency)."""
        overlap_weight = getattr(settings, "hybrid_history_overlap_weight", 0.6)
        recency_weight = getattr(settings, "hybrid_history_recency_weight", 0.4)

        incoming_tokens = TwinEngineService._tokenize(incoming)
        msg_tokens = TwinEngineService._tokenize(getattr(msg, "content", "") or "")
        if incoming_tokens and msg_tokens:
            inter = len(incoming_tokens & msg_tokens)
            union = len(incoming_tokens | msg_tokens)
            overlap = inter / union if union else 0.0
        else:
            overlap = 0.0

        use_time = getattr(settings, "hybrid_history_use_time_based_recency", False)
        if use_time and getattr(msg, "created_at", None):
            half_life = getattr(settings, "hybrid_history_recency_half_life_days", 7.0)
            age_days = (datetime.now(UTC) - msg.created_at).total_seconds() / 86400.0
            recency = 0.5 ** (age_days / half_life) if half_life > 0 else 1.0
        else:
            recency = 1.0 - (rank / max(pool_size, 1)) * 0.8

        hybrid = overlap_weight * overlap + recency_weight * recency
        return hybrid, recency

    @staticmethod
    def _jaccard(a: str, b: str) -> float:
        ta, tb = TwinEngineService._tokenize(a), TwinEngineService._tokenize(b)
        if not ta or not tb:
            return 0.0
        return len(ta & tb) / len(ta | tb)

    @staticmethod
    def _excess_kurtosis(vals: list[float]) -> float:
        """Compute excess kurtosis (Fisher's). Returns 0.0 for n < 4 or zero variance."""
        n = len(vals)
        if n < 4:
            return 0.0
        mean = statistics.mean(vals)
        # Sample second and fourth central moments
        m2 = sum((x - mean) ** 2 for x in vals) / n
        if m2 <= 0:
            return 0.0
        m4 = sum((x - mean) ** 4 for x in vals) / n
        return (m4 / (m2 ** 2)) - 3.0

    @staticmethod
    def _safe_mode(vals: list[float]) -> float:
        """Return the mode (most common value) or 0.0 if multimodal or empty."""
        if not vals:
            return 0.0
        try:
            return float(statistics.mode(vals))
        except statistics.StatisticsError:
            return 0.0

    @staticmethod
    def _compute_selection_metrics(selected: list[Message]) -> dict[str, float]:
        """Compute robust statistics over the selected history set."""
        if not selected:
            return {}

        now = datetime.now(UTC)
        ages = []
        lengths = []
        for m in selected:
            content = getattr(m, "content", "") or ""
            lengths.append(float(len(content)))
            created = getattr(m, "created_at", None)
            if created:
                ages.append((now - created).total_seconds() / 86400.0)
            else:
                ages.append(0.0)

        def safe_stats(vals: list[float]) -> dict[str, float]:
            if not vals:
                return {}
            n = len(vals)
            sorted_v = sorted(vals)
            mean = statistics.mean(vals)
            median = statistics.median(vals)
            std = statistics.stdev(vals) if n > 1 else 0.0
            try:
                qs = statistics.quantiles(sorted_v, n=4)
                q1, q3 = qs[0], qs[2]
            except statistics.StatisticsError:
                q1 = sorted_v[0]
                q3 = sorted_v[-1]
            iqr = q3 - q1
            mad = statistics.median([abs(v - median) for v in vals])
            cv = (std / mean) if mean > 0 else 0.0
            p10 = sorted_v[max(0, int(0.1 * (n - 1)))]
            p90 = sorted_v[min(n - 1, int(0.9 * (n - 1)))]
            idr = p90 - p10
            rng = max(vals) - min(vals)
            skew = ((mean - median) / std) if std > 0 else 0.0
            kurt = TwinEngineService._excess_kurtosis(vals)
            # Geometric mean for positive values (multiplicative central tendency)
            try:
                positive = [v for v in vals if v > 0]
                geom = statistics.geometric_mean(positive) if positive else 0.0
            except (statistics.StatisticsError, ValueError):
                geom = 0.0
            # Harmonic mean for positive values (rate-oriented central tendency)
            try:
                positive_h = [v for v in vals if v > 0]
                harm = statistics.harmonic_mean(positive_h) if positive_h else 0.0
            except (statistics.StatisticsError, ValueError):
                harm = 0.0
            # Mode (most common value)
            mode_val = TwinEngineService._safe_mode(vals)
            return {
                "mean": round(mean, 4),
                "median": round(median, 4),
                "std": round(std, 4),
                "iqr": round(iqr, 4),
                "mad": round(mad, 4),
                "cv": round(cv, 4),
                "p10": round(p10, 4),
                "p90": round(p90, 4),
                "idr": round(idr, 4),
                "range": round(rng, 4),
                "skew": round(skew, 4),
                "kurtosis": round(kurt, 4),
                "geom": round(geom, 4),
                "harmonic": round(harm, 4),
                "mode": round(mode_val, 4),
                "min": round(min(vals), 4),
                "max": round(max(vals), 4),
            }

        age_stats = safe_stats(ages)
        len_stats = safe_stats(lengths)

        metrics: dict[str, float] = {}
        for k, v in age_stats.items():
            metrics[f"{k}_age_days"] = v
        for k, v in len_stats.items():
            metrics[f"{k}_content_chars"] = v
        # Alias for existing test expectations
        if "mean_content_chars" in metrics:
            metrics["avg_content_chars"] = metrics["mean_content_chars"]
        return metrics

    @staticmethod
    def _load_hybrid_history(db: Any, incoming_msg: Message, user_id: str) -> list[Message]:
        """Load top-K hybrid-scored history messages with full observability."""
        pool_size = getattr(settings, "hybrid_history_pool_size", 20)
        top_k = getattr(settings, "hybrid_history_top_k", 5)
        min_score = getattr(settings, "hybrid_history_min_score", 0.0)
        diversity = getattr(settings, "hybrid_history_diversity_threshold", 0.0)

        query = (
            db.query(Message)
            .filter(Message.user_id == user_id, Message.id != incoming_msg.id)
            .order_by(Message.created_at.desc())
            .limit(pool_size)
        )
        pool = query.all()

        if not pool:
            return TwinEngineService._load_recent_history(db, incoming_msg, user_id)

        incoming_text = getattr(incoming_msg, "content", "") or ""
        scored = []  # (hybrid_score, recency, msg)
        for rank, msg in enumerate(pool):
            hybrid, recency = TwinEngineService._score_history_message(msg, incoming_text, rank, len(pool))
            scored.append((hybrid, recency, msg))

        scored.sort(key=lambda x: x[0], reverse=True)

        qualified = [(s, r, m) for s, r, m in scored if s >= min_score]
        if not qualified:
            logger.info(
                "hybrid_history_fallback",
                extra={"reason": "min_score", "min_score": min_score, "pool_size": len(pool)},
            )
            return TwinEngineService._load_recent_history(db, incoming_msg, user_id)

        selected: list[Message] = []
        selected_recencies: list[float] = []
        skipped = 0
        for score, recency, msg in qualified:
            if len(selected) >= top_k:
                break
            content = getattr(msg, "content", "") or ""
            too_similar = False
            if diversity > 0:
                for prev in selected:
                    if TwinEngineService._jaccard(content, getattr(prev, "content", "") or "") >= diversity:
                        too_similar = True
                        skipped += 1
                        break
            if not too_similar:
                selected.append(msg)
                selected_recencies.append(recency)

        if skipped:
            logger.info(
                "hybrid_history_diversity_skipped",
                extra={"diversity_skipped_count": skipped, "threshold": diversity},
            )

        metrics = TwinEngineService._compute_selection_metrics(selected)
        avg_score = statistics.mean([s for s, _, _ in scored[: len(selected)]]) if selected else 0.0
        metrics["avg_score"] = round(avg_score, 4)
        metrics["selected_count"] = float(len(selected))
        metrics["pool_size"] = float(len(pool))
        metrics["selection_ratio"] = round(len(selected) / len(pool), 4) if pool else 0.0
        metrics["avg_recency_score"] = round(statistics.mean(selected_recencies), 4) if selected_recencies else 0.0
        metrics["recency_weight"] = round(getattr(settings, "hybrid_history_recency_weight", 0.4), 4)
        metrics["overlap_weight"] = round(getattr(settings, "hybrid_history_overlap_weight", 0.6), 4)

        logger.info("hybrid_history_selection", extra=metrics)

        return selected

    @staticmethod
    def _load_recent_history(db: Any, incoming_msg: Message, user_id: str) -> list[Message]:
        top_k = getattr(settings, "hybrid_history_top_k", 5)
        return (
            db.query(Message)
            .filter(Message.user_id == user_id, Message.id != incoming_msg.id)
            .order_by(Message.created_at.desc())
            .limit(top_k)
            .all()
        )

    @staticmethod
    def _format_relative_time(dt: datetime | None) -> str:
        if not dt:
            return "unknown time"
        delta = datetime.now(UTC) - dt
        secs = delta.total_seconds()
        if secs < 60:
            return "just now"
        if secs < 3600:
            return f"{int(secs // 60)}m ago"
        if secs < 86400:
            return f"{int(secs // 3600)}h ago"
        if secs < 172800:
            return "yesterday"
        if secs < 604800:
            return f"{int(secs // 86400)}d ago"
        return "last week"

    @staticmethod
    def _build_history_prompt(msgs: list[Message]) -> str:
        lines = ["Recent conversation history (most relevant first):"]
        for m in msgs:
            rel = TwinEngineService._format_relative_time(getattr(m, "created_at", None))
            content = (getattr(m, "content", "") or "")[:500]
            lines.append(f"[{rel}] {content}")
        prompt = "\n".join(lines)
        max_chars = getattr(settings, "hybrid_history_prompt_max_chars", 2000)
        if len(prompt) > max_chars:
            prompt = prompt[:max_chars] + "\n[... truncated for context limit]"
            logger.info("hybrid_history_prompt_truncated", extra={"max_chars": max_chars})
        return prompt
