# ADR-002: Hybrid Memory Retrieval Strategy

**Status:** Accepted  
**Date:** 2026-04 (original); updated 2026-12-28 with geometric mean metrics  

## Context

Short-term conversation history for the digital twin must balance relevance (token overlap with the incoming message) and recency. Pure recency misses important earlier context; pure semantic search is overkill for the short-term window.

## Decision

Use a hybrid score (configurable weights on recency + Jaccard-like token overlap after stopword filtering). Select top-K from a recent pool, with optional min-score threshold (fallback to pure recency) and diversity filter (skip near-duplicates via Jaccard).

## Observability

On every selection the engine emits a structured `hybrid_history_selection` log metric containing:

- `selected_count`, `pool_size`, `avg_score`
- For both ages (days) and content lengths (chars): mean, median, std, IQR, MAD, CV, p10, p90, idr (p90 - p10), skew, kurtosis (excess), **geom** (geometric mean), min, max, range (max - min)

The geometric mean metrics (added 2026-12-28) provide a multiplicative central tendency for positive values (ages and lengths), less sensitive to extreme outliers than the arithmetic mean and complementary to the median. Computed via `statistics.geometric_mean` on positive values only; returns 0.0 if none positive. This helps operators understand typical scale when distributions are log-like.

## Consequences

- Zero new dependencies (uses only the stdlib `statistics` module).
- Metrics are emitted via standard logging `extra` so they can be scraped by any log aggregator.
- Future work: persist to Prometheus, surface in the operator dashboard, and tune weights from production data.

## Follow-ups

- Consider embedding-based overlap once a lightweight local model is available.
- Persist geometric mean alongside other distribution metrics for longitudinal monitoring of history diversity.
