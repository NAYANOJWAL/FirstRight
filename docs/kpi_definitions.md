# KPI Definitions

This reference defines every quantitative metric used in the Procurement Quality and Processing Performance Analysis across SQL tables, Python scripts, public CSV tables, the Excel review workbook, and reporting layouts. Exact stored outputs retain unrounded precision as fractions (for rates and shares) or raw percentages (where explicitly named `%` or `pp`), unless formatted for display.

## Population and Quality

| Metric | Calculation Formula | Population & Interpretation |
|---|---|---|
| **All items** | `COUNT(*)` from prepared `items` / `item_metrics` | Complete population of purchase order items (`251,734` items). |
| **Recorded clearing coverage** | `COUNT(clearing_count > 0) / COUNT(*)` | Share of all items with at least one recorded `Clear Invoice` event (sensitive to late-cohort observation cutoff). |
| **Strict eligibility coverage** | `Strict eligible items / All items` | Share of all items with resolved non-consignment flow, single 2018 creation, recorded clearing, complete names/timestamps, and valid ordering (`183,627 / 251,734`). |
| **Strict FTR** | `Strict passing items / Strict eligible items` | Share of strict-eligible items whose full history contains only permitted activities with no repetitions (`111,092 / 183,627 = 60.50%`). |
| **Common strict FTR** | `Window-eligible strict passes / Window-eligible items` | Strict FTR evaluated specifically on the 183,443 main-window-eligible items so it shares an exact denominator with the four-event screen. |
| **Four-event correction-free rate** | `Window-eligible items with correction_n = 0 / Window-eligible items` | Share of window-eligible items with zero in-window `Change Price`, `Change Quantity`, `Cancel Goods Receipt`, or `Cancel Invoice Receipt` events. |
| **Rate difference (pp)** | `100 * (Correction-free rate - Common strict FTR)` | Percentage-point gap between the two quality rules on the identical `window_eligible` cohort (`26.19` pp overall). |

## Rework and Correction Events

| Metric | Calculation Formula | Population & Interpretation |
|---|---|---|
| **Affected items** | `COUNT(window_eligible AND correction_n > 0)` | Distinct window-eligible items experiencing at least one of the four named corrections (`24,310` items). |
| **Correction events** | `SUM(correction_n)` over `window_eligible` (or `SUM(event_n)` in `item_corrections`) | Total occurrences of the four named in-window correction activities (`32,785` events). |
| **Rework rate** | `Affected items / Window-eligible items` | Complement of the four-event correction-free rate (`1 - Correction-free rate`). |
| **Correction intensity** | `Correction events / Affected items` | Average named correction events per affected item (minimum `1.00`; overall `1.35`). |
| **Repetition rate** | `Affected items with has_repeat / Affected items` | Share of affected items where at least one individual correction type occurred twice or more (`2,973 / 24,310 = 12.23%`). |
| **Multiple-type rate** | `Affected items with type_n > 1 / Affected items` | Share of affected items experiencing two or more distinct correction types (`3,193 / 24,310 = 13.13%`). |
| **Correction-type affected rate** | `Items with event_n > 0 for type / Window-eligible items` | Reach of one specific correction type across the window-eligible population; overlapping across types. |
| **Correction-event share** | `Events for correction type / Total correction events` | Share of all named correction events in the scope contributed by a single correction type (`event_share` in `rework_summary.csv`). |
| **Cumulative Pareto share** | Running sum of `event_n` (ordered descending by `event_n`, ties ascending by `correction_type`) divided by total `event_n` | Concentration curve reaching `1.00` (`100.00%`) at the final rank for any populated slice. |

## Processing Performance and Bottlenecks

| Metric | Calculation Formula | Population & Interpretation |
|---|---|---|
| **Elapsed days** | `EXTRACT(EPOCH FROM (last_clear - created_at)) / 86400.0` | Total elapsed calendar days for strict-eligible items (`elapsed_days`; zero when `last_clear = created_at`). |
| **Window days** | `EXTRACT(EPOCH FROM (last_clear - created_at)) / 86400.0` when `window_eligible` | Strictly positive calendar window duration (populated only for `window_eligible = TRUE`). |
| **Receipt days** | `EXTRACT(EPOCH FROM (first_gr - created_at)) / 86400.0` | Days from creation to first recorded goods receipt (`receipt_days`, applicable to Workflows `A`, `B`, `D` with `first_gr >= created_at` and complete timestamps). |
| **Invoice days** | `EXTRACT(EPOCH FROM (first_clear - first_invoice)) / 86400.0` | Days from first recorded invoice receipt to first clearing (`invoice_days`, applicable to Workflows `A`, `B`, `C` with `first_clear >= first_invoice` and complete timestamps). |
| **Median** | Linear 50th percentile (`percentile_cont(0.50)` / `np.quantile(..., 0.50, method="linear")`) | Central tendency across valid non-missing durations within the group or workflow. |
| **Q1, Q3, and IQR** | 25th percentile (`q1`), 75th percentile (`q3`), and `Q3 - Q1` (`iqr`) | Spread of valid durations without trimming extreme historical tails. |
| **P90** | Linear 90th percentile (`percentile_cont(0.90)` / `np.quantile(..., 0.90, method="linear")`) | Upper-tail benchmark exceeded by 10% of valid items in the group. |
| **Process-path share** | `path_item_n / workflow_complete_item_n` (or `/ workflow_item_n`) | Share of untied complete histories (`path_status = 'complete'`) following one exact activity sequence. |
| **Contributing items per pair** | `COUNT(DISTINCT case_id)` with `usable_count > 0` in `item_pair_gaps` | Window-eligible items having at least one untied occurrence of transition `Source -> Target`. |
| **Waiting share** | `SUM(pair usable_seconds) / SUM(all workflow usable_seconds)` | Share of observed untied elapsed seconds across all transitions in the selected workflow/scope accounted for by one activity pair. |
| **Usable and excluded transitions** | `usable_count` vs. `excluded_count` (`tie_count > 1` on either event timestamp) | Distinguishes ordered transitions entering pair medians from tied transitions whose seconds remain tracked in `excluded_seconds`. |

