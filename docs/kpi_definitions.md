# KPI Definitions

Calculations use full floating-point precision; Python summary CSVs round floats to six decimals. Rates sit between 0 and 1, whereas `relative_gap_pct`, `rate_difference_pp`, and `gap_pp` are scaled by 100. Zero over a positive denominator returns zero; zero or missing denominators return blank (`NULL`). Never sum or average subgroup percentages directly. SQL counts use `COUNT(*) FILTER (WHERE ...)` because `COUNT(boolean_expr)` counts `FALSE` rows.

## Population and quality

| Metric | Calculation | Notes |
|---|---|---|
| All items | `COUNT(*)` over prepared items | Complete population (251,734) |
| Recorded clearing coverage | `COUNT(*) FILTER (WHERE clearing_count > 0) / All items` | Drops near 2018 cutoff |
| Strict eligibility coverage | Strict eligible / All items | Eight ordered checks (183,627 / 251,734) |
| Strict FTR | Strict passes / Strict eligible | Full-history single-pass rule |
| Common strict FTR | Window strict passes / Window eligible | Strict FTR on 183,443 main-window items |
| Correction-free rate | Zero-correction window items / Window eligible | Four in-window signals |
| Rate difference (pp) | `100 * (Correction-free rate - Common strict FTR)` | Shared 183,443-item gap |

## Rework and correction events

| Metric | Calculation | Notes |
|---|---|---|
| Affected items | `COUNT(*) FILTER (WHERE window_eligible AND correction_n > 0)` | Window items with >= 1 change (24,310) |
| Correction events | Sum of four in-window corrections | Total named events (32,785) |
| Rework rate | Affected items / Window eligible | `1 - Correction-free rate` |
| Correction intensity | Correction events / Affected items | Events per affected item (>= 1.00) |
| Repetition rate | Items repeating any type (>= 2) / Affected items | Affected share with repeat type |
| Multiple-type rate | Items with > 1 type / Affected items | Affected share with multiple types |
| Type affected rate | Items with >= 1 event of a type / Window eligible | Do not sum overlapping types |
| Type event share | Type events / Total correction events | Share of all named changes |
| Cumulative Pareto share | Ranked running events (desc count, asc type) / Total events | Reaches 1.00 across types |

## Processing performance and transitions

| Metric | Calculation | Notes |
|---|---|---|
| Window days | Elapsed seconds (`last_clear - created_at`) / 86,400 | Main window (`elapsed_days` covers strict items) |
| Receipt days | Elapsed seconds (`first_gr - created_at`) / 86,400 | Creation to `first_gr` in A, B, D |
| Invoice days | Elapsed seconds (`first_clear - first_invoice`) / 86,400 | `first_invoice` to `first_clear` in A, B, C; overlaps `receipt_days` |
| Median, Q1, Q3, IQR | 50th, 25th, 75th percentiles, `Q3 - Q1` | Typical value and spread |
| P90 | 90th percentile of valid durations | Ties at P90 can shift tail counts |
| `share_of_workflow` | `item_n / workflow_item_n` | Share of all workflow items |
| `share_of_complete` | `item_n / complete_item_n` | Untied paths only; blank if tied/incomplete |
| Contributing items | Items with `usable_count > 0` | Window items observing `Source -> Target` |
| Waiting share | Pair `usable_seconds` / Workflow `usable_seconds` | Denominator spans all workflow pairs |
| Usable vs. excluded time | Untied vs. tie-touching seconds | Sum all pairs per item (`SUM(usable_seconds) + SUM(excluded_seconds) = window_days * 86,400`) |

## Statistical, payment-control, and supplier measures

| Metric | Calculation | Notes |
|---|---|---|
| Median gap (days) | Group 1 median - Reference median | Positive when Group 1 is longer |
| Relative gap (%) | `100 * (Median gap / Reference median)` | When reference median > 0 |
| Weighted within-area gap | `SUM(area_gap * area_exposed_n) / SUM(area_exposed_n)` | Across comparable known areas |
| Comparable-area coverage | Comparable-area exposed / Total exposed | Share in area comparisons |
| Bootstrap interval | 2.5th–97.5th percentiles (2,000 doc draws, `seed = 42`) | Blank if any draw lacks a group |
| Recorded removal rate | Window items with `Remove Payment Block` / Window items | Workflow C: `0 / 253 = 0.00%`, blank gap |
| Supplier affected rate | Supplier affected / Supplier eligible | Within one workflow and area |
| Peer affected rate | Peer affected / Peer eligible | Other known suppliers in same scope |
| Supplier vs. peer gap (pp) | `100 * (Supplier rate - Peer rate)` | Small counts give unstable gaps |

## Verified headline benchmarks

| Benchmark | Verified Calculation | Value |
|---|---|---|
| Strict FTR | 111,092 / 183,627 | 60.50% |
| Common strict FTR | 111,092 / 183,443 | 60.56% |
| Correction-free rate | 159,133 / 183,443 | 86.75% |
| Rate difference | 86.7479% - 60.5594% | 26.19 pp |
| Rework rate | 24,310 / 183,443 | 13.25% |
| Correction events | Sum across window items | 32,785 |
| Correction intensity | 32,785 / 24,310 | 1.35 |
| Median processing window | Median of `window_days` (n = 183,443) | 77.6 days |
| P90 processing window | P90 of `window_days` (n = 183,443) | 128.0 days |
