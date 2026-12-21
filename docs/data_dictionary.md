# Data Dictionary

## Data grain

Project data sits at four analytical levels: item (`case_id`), event (`case_id, event_position`), item-pair (`case_id, pair`), and item-correction (`case_id, correction_type`), supported by activity dictionaries and public aggregate CSVs.

## PostgreSQL database tables

Twelve tables sit in `public` (`sql/create_tables.sql` to `sql/performance_analysis.sql`). Both raw staging tables omit key constraints so CSV loading keeps exact source text.

| Table | Purpose | Rows | Primary Key | Foreign Key |
|---|---|---:|---|---|
| `raw_items` | Text staging for trace fields | 251,734 | None | None |
| `raw_events` | Text staging for event fields | 1,595,923 | None | None |
| `items` | Typed attributes and workflows | 251,734 | `case_id` | None |
| `events` | UTC `TIMESTAMPTZ` events; ordered index | 1,595,923 | `(case_id, event_position)` | `case_id -> items(case_id)` |
| `item_history` | Milestones, local month, exclusions, path | 251,734 | `case_id` | `case_id -> items(case_id)` |
| `activity_dictionary` | Source labels and FTR allowance flag | 42 | `source_activity` | None |
| `ftr_activity_counts` | Per-item activity counts (strict items) | 1,063,601 | `(case_id, activity)` | `case_id -> item_history(case_id)` |
| `item_ftr` | Full-history strict FTR outcomes | 183,627 | `case_id` | `case_id -> item_history(case_id)` |
| `item_rework` | Open-window rework and control counts | 183,443 | `case_id` | `case_id -> item_history(case_id)` |
| `item_corrections` | Positive in-window counts by type | 27,789 | `(case_id, correction_type)` | `case_id -> item_rework(case_id)` |
| `item_metrics` | Consolidated item metrics (74 columns) | 251,734 | `case_id` | `case_id -> item_history(case_id)` |
| `item_pair_gaps` | Closed-window pair counts and gap medians | 887,303 | `(case_id, pair)` | `case_id -> item_metrics(case_id)` |

## Analytical CSV exports

Four UTF-8 CSV exports feed the notebook and Python modules.

### `item_metrics.csv` (251,734 rows, 74 columns, key: `case_id`)

In PostgreSQL, only `case_id`, `strict_eligible`, `window_eligible`, and `first_clear_window_eligible` are `NOT NULL`. All other fields stay nullable when missing, inapplicable, or outside an eligible window.

| Group | Columns | PostgreSQL Type | Meaning |
|---|---|---|---|
| Identifiers | `case_id`, `document_id`, `item_id` | `TEXT` | Case ID (`NOT NULL`), PO document, and item ID preserving leading zeros |
| Attributes | `workflow`, `item_type`, `vendor_id`, `spend_area`, `company`, `source` | `TEXT` | Workflow (`A`–`D`), item type, standardised vendor/spend area (`unknown` if blank), company, source |
| Milestone counts | `event_count`, `creation_count`, `receipt_count`, `invoice_count`, `clearing_count` | `BIGINT` | Total events and milestone activity counts |
| Milestone instants | `created_at`, `first_gr`, `first_invoice`, `first_clear`, `last_clear` | `TIMESTAMPTZ` | Earliest creation, receipt, invoice, and first/last clearing times (UTC) |
| Creation month | `creation_raw_time`, `created_month` | `TEXT` / `DATE` | Raw creation offset string and local month (`YYYY-MM-DD`) |
| Path and ties | `missing_activity_count`, `missing_timestamp_count`, `has_timestamp_tie`, `boundary_tie`, `path_status`, `process_path` | `BIGINT` / `BOOLEAN` / `TEXT` | Missing checks, tie flags, `complete`/`tied`/`incomplete`, and ` -> ` path |
| Eligibility | `exclusion_reason`, `strict_eligible`, `window_eligible`, `first_clear_window_eligible` | `TEXT` / `BOOLEAN` (`NOT NULL`) | First strict exclusion (nullable) and required population flags |
| Strict FTR | `allowed_repeat_n`, `outside_event_n`, `strict_pass`, `ftr_reason` | `BIGINT` / `BOOLEAN` / `TEXT` | Full-history repeat/outside counts and strict outcome |
| Window counts | `inside_window_event_n`, `outside_window_event_n`, `change_price_n`, `change_quantity_n`, `cancel_goods_receipt_n`, `cancel_invoice_receipt_n`, `outside_window_correction_n`, `block_removal_n`, `outside_window_block_n`, `window_receipt_n`, `window_invoice_n`, `correction_n`, `type_n` | `BIGINT` (`type_n` is `INTEGER`) | Open-window event counts, individual changes, removals, and totals |
| Flags and sequence | `has_repeat`, `block_removed`, `correction_free`, `correction_group`, `full_history_repeated_receipt`, `full_history_repeated_invoice`, `full_history_block_removal`, `other_strict_failure_signal`, `invoice_before_gr`, `clear_before_gr`, `clear_before_invoice` | `BOOLEAN` / `TEXT` | Repeat/removal flags, exclusive group, strict drivers, milestone order |
| Durations | `elapsed_days`, `window_days`, `receipt_days`, `invoice_days` | `NUMERIC` | Valid calendar durations (`NULL` when inapplicable or invalid) |
| First clearing | `first_clear_boundary_tie`, `first_clear_window_days`, `first_clear_change_price_n`, `first_clear_change_quantity_n`, `first_clear_cancel_goods_receipt_n`, `first_clear_cancel_invoice_receipt_n`, `first_clear_block_removal_n` | `BOOLEAN` / `NUMERIC` / `BIGINT` | Alternative-window boundary flag, duration, and `(created_at, first_clear)` counts |
| Invoice timing | `correction_before_invoice_n`, `correction_at_invoice_n`, `correction_after_invoice_n`, `correction_missing_invoice_n` | `BIGINT` | Window correction counts relative to `first_invoice` |

