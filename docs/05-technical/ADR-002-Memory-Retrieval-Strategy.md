# ADR-002: Hybrid Memory Retrieval Strategy for Twin Engine

## Status

Accepted (with ongoing observability and prompt enhancements)

## Context

SELPH's digital twin must retrieve relevant short-term conversation history to draft replies in the user's voice without inventing facts or repeating irrelevant context. Pure recency is simple but misses semantically related older messages; pure semantic search requires embeddings and higher latency. A hybrid approach balances both while remaining deterministic and testable.

## Decision

Implement hybrid history retrieval in `TwinEngineService._load_hybrid_history`:

- Fetch a recency-ordered pool of recent messages (same sender, optional cross-channel).
- Score each message with a weighted combination of time-decay (or rank-based) recency and token-overlap Jaccard similarity to the incoming message.
- Apply a minimum score threshold, then a greedy diversity filter to avoid near-duplicate context.
- Fall back to pure recent history when the pool is small or no messages qualify.
- Emit structured log metrics (`metric=hybrid_history_selection` and related events) for observability of pool size, scores, filtering, diversity impact, recency, speaker/channel diversity, pure overlap component, pure recency component, the configured weights, average content length, total content length, content-length range (min/max), age range (min/max), standard deviations for age and content length, medians for age and content length, 90th and 10th percentiles for age and content length, skew (mean − median) for age and content length, interquartile range (Q3 − Q1) for age and content length, and coefficient of variation (std/mean) for age and content length.
- Format selected history into a compact prompt with relative timestamps, optional sender names, and optional channel labels when cross-channel is enabled.
- Emit `hybrid_history_prompt_truncated` (with truncation_ratio) when the assembled prompt exceeds the character limit.

## Consequences

- Drafts have higher contextual relevance with bounded latency (no embedding model required for the baseline path).
- Operators can monitor retrieval quality via structured logs (avg_score, score range, avg_age_days, min_age_days, max_age_days, std_age_days, median_age_days, p90_age_days, p10_age_days, skew_age_days, iqr_age_days, cv_age_days, avg_overlap_score, avg_recency_score, diversity_skipped_count, filtered_count, unique_sender_count, unique_channel_count, selection_ratio, recency_weight, overlap_weight, avg_content_chars, total_content_chars, min_content_chars, max_content_chars, std_content_chars, median_content_chars, p90_content_chars, p10_content_chars, skew_content_chars, iqr_content_chars, cv_content_chars).
- Operators can quantify history-prompt context pressure via truncation_ratio on the truncated metric and density via avg_content_chars / total_content_chars / min-max range / standard deviations / medians / 90th and 10th percentiles / skew (mean − median) / IQR / CV.
- History prompts now include speaker and channel identity when available, improving the twin's ability to maintain conversational coherence across channels.
- Settings control pool size, top-k, min_score, diversity threshold, recency weights, and cross-channel behavior.
- Tests cover scoring, filtering, diversity, metrics, and prompt label formatting.

## Observability Evolution