## Statistical Comparisons

| Metric | Calculation Formula | Population & Interpretation |
|---|---|---|
| **Median gap (days)** | `group_1_median_days - group_2_median_days` | Signed unrounded median duration difference (positive indicates Group 1 took longer than the reference group). |
| **Relative gap (%)** | `100 * (median_gap / group_2_median_days)` when `group_2_median > 0` | Gap expressed as a percentage relative to the reference group's median; already scaled to percentage units (e.g., `24.15` = `+24.15%`). |
| **Weighted within-area median gap** | `SUM(area_gap_days * area_exposed_items) / SUM(area_exposed_items)` | Summarises median differences across comparable known spend areas weighted by exposed item count (`affected` or `removal` items). |
| **Comparable-area coverage** | `Exposed items in comparable known areas / All exposed items in workflow` | Share of workflow exposed items represented in the spend-area-adjusted comparison. |
| **Bootstrap confidence interval** | 2.5th and 97.5th percentiles across `2,000` document-clustered bootstrap draws (`seed = 42`) | Non-parametric stability interval for the unweighted full-window `affected_vs_none` gap within each eligible workflow. |

## Payment Controls and Supplier Review

| Metric | Calculation Formula | Population & Interpretation |
|---|---|---|
| **Recorded removal rate** | `Window-eligible items with block_removed / Scope eligible items` | Share of eligible items recording at least one in-window `Remove Payment Block` activity. |
| **Removal-weighted within-area gap** | `SUM(area_removal_gap_days * area_removal_items) / SUM(area_removal_items)` | Weighted within-area gap for payment-block removal across comparable known spend areas (and the `>= 500` per-group reference subset). |
| **Supplier affected rate** | `supplier affected / supplier eligible` (`suppliers` table in Excel) | Observed named-correction rate for an anonymous supplier within one workflow and spend area (`rate`). |
| **Peer affected rate** | `peer_affected / peer_eligible` (excluding current supplier and unattributed rows) | Combined correction rate of all other known suppliers in the same workflow and spend area (`peer_rate`). |
| **Supplier vs. peer gap (pp)** | `100 * (rate - peer_rate)` | Percentage-point difference against same-area peers; small supplier or peer counts yield unstable gaps (`gap_pp`). |

## Important Metric Distinctions

- **Intensity uses affected items, not all eligible items**: `Intensity = Events / Affected items`, measuring events per affected purchase rather than per eligible purchase.
- **Repetition and multiple-type rates use affected items**: Both denominators are `24,310` affected items overall, never `183,443` window-eligible items.
- **Correction events differ from distinct affected items**: A single item can trigger multiple events and multiple correction types; summing distinct items across correction types (`27,789` type-item pairs) exceeds `24,310` unique affected items.
- **Waiting share uses the full workflow/scope denominator**: Removing the activity-pair filter guarantees the denominator sums all usable transition seconds across every pair in scope, not only top-ranked pairs shown in a chart.
- **Supplier peer exclusions**: Each supplier is subtracted from its own known-area total; unattributed areas (`unknown`, `Spend Area Unidentified`) and isolated single-supplier groups (`peer_eligible = 0`) receive blank peer rates rather than `0.00%`.
- **Scaling difference between fractions and percentages**: Ordinary rates (`affected_rate`, `strict_ftr_rate`, `removal_rate`, `waiting_share`) are stored as `0–1` fractions, whereas `rate_difference_pp`, `gap_pp`, and `relative_gap_pct` are already multiplied by `100`.
- **Zero numerators vs. empty denominators**: `0` numerator with positive denominator returns `0.00%` (such as Workflow `C` removal rate `0 / 253 = 0.00%`); a `0` or missing denominator returns blank/unavailable (such as Workflow `D` FTR), never a fabricated zero.
- **Never sum or average subgroup percentages**: Overall rates must always sum numerators first, then divide by the summed denominator.
- **Never add overlapping milestone intervals**: `receipt_days`, `invoice_days`, and pair gaps can overlap and must never be summed to reconstruct total window length.

## Verified Headline Benchmark Table

Confirmed identically from `results/tables/ftr_summary.csv`, `results/tables/ftr_comparison.csv`, `results/tables/rework_summary.csv`, `results/tables/processing_time_summary.csv`, and read-only PostgreSQL queries:

| Benchmark Metric | Verified Numerator / Denominator | Verified Value |
|---|---|---|
| Strict FTR | `111,092 / 183,627` | `60.50%` (`0.604987`) |
| Common strict FTR | `111,092 / 183,443` | `60.56%` (`0.605594`) |
| Four-event correction-free rate | `159,133 / 183,443` | `86.75%` (`0.867479`) |
| Rate difference | `86.7479% - 60.5594%` | `26.19` percentage points (`26.188516`) |
| Rework rate | `24,310 / 183,443` | `13.25%` (`0.132521`) |
| Correction events | Sum across 183,443 window items | `32,785` events |
| Correction intensity | `32,785 / 24,310` | `1.35` (`1.348622`) |
| Median processing window | Median of `window_days` (`n = 183,443`) | `77.6` days (`77.640972`) |
| P90 processing window | 90th percentile of `window_days` (`n = 183,443`) | `128.0` days (`127.951389`) |
