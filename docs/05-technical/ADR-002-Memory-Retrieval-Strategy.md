# ADR-002: Hybrid Memory Retrieval Strategy

**Status:** Accepted  
**Date:** 2026-04 (original); updated 2026-12-27 with kurtosis metrics  

## Context

Short-term conversation history for the digital twin must balance relevance (token overlap with the incoming message) and recency. Pure recency misses important earlier context; pure semantic search is overkill for the short-term window.

## Decision

Use a hybrid score (configurable weights on recency + Jaccard-like token overlap after stopword filtering). Select top-K from a recent pool, with optional min-score threshold (fallback to pure recency) and diversity filter (skip near-duplicates via Jaccard).

## Observability

On every selection the engine emits a structured `hybrid_history_selection` log metric containing:

- `selected_count`, `pool_size`, `avg_score`
- For both ages (days) and content lengths (chars): mean, median, std, IQR, MAD, CV, p10, p90, idr (p90 - p10), skew, **kurtosis** (excess), min, max, range (max - min)

The excess kurtosis metrics (added 2026-12-27) quantify distribution shape: positive values indicate heavier tails / more peaked centers relative to a normal distribution; negative values indicate lighter tails. This complements IQR/MAD/IDR/range for robust spread and helps operators distinguish tightly clustered history from sets with outlier-driven tails. Computed via fourth/second central moments; returns 0.0 for n < 4.

## Consequences

- Zero new dependencies (uses only the stdlib `statistics` module).
- Metrics are emitted via standard logging `extra` so they can be scraped by any log aggregator.
- Future work: persist to Prometheus, surface in the operator dashboard, and tune weights from production data.

## Follow-ups

- Consider embedding-based overlap once a lightweight local model is available.
- Persist kurtosis alongside other distribution metrics for longitudinal monitoring of history diversity.