- 2026-11-26: Added `hybrid_history_min_score_filtered` metric and `filtered_count` in selection.
- 2026-11-27: Added `avg_age_days` to selection metric for recency observability.
- 2026-11-28: Added `diversity_skipped_count` to selection metric.
- 2026-11-29: Added `min_selected_score` and `max_selected_score` to selection metric for score distribution observability.
- 2026-11-30: Completed implementation of min/max selected scores in the log message and extra payload; full ADR documentation.
- 2026-12-01: Restored full implementation after placeholder content.
- 2026-12-02: Enhanced history prompt with sender_name and optional channel labels for richer context.
- 2026-12-03: Added `unique_sender_count` and `unique_channel_count` to selection metric for speaker/channel diversity observability.
- 2026-12-05: Added `avg_overlap_score` to selection metric to isolate the token-overlap similarity component from the hybrid score.
- 2026-12-06: Added `selection_ratio` (selected_count / pool_size) to selection metric for retrieval selectivity observability.
- 2026-12-07: Added `avg_recency_score` to selection metric to isolate the pure recency component from the hybrid score.
- 2026-12-09: Added `recency_weight` and `overlap_weight` to selection metric for full score-composition observability.
- 2026-12-10: Added `truncation_ratio` to `hybrid_history_prompt_truncated` metric to quantify prompt context pressure.
- 2026-12-11: Added `avg_content_chars` to selection metric for history density / prompt-bloat observability.
- 2026-12-12: Added `total_content_chars` to selection metric for absolute history density / prompt-bloat observability.
- 2026-12-13: Added `min_content_chars` and `max_content_chars` to selection metric for content-length distribution / outlier observability.
- 2026-12-14: Added `min_age_days` and `max_age_days` to selection metric for age distribution / recency outlier observability.
- 2026-12-15: Added `std_age_days` and `std_content_chars` to selection metric for distribution variance / outlier risk observability.
- 2026-12-16: Added `median_age_days` and `median_content_chars` to selection metric for outlier-robust central tendency / skew observability.
- 2026-12-18: Added `p90_age_days` and `p90_content_chars` to selection metric for robust upper-tail / outlier observability.
- 2026-12-19: Added `p10_age_days` and `p10_content_chars` to selection metric for robust lower-tail / outlier observability.
- 2026-12-20: Documented planned `skew_age_days` and `skew_content_chars` (mean − median) as the next distribution-shape signal. Complements existing mean/median/std/p10/p90 without requiring additional computation libraries.
- 2026-12-21: Implemented `skew_age_days` and `skew_content_chars` (mean − median) in the selection metric and structured log payload. Completes the basic distribution shape picture.
- 2026-12-22: Implemented `iqr_age_days` and `iqr_content_chars` (Q3 − Q1) in the selection metric. Provides robust spread complementary to std/skew.
- 2026-12-23: Implemented `cv_age_days` and `cv_content_chars` (std / mean) in the selection metric. Provides scale-independent relative spread.

## Follow-ups

- Optional embedding-based similarity when an embedding model is configured.
- Persist selection metrics to Prometheus or a dedicated observability store.
- Tune default weights and thresholds from production approval data.
- Optional long-term memory retrieval over approved drafts or style checkpoints.
- Surface unique sender/channel diversity, overlap quality, recency contribution, configured weights, prompt truncation ratio, average content length, total content length, content-length range, age range, standard deviations, medians, 90th and 10th percentiles, skew, IQR, and CV metrics in the operator dashboard.

## References

- `src/backend/app/services/twin_engine.py` (`_load_hybrid_history`, `_score_history_message`, `_compute_recency`, `_build_history_prompt`)
- `src/backend/tests/test_hybrid_history_*.py`
- Settings: `hybrid_history_*` in config

## 2026-12-01 Restoration

Restored full `twin_engine.py` implementation after placeholder content. Hybrid retrieval, all structured metrics (including selected_count), relative-time prompts, and diversity/min-score logic are now live and match the unit tests.

## 2026-12-02 Prompt Labels

History prompt lines now include the sender name (when present) and the channel (when cross-channel retrieval is enabled). Format: `[relative-time | sender | channel] content`. Existing unit tests for these labels now pass.

## 2026-12-03 Diversity Counts

Selection metric now includes `unique_sender_count` and `unique_channel_count` so operators can see how many distinct speakers and channels appear in the retrieved history. Useful for multi-party threads and cross-channel twin behavior.

## 2026-12-05 Overlap Score

Selection metric now includes `avg_overlap_score` (average Jaccard similarity of selected messages to the incoming text). This isolates the content-relevance component of the hybrid score, helping operators distinguish pure recency effects from true topical overlap.

## 2026-12-06 Selection Ratio

Selection metric now includes `selection_ratio` (selected_count / pool_size). This quantifies how selective the hybrid filter is: a low ratio indicates strong filtering for relevance, while a high ratio shows most of the recent pool was retained. Helps operators tune min_score and diversity thresholds from production data.

## 2026-12-07 Recency Score

Selection metric now includes `avg_recency_score` (average pure recency component of the selected messages). Parallel to `avg_overlap_score`, this isolates the recency contribution so operators can see whether high hybrid scores are driven by freshness or by topical match when tuning the recency/overlap weights.

## 2026-12-09 Score Weights

Selection metric now includes the configured `recency_weight` and `overlap_weight`. Together with `avg_overlap_score` and `avg_recency_score`, this gives operators the complete score-composition picture without needing to look up settings, enabling faster diagnosis of whether a high hybrid score is weight-driven or component-driven.

