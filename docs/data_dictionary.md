# Data Dictionary

This reference documents the data grain, PostgreSQL tables, analytical CSV exports, public result tables, data types, and missing-value conventions for the Procurement Quality and Processing Performance Analysis.

## Data Grain

Every dataset uses one of four analytical grains:

- **Item-level**: One row per purchase order item (`case_id`).
- **Event-level**: One row per recorded event (`(case_id, event_position)`).
- **Item-pair**: One row per window-eligible purchase item and directed adjacent activity transition (`(case_id, pair)`).
- **Item-correction**: One row per affected window-eligible purchase item and positive named correction type (`(case_id, correction_type)`).

## PostgreSQL Database Tables

Twelve tables exist in the `public` schema (`sql/create_tables.sql` through `sql/performance_analysis.sql`). Both raw staging tables (`raw_items` and `raw_events`) intentionally carry no primary-key constraints so raw CSV ingestion remains faithful prior to typing.

| Table | Purpose & Grain | Rows | Primary Key | Foreign Key |
|---|---|---:|---|---|
| `raw_items` | Text staging table for extracted trace attributes (1 row/item) | 251,734 | None | None |
| `raw_events` | Text staging table for extracted events (1 row/event) | 1,595,923 | None | None |
| `items` | Typed purchase attributes, cleaned IDs/spend areas, and workflow mapping (1 row/item) | 251,734 | `case_id` | None |
| `events` | Typed event stream with integer positions and `TIMESTAMPTZ` UTC instants (1 row/event; indexed `(case_id, event_time, event_position)`) | 1,595,923 | `(case_id, event_position)` | `case_id -> items(case_id)` |
| `item_history` | Reconstructed milestones, local `created_month`, path status, ordered path, exclusion reasons, and strict/window flags (1 row/item) | 251,734 | `case_id` | `case_id -> items(case_id)` |
| `activity_dictionary` | Canonical activity mapping and boolean strict-FTR allowance flag (1 row/distinct activity) | 42 | `source_activity` | None |
| `ftr_activity_counts` | Per-item activity event counts, repeat counts, and outside-set counts for strict-eligible items (1 row/item/activity) | 1,063,601 | `(case_id, activity)` | `case_id -> item_history(case_id)` |
| `item_ftr` | Strict FTR summary flags and failure reason per strict-eligible item (1 row/strict-eligible item) | 183,627 | `case_id` | `case_id -> item_history(case_id)` |
| `item_rework` | Open-window correction counts, exclusive correction groups, block-removal flags, and receipt/clearing order flags (1 row/window-eligible item) | 183,443 | `case_id` | `case_id -> item_history(case_id)` |
| `item_corrections` | Normalised positive named correction counts inside the main window (1 row/item/positive correction type) | 27,789 | `(case_id, correction_type)` | `case_id -> item_rework(case_id)` |
| `item_metrics` | Consolidated analytical dataset combining `item_history`, `item_ftr`, `item_rework`, durations, first-clear sensitivity metrics, and correction-invoice timing (1 row/item; 74 columns) | 251,734 | `case_id` | `case_id -> item_history(case_id)` |
| `item_pair_gaps` | Adjacent `[created_at, last_clear]` activity transition counts, usable/excluded seconds, and per-item-per-pair medians (1 row/window item/pair) | 887,303 | `(case_id, pair)` | `case_id -> item_metrics(case_id)` |

## Analytical CSV Exports

Four sorted UTF-8 CSV exports generated from PostgreSQL supply downstream notebooks, scripts, and reporting models without exposing raw XES XML.

### 1. `item_metrics.csv` (`251,734` rows, `74` columns, key: `case_id`)