### Other three analytical exports

| File | Size | Key | Fields and PostgreSQL Types |
|---|---:|---|---|
| `item_pair_gaps.csv` | 887,303 × 7 | `(case_id, pair)` | `case_id`, `pair` (`TEXT`); `usable_seconds`, `excluded_seconds` (`NUMERIC`); `usable_count`, `excluded_count` (`BIGINT`); `median_days` (`DOUBLE PRECISION`, blank if `usable_count = 0`) |
| `item_corrections.csv` | 27,789 × 3 | `(case_id, correction_type)` | `case_id`, `correction_type` (`TEXT`); `event_n` (`BIGINT`) |
| `activity_summary.csv` | 103 × 11 | `(workflow, activity)` | `workflow`, `activity` (`TEXT`); `is_allowed` (`BOOLEAN`); `all_event_n`, `all_item_n`, `strict_event_n`, `strict_item_n`, `allowed_repeat_n`, `repeated_item_n`, `outside_event_n`, `outside_item_n` (`BIGINT`) |

## Public result tables (`results/tables/`)

Eleven summary CSVs exist in `results/tables/` without individual purchase, document, item, or raw vendor identifiers.

| File | Rows | Cols | Key Dimensions | Summary Content |
|---|---:|---:|---|---|
| `data_quality_summary.csv` | 33 | 4 | `metric` | Extraction expected/observed checks |
| `ftr_summary.csv` | 58 | 27 | `scope`, `workflow`, `created_month` | Coverage, eligibility, FTR, exclusions, ties |
| `ftr_comparison.csv` | 58 | 20 | `scope`, `workflow`, `created_month` | Common FTR vs. correction-free, 2×2 counts, drivers |
| `rework_summary.csv` | 66 | 21 | `scope`, `workflow`, `spend_area`, `correction_type` | Rework reach, intensity, repeats, invoice timing, Pareto |
| `process_variants.csv` | 5,789 | 13 | `workflow`, `path_status`, `process_path` | Path counts, shares, median/P90 days, rank |
| `processing_time_summary.csv` | 30 | 17 | `scope`, `workflow`, `metric`, `correction_group` | Counts and duration quartiles / P90 |
| `bottleneck_summary.csv` | 649 | 14 | `workflow`, `pair` | Transition counts, seconds, medians, waiting share |
| `statistical_comparisons.csv` | 67 | 40 | `workflow`, `comparison`, `scope`, `spend_area` | Group gaps, area views, weighted gaps, bootstrap |
| `sensitivity_analysis.csv` | 15 | 29 | `workflow`, `scenario` | Endpoint shifts, counts, quantiles, stability |
| `payment_block_analysis.csv` | 81 | 31 | `workflow`, `analysis`, `spend_area`, `receipt_order`, `correction_status`, `correction_group` | Full, area, >=500 ref, receipt order, block overlap |
| `management_review.csv` | 23 | 42 | `issue_id` (`workflow`, `issue`, `spend_area`) | Selected top volume/rate/brief findings and actions |

Several tables stack total, workflow, monthly, area, comparison, or scenario slices together. Always filter all dimension keys together before summing; `correction_type` and `management_review.csv` rows can share items and must never be summed.

## Data types, formatting, and missing values

- Identifiers stay strings in CSV so leading zeros remain intact; SQL booleans write `"t"` or `"f"` under `\copy`, UTC `TIMESTAMPTZ` values end in `+00`, `creation_raw_time` preserves source offsets, and `created_month` uses `YYYY-MM-DD`.
- SQL exports apply `extra_float_digits = 3` on `NUMERIC` and `DOUBLE PRECISION`; public Python CSVs format floats to six decimal places (`%.6f`) and nullable counts as `Int64`.
- Missing metrics stay `NULL` or blank `""` rather than `0`. Missing raw `spend_area_text` (`3,289` items) maps to `'unknown'`, `'Spend Area Unidentified'` stays verbatim, and both sit outside comparable-area views.