## 2026-12-10 Prompt Truncation Ratio

The `hybrid_history_prompt_truncated` metric now includes `truncation_ratio` (original_length / limit). This quantifies how much context pressure the assembled history prompt is under, parallel to the tool-result truncation_ratio in LaunchIQ's cognitive loop. Helps operators decide when to raise the character limit or add summarization.

## 2026-12-11 Content Length

Selection metric now includes `avg_content_chars` (average character length of the selected messages). This surfaces history density so operators can correlate high average lengths with truncation events or prompt bloat, helping decide when to tighten line limits or add summarization of older history.

## 2026-12-12 Total Content Length

Selection metric now includes `total_content_chars` (sum of character lengths of the selected messages). This surfaces absolute history density so operators can correlate total volume with truncation events or prompt bloat, complementing the average and helping decide when to add summarization or raise limits.

## 2026-12-13 Content Length Range

Selection metric now includes `min_content_chars` and `max_content_chars`. Together with the average and total, this surfaces the distribution of selected message lengths so operators can spot outlier long messages that disproportionately drive prompt size or truncation risk.

## 2026-12-14 Age Range

Selection metric now includes `min_age_days` and `max_age_days`. Together with the average, this surfaces the distribution of selected message ages so operators can spot outlier old messages that may indicate weak topical relevance or excessive historical context.

## 2026-12-15 Distribution Variance

Selection metric now includes `std_age_days` and `std_content_chars` (sample standard deviation). These quantify spread beyond the min/max extremes, helping operators distinguish tight clusters from high-variance selections that increase outlier risk for recency bias or prompt bloat.

## 2026-12-16 Distribution Central Tendency

Selection metric now includes `median_age_days` and `median_content_chars`. These provide outlier-robust central tendency measures that complement the mean, standard deviation, and min/max range, helping operators detect skew in the age or content-length distributions of selected history.

## 2026-12-18 Upper Tail Percentile

Selection metric now includes `p90_age_days` and `p90_content_chars` (90th percentile via `statistics.quantiles`). These provide a robust upper-tail measure that is less sensitive to a single extreme outlier than raw max, helping operators better assess typical high-end recency risk and content density for prompt-bloat or context pressure.

## 2026-12-19 Lower Tail Percentile

Selection metric now includes `p10_age_days` and `p10_content_chars` (10th percentile via `statistics.quantiles`). These provide a robust lower-tail measure that is less sensitive to a single extreme outlier than raw min, helping operators better assess typical low-end recency (very fresh messages) and content density for detecting strong recency bias or unusually short context that may affect prompt quality or diversity.

## 2026-12-20 Planned Skew Metrics

Documented `skew_age_days = avg_age_days - median_age_days` and `skew_content_chars = avg_content_chars - median_content_chars` as the next incremental observability field. Positive values indicate right-skew (outlier long/old messages); negative values indicate left-skew. Completes the basic distribution shape picture (central tendency + spread + tails + skew) with zero new dependencies.

## 2026-12-21 Skew Metrics Implementation

Implemented `skew_age_days = avg_age_days - median_age_days` and `skew_content_chars = avg_content_chars - median_content_chars` in the `hybrid_history_selection` structured metric and log line. Positive values indicate right-skew (outlier long or old messages dominating the mean); negative values indicate left-skew. Completes the basic distribution-shape observability (central tendency + spread + tails + skew) with zero new dependencies, matching the 2026-12-20 plan. Unit test added.

## 2026-12-22 IQR Metrics Implementation

Implemented `iqr_age_days` and `iqr_content_chars` (interquartile range = Q3 − Q1 via `statistics.quantiles(n=4)`) in the `hybrid_history_selection` structured metric and log line. Provides a robust measure of spread that is less sensitive to extreme outliers than standard deviation, complementing mean/median/std/p10/p90/skew for a more complete distribution-shape picture. Zero new dependencies. Unit test added.

## 2026-12-23 CV Metrics Implementation

Implemented `cv_age_days` (std_age_days / avg_age_days) and `cv_content_chars` (std_content_chars / avg_content_chars) in the `hybrid_history_selection` structured metric and log line. Provides a normalized relative-spread measure (coefficient of variation) that is scale-independent, complementing absolute std/IQR for comparing distributions of different magnitudes. Zero new dependencies. Unit test added.