| Group | Columns | SQL / CSV Type | Description |
|---|---|---|---|
| **Identifiers & Hierarchy** | `case_id`, `document_id`, `item_id` | Text (`string`) | Case key, parent purchasing document, and item number preserving leading zeros |
| **Classification & Source Attributes** | `workflow`, `item_type`, `vendor_id`, `spend_area`, `company`, `source` | Text (`string`) | Assigned workflow (`A`–`D`), item type, standardised vendor/spend labels (`'unknown'` if blank), company, ERP source |
| **Event & Milestone Counts** | `event_count`, `creation_count`, `receipt_count`, `invoice_count`, `clearing_count` | Whole Number (`bigint`) | Full-history event total and occurrences of the 4 milestone activities |
| **Milestone Instants** | `created_at`, `first_gr`, `first_invoice`, `first_clear`, `last_clear` | Timestamp UTC (`timestamptz`) | UTC boundary instants for earliest creation, first receipt, first invoice, first/last clearing |
| **Creation Date Cohort** | `creation_raw_time`, `created_month` | Text / Date (`YYYY-MM-DD`) | Source local timestamp text and truncated creation month in source offset (`DATE`) |
| **Data Quality & Paths** | `missing_activity_count`, `missing_timestamp_count`, `has_timestamp_tie`, `boundary_tie`, `path_status`, `process_path` | Int / Bool / Text | Event quality flags, endpoint boundary-tie indicator, `'complete'`/`'tied'`/`'incomplete'`, and `' -> '` sequence |
| **Eligibility** | `exclusion_reason`, `strict_eligible`, `window_eligible`, `first_clear_window_eligible` | Text / Bool (`NOT NULL`) | First failing strict exclusion rule (blank if eligible) and cohort membership flags |
| **Strict FTR Fields** | `allowed_repeat_n`, `outside_event_n`, `strict_pass`, `ftr_reason` | Int / Bool / Text | Full-history FTR counts and category (`'passes'`, `'outside_set_only'`, `'repetition_only'`, `'both'`); blank if strict-ineligible |
| **Window & Named Correction Counts** | `inside_window_event_n`, `outside_window_event_n`, `change_price_n`, `change_quantity_n`, `cancel_goods_receipt_n`, `cancel_invoice_receipt_n`, `outside_window_correction_n`, `block_removal_n`, `outside_window_block_n`, `window_receipt_n`, `window_invoice_n`, `correction_n`, `type_n` | Whole Number (`bigint`/`integer`) | In-window vs. out-of-window counts, four individual named corrections, block removals, receipts/invoices, sum `correction_n`, distinct positive `type_n`; blank if window-ineligible |
| **Rework, Control & Order Flags** | `has_repeat`, `block_removed`, `correction_free`, `correction_group`, `full_history_repeated_receipt`, `full_history_repeated_invoice`, `full_history_block_removal`, `other_strict_failure_signal`, `invoice_before_gr`, `clear_before_gr`, `clear_before_invoice` | Bool / Text | Repeat/removal/free booleans, exclusive group (`none`, `one_event`, `repeated_single_type`, `multiple_types`), strict-gap failure explanations, and milestone ordering flags |
| **Processing Durations** | `elapsed_days`, `window_days`, `receipt_days`, `invoice_days` | Decimal (`numeric`) | Calendar durations (`seconds / 86400.0`) populated strictly for applicable valid cohorts; blank otherwise |
| **First-Clearing Sensitivity Window** | `first_clear_boundary_tie`, `first_clear_window_days`, `first_clear_change_price_n`, `first_clear_change_quantity_n`, `first_clear_cancel_goods_receipt_n`, `first_clear_cancel_invoice_receipt_n`, `first_clear_block_removal_n` | Bool / Decimal / Int | Recomputed first-clearing endpoint tie flag, duration, and `(created_at, first_clear)` event counts |
| **Correction Timing vs. First Invoice** | `correction_before_invoice_n`, `correction_at_invoice_n`, `correction_after_invoice_n`, `correction_missing_invoice_n` | Whole Number (`bigint`) | Counts of the `correction_n` events occurring before, at, or after `first_invoice`, or when `first_invoice IS NULL` |

### 2. Other Three Analytical Exports

| File | Rows & Cols | Key | Fields & Meanings |
|---|---:|---|---|
| `item_pair_gaps.csv` | 887,303 × 7 | `(case_id, pair)` | `case_id` (Text), `pair` (`Source -> Target` Text), `usable_seconds` (Decimal >=0), `usable_count` (Int >=0), `excluded_seconds` (Decimal >=0), `excluded_count` (Int >=0), `median_days` (Decimal >=0 per item/pair when `usable_count > 0`; blank when `usable_count = 0`). `usable_count + excluded_count > 0`. |
| `item_corrections.csv` | 27,789 × 3 | `(case_id, correction_type)` | `case_id` (Text), `correction_type` (`Change Price`, `Change Quantity`, `Cancel Goods Receipt`, `Cancel Invoice Receipt`), `event_n` (Int > 0 occurrences inside `(created_at, last_clear)`). |
| `activity_summary.csv` | 103 × 11 | `(workflow, activity)` | `workflow`, `activity`, `is_allowed` (bool), `all_event_n`, `all_item_n`, `strict_event_n`, `strict_item_n`, `allowed_repeat_n`, `repeated_item_n`, `outside_event_n`, `outside_item_n`. |

## Public Result Tables (`results/tables/`)

Eleven aggregate CSV tables exist in `results/tables/`. All public tables omit individual purchase, document, item, and unanonymised vendor identifiers.

| File | Rows | Cols | Grain & Identifying Keys | Main Measurement Columns |
|---|---:|---:|---|---|
| `data_quality_summary.csv` | 33 | 4 | One row per extraction check (`metric`) | `expected`, `observed`, `status` (`pass`/`info`) covering source totals, missing/duplicate IDs, timestamp reconciliation, duplicate keys, and missing attributes |
| `ftr_summary.csv` | 58 | 27 | `scope` (`total`/`workflow`/`month`), `workflow`, `created_month` | Coverage counts (`all_item_n`, `recorded_clearing_n`, `clearing_coverage`), `strict_eligible_n`, `window_eligible_n`, `strict_pass_n`, FTR failure reasons, `strict_ftr_rate`, all 8 strict exclusion counts, and window boundary exclusion counts |
| `ftr_comparison.csv` | 58 | 20 | `scope` (`total`/`workflow`/`month`), `workflow`, `created_month` | Common-window strict passes/fails vs. correction-free/affected counts, `common_strict_ftr_rate`, `correction_free_rate`, `rate_difference_pp`, 2×2 cross-tab counts, and strict-failure explanations |
| `rework_summary.csv` | 66 | 21 | `scope` (`total`/`workflow`/`spend_area`/`correction_type`), `workflow`, `spend_area`, `correction_type` | `eligible_n`, `affected_n`, `correction_free_n`, `event_n`, repeat/multiple-type counts and rates, `affected_rate`, `intensity`, invoice-timing counts, `event_share`, `cumulative_event_share`, `pareto_rank` |
| `process_variants.csv` | 5,789 | 13 | `(workflow, path_status, process_path)` | `item_n`, `workflow_item_n`, `complete_item_n`, shares of workflow and complete histories, `window_eligible_n`, `median_days`, `p90_days`, `path_rank`, `chart_group` (`path_1..path_5`/`other`/`tied`/`incomplete`) |
| `processing_time_summary.csv` | 30 | 17 | `(scope, workflow, metric, correction_group)` (`total`, `workflow`, `correction_group`) | `population_n`, `applicable_n`, `valid_n`, `excluded_n`, `inapplicable_n`, `valid_document_n`, `min_days`, `q1_days`, `median_days`, `q3_days`, `iqr_days`, `p90_days`, `max_days` |
| `bottleneck_summary.csv` | 649 | 14 | `(workflow, pair)` | `pair_item_n`, `contributing_item_n`, `excluded_item_n`, `usable_transition_n`, `excluded_transition_n`, `usable_seconds`, `excluded_seconds`, `workflow_usable_seconds`, `median_gap_days`, `p90_gap_days`, `waiting_share`, `waiting_rank` |
| `statistical_comparisons.csv` | 67 | 40 | `(workflow, comparison, scope, spend_area)` | `status`, `gap_method`, workflow/scope/other item counts, Group 1 & 2 counts/quantiles, `gap_days`, `relative_gap_pct`, `affected_share_of_workflow`, price-vs-qty exclusion counts, document-bootstrap metadata & 95% bounds |
| `sensitivity_analysis.csv` | 15 | 29 | `(workflow, scenario)` (`main_window`, `single_ordered_invoice_and_clearing`, `first_clear_window`, `main_window_on_common_items`, `first_clear_on_common_items`) | Population shifts (`retained_from_main_n`, `lost_from_main_n`, `newly_eligible_n`), reclassifications, affected/reference quantiles, `gap_days`, `relative_gap_pct`, `gap_direction`, `direction_changed` |
| `payment_block_analysis.csv` | 81 | 31 | `(workflow, analysis, spend_area, receipt_order, correction_status, correction_group)` | `status`, `gap_method`, `reference_500_status`, scope counts, removal vs. no-removal item/doc/event counts & quantiles, `removal_rate`, `removal_share_of_workflow`, `gap_days`, `relative_gap_pct` |
| `management_review.csv` | 23 | 42 | One row per selected finding (`issue_id`) | Dimensions, `selection_reason`, `brief_role`, `owner`, `next_check`, `reference_group`, main counts/rates/medians/P90s/gaps, supporting alternative-window counts/gaps/directions, and `timing_status` |

**Aggregation Warning**: Tables containing a `scope`, `analysis`, or `workflow` column stack distinct rollup levels (such as `scope = 'total'`, `scope = 'workflow'`, and `scope = 'month'` or `spend_area`) in one file. Always filter to a single `scope` (or `analysis`) before summing rows; never add constituent slices together with summary total rows.

## Data Types and Missing Values

- **Text identifiers**: Identifiers (`case_id`, `document_id`, `item_id`, `vendor_id`) are stored as PostgreSQL `TEXT` and CSV strings without numeric casting, preserving leading zeros.
- **Integer counts**: Record counts (`bigint`/`integer`) serialize without decimal places in SQL and CSV (`Int64` in pandas).
- **Boolean indicators**: Stored as SQL `BOOLEAN` (`TRUE`/`FALSE`) and exported by PostgreSQL `\copy` as `"t"` and `"f"`. Empty values represent SQL `NULL` (nullable outside eligible cohorts).
- **Timestamps and Dates**: SQL `events.event_time` and milestone instants use `TIMESTAMPTZ` in `'UTC'` (`+00` ISO-8601 in CSV). `creation_raw_time` stays text preserving the original local offset, from which `created_month` (`DATE`, `YYYY-MM-DD`) is derived.
- **Decimal numbers**: Ratios, shares, elapsed seconds, quantiles, medians, and gaps use floating/numeric precision with `extra_float_digits = 3` at export (no pre-display rounding in stored CSVs).
- **Unavailable vs. Zero**: Unavailable metrics (ineligible durations, Workflow `D` FTR, one-sided/unknown spend-area comparisons, zero-usable pair medians) remain SQL `NULL` / CSV blank `""`, never replaced with `0`.
- **Unattributed spend areas**: Missing raw `spend_area_text` (`3,289` items) maps to `'unknown'`; source text `'Spend Area Unidentified'` is preserved verbatim. Both labels remain counted in coverage totals and excluded from peer and comparable spend-area comparisons.
