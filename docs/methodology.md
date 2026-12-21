# Methodology

This document explains the analytical methodology for the Procurement Quality and Processing Performance Analysis project.

## Business Objective

Purchasing, receiving, and accounts payable teams need to see how often purchase items require corrections, whether repeated activities reflect errors or routine operations, and whether items with corrections take longer to clear. The analysis measures quality under two distinct definitions on a shared population, measures elapsed processing time and transition waiting times, evaluates comparison stability across sensitivity checks and spend areas, and produces an evidence-based investigation shortlist for operational teams.

## Data Preparation

The analysis uses the complete BPI Challenge 2019 XES event log described in [data_source.md](../data/data_source.md). Each trace in the XML log represents one purchase order item (`case_id`), and multiple items can share the same purchasing document (`document_id`).

Raw extraction runs via streaming XML parsing (`src/prepare_data.py`) without loading the full event tree into memory:

- Preserves all identifiers as text to retain leading zeros.
- Keeps direct trace-level attributes separate from direct event-level attributes.
- Retains every recorded event in trace order, including repeated identical-looking activities such as partial receipts.
- Parses event timestamps with timezone offsets into UTC ISO-8601 values while preserving the original raw timestamp strings.
- Validates source totals and missing values into an extraction quality summary before loading into PostgreSQL (`sql/create_tables.sql` and `sql/prepare_data.sql`).

Source extraction confirmed the complete population: **76,349** purchase documents, **251,734** purchase items, **1,595,923** events, and **42** distinct non-empty activity labels.

## Workflow Classification

Purchase items are classified in `sql/prepare_data.sql` strictly from four source attributes: `item_category`, `item_type`, `goods_receipt`, and `gr_based_inv_verif`. Missing or whitespace-only `spend_area_text` and `vendor` values are standardized to `'unknown'` for reporting while retaining raw columns. Workflow labels are never inferred from observed event sequences or group frequencies.

| Workflow | Classification Rule (`sql/prepare_data.sql`) | Business Meaning |
|---|---|---|
| `D` | Checked first: `item_category = 'Consignment'`, `item_type = 'Consignment'`, `goods_receipt IS TRUE`, `gr_based_inv_verif IS FALSE` | Consignment purchases handled through separate settlement |
| `A` | Not consignment, non-empty `item_type`, `item_category = '3-way match, invoice after GR'`, `goods_receipt IS TRUE`, `gr_based_inv_verif IS TRUE` | Three-way matching where invoice verification expects prior goods receipt |
| `B` | Not consignment, non-empty `item_type`, `item_category = '3-way match, invoice before GR'`, `goods_receipt IS TRUE`, `gr_based_inv_verif IS FALSE` | Three-way matching where invoices may be recorded before goods receipt |
| `C` | Not consignment, non-empty `item_type`, `item_category = '2-way match'`, `goods_receipt IS FALSE`, `gr_based_inv_verif IS FALSE` | Two-way matching without a required goods receipt |
| `unresolved` | Partial consignment match, missing/blank `item_type`, or any unrecognized/conflicting combination | Excluded from workflow comparisons until attributes are resolved (`0` items observed) |

Because Workflow `B` explicitly allows an invoice before goods receipt pending later matching, early invoice events in Workflow `B` are treated as expected process context rather than automatic process violations.

## Analytical Populations

All 251,734 items remain visible in population coverage. Subsequent analyses restrict to clearly defined eligible cohorts (`sql/process_analysis.sql` and `sql/performance_analysis.sql`):

| Population | Item Count | Definition |
|---|---:|---|
| **All items** | 251,734 | Complete prepared purchase population (`A`: 15,182; `B`: 221,010; `C`: 1,044; `D`: 14,498; `unresolved`: 0) |
| **Strict eligible** | 183,627 | Items passing all ordered strict exclusion rules (`A`: 9,676; `B`: 173,698; `C`: 253; `D`: 0) |
| **Main-window eligible** | 183,443 | Strict eligible, `last_clear > created_at`, and no boundary tie at `created_at` or `last_clear` (`A`: 9,674; `B`: 173,516; `C`: 253) |
| **First-clearing-window eligible** | 183,023 | Strict eligible, `first_clear > created_at`, and no boundary tie at `created_at` or `first_clear` (`A`: 9,642; `B`: 173,128; `C`: 253) |

### Ordered Strict Exclusion Criteria

Each excluded item receives its first failing reason in strict evaluation order (`sql/process_analysis.sql`):

1. `unresolved_workflow` — `workflow = 'unresolved'` (0 items)
2. `consignment` — `workflow = 'D'` (14,498 items)
3. `missing_or_ambiguous_creation` — `creation_count <> 1` or missing `created_at` or missing `created_month` (0 items)
4. `creation_outside_2018` — creation year outside 2018 based on the original local timestamp calendar date (`creation_raw_time::timestamp`) rather than UTC shift (379 items)
5. `no_recorded_clearing` — zero `Clear Invoice` events recorded (53,230 items)
6. `missing_activity_name` — any event with null/whitespace activity (0 items)
7. `incomplete_timestamps` — any event with missing or unparseable timestamp (0 items)
8. `clearing_before_creation` — `first_clear < created_at` in UTC (0 items)

Strict exclusions total **68,107** items.

### Observation Windows and Boundary Ties

Main-window eligibility applies two additional restrictions beyond strict eligibility:

- **Positive elapsed duration**: `last_clear > created_at` (zero items excluded solely for zero length in this dataset, as all 184 additional exclusions had timestamp ties with positive duration).
- **No boundary tie**: A boundary tie occurs when any of five signal activities (`Change Price`, `Change Quantity`, `Cancel Goods Receipt`, `Cancel Invoice Receipt`, `Remove Payment Block`) shares the exact timestamp of the single creation event or the clearing endpoint (`last_clear` for the main window; `first_clear` for the first-clearing sensitivity window). Ordinary non-signal ties do not make an item window-ineligible. Boundary-tie items (184 in the main window) remain in strict FTR calculations but are excluded from window-based correction and duration comparisons because endpoint tie events cannot be cleanly placed inside or outside the window.

The correction observation window is strictly open (`created_at < event_time < last_clear`), omitting both boundary instants. By contrast, adjacent transition pair analysis uses the closed interval `[created_at, last_clear]` so all intervals spanning the window remain accounted for.

## Quality Measurement

Quality is evaluated using two complementary measures built in `sql/ftr_analysis.sql` and `sql/rework_analysis.sql`:

### Strict First-Time-Right (FTR)

Strict FTR evaluates the **complete recorded event history** (all events before creation through after last clearing) across all 183,627 strict-eligible items. Eight canonical activity labels form the permitted set (matched cleanly with no spelling or case changes needed in `public.activity_dictionary`):

- `Clear Invoice`
- `Create Purchase Order Item`
- `Create Purchase Requisition Item`
- `Receive Order Confirmation`
- `Record Goods Receipt`
- `Record Invoice Receipt`
- `Record Service Entry Sheet`
- `Vendor creates invoice`

Every occurrence beyond the first for any permitted activity (`GREATEST(event_n - 1, 0)`) and every occurrence of an activity outside the permitted set fails strict FTR. Absent optional permitted activities (such as `Create Purchase Requisition Item` or `Receive Order Confirmation`) are never penalised. Failing strict FTR is classified into `outside_set_only`, `repetition_only`, or `both`.

### Four-Event Correction-Free Rate

To separate corrective changes from routine repetitions (such as multiple partial deliveries) and payment controls, the project defines the four-event correction-free rate over the open `(created_at, last_clear)` window on the 183,443 window-eligible items. Only four activities signal named corrections:

- `Change Price`
- `Change Quantity`
- `Cancel Goods Receipt`
- `Cancel Invoice Receipt`

`Remove Payment Block` and repeated `Record Goods Receipt` or `Record Invoice Receipt` events are tracked separately and are not counted as named corrections. Because strict FTR includes routine repeats, payment-block removals, and events outside the window while the correction-free measure screens only those four named signals inside the window, both rates are compared side-by-side (`results/tables/ftr_comparison.csv`) on the **identical 183,443 window-eligible items**.

## Rework and Processing Performance

For every window-eligible item (`sql/rework_analysis.sql` and `sql/performance_analysis.sql`):

- **Exclusive correction groups**: When `type_n > 1`, the item is assigned `multiple_types` first; otherwise `correction_n = 0` gives `none`, `correction_n = 1` gives `one_event`, and `correction_n >= 2` of one type gives `repeated_single_type`. An independent boolean flag (`has_repeat`) marks whether any single correction type occurred more than once.
- **Process paths**: Ordered histories using valid timestamps (`event_time`) broken by `event_position` classify into `complete` (no missing activities/timestamps and no duplicate timestamps), `tied` (duplicated timestamps present), or `incomplete`. A complete path means an untied recorded event history, not proof that the business lifecycle finished.
- **Durations**: `window_days` measures `(last_clear - created_at)` in calendar days (`86,400` seconds/day); `receipt_days` measures creation to `first_gr` across Workflows `A`, `B`, and `D`; `invoice_days` measures `first_invoice` to `first_clear` across `A`, `B`, and `C`.
- **Correction timing**: Each in-window named correction is positioned before, at, or after `first_invoice` (or `missing_invoice` when no invoice receipt timestamp is recorded).
- **Adjacent transitions**: Within `[created_at, last_clear]`, consecutive events sorted by `(event_time, event_position)` form directed activity pairs (`Source -> Target`). Any transition whose source or target timestamp is tied (`tie_count > 1`) is excluded from ordered transition counts and median/P90 gap calculations, while its elapsed seconds are recorded in `excluded_seconds` so `usable_seconds + excluded_seconds` reconciles exactly to `window_days * 86400`. Pair summaries compute one median gap per item and pair first, then take median and P90 across item medians (`src/generate_results.py`).

## Statistical Analysis

Duration comparisons and stability checks are implemented in `src/statistical_analysis.py` using non-parametric medians, quartiles, IQR, and P90 rather than parametric means or hypothesis tests:

- **Primary comparison**: Affected items (`correction_n > 0`) vs. correction-free items within each workflow (`affected_median - correction_free_median`, plus relative gap `%`).
- **Four supporting comparisons**: `strict_fail_vs_pass`, `one_event_vs_none`, `repeated_single_type_vs_one_event`, and `price_only_vs_quantity_only` (single-type only, keeping mixed types excluded).
- **Spend-area stratification**: Within each workflow, known spend areas containing both comparison groups (`unknown` and `Spend Area Unidentified` excluded from comparisons) are summarised both as pooled comparable-area gaps and as affected-item-weighted within-area median gaps.
- **Clustered bootstrap intervals**: Document IDs (`document_id`) are resampled with replacement (`2,000` draws, fixed seed `42`) within each eligible workflow, keeping all eligible items belonging to a sampled document together. Document-level resampling is used because items on the same purchasing document share vendors, approval events, and payment timing and are not statistically independent. Uncertainty bounds are reported as 2.5th–97.5th percentile intervals without automated significance tests, regression models, causal estimators, or machine learning.
- **Sensitivity checks**: Endpoint and sample assumptions are tested across (1) items with exactly one invoice receipt and one clearing in order (`single_ordered_invoice_and_clearing`), (2) ending the window at `first_clear` with recomputed boundary ties, durations, and in-window counts (`first_clear_window`), and (3) comparing `main_window` vs. `first_clear` on their shared common item subset.

## Payment Controls and Management Review

Payment-control associations (`src/payment_block_analysis.py`) compare window-eligible items having at least one in-window `Remove Payment Block` event against those with none:

- Within Workflow `B`, items are additionally split by first invoice vs. first goods-receipt order (`invoice_before_goods_receipt`, `goods_receipt_before_invoice`, `same_timestamp`, `missing_evidence`) and cross-tabulated with correction overlap.
- Known spend-area comparisons calculate both the unrestricted comparable-area removal-weighted gap and an additional reference check requiring at least **500 items on each side** within an area.
- Supplier comparisons (`excel/procurement_quality_review.xlsx`) map known vendors across all 251,734 items to deterministic anonymous labels and compare each supplier in a known spend area against all other known suppliers combined in the same workflow and area (excluding itself).

Management issue selection (`src/generate_results.py`) scans workflow × spend-area × issue combinations across all 5 main and alternative scenarios without inventing a composite risk score. Within each workflow and issue type, it selects the top affected volume and top affected rate area (plus contrasting brief roles), labels cross-scenario consistency (`consistent_positive`, `consistent_negative`, `mixed_direction`, `unavailable_comparison`), routes questions to Purchasing, Receiving, or Accounts Payable, and leaves investigation status blank until teams inspect underlying documents.

## Limitations

- **Single anonymised historical source**: Data covers one organisation over a limited recording period and may not generalise elsewhere.
- **Observation cutoff**: Lower recorded clearing coverage in late 2018 (for example, December 2018) may reflect purchases still open after data extraction rather than non-payment or missing process execution.
- **Signals are not automatic errors**: Legitimate buyer-requested price/quantity revisions, partial deliveries, and expected Workflow `B` early invoices trigger analytical flags without proving mistakes.
- **Exposure duration bias**: Longer-running histories provide more calendar opportunity for modifications and payment events to occur.
- **Unobserved drivers**: Contractual payment terms, batch payment schedules, supplier disputes, and order complexity are unrecorded and can drive large differences in observed clearing duration.
- **Small denominators**: Spend areas or workflows with very few items (such as Workflow `C`, with 14 affected window items, and single-item findings) yield unstable rates and wide or unavailable comparisons.
- **Incomplete block visibility**: A `Remove Payment Block` event does not measure how long a block remained active, and the absence of a removal event does not prove an item was never blocked.
- **No causal claims**: All time gaps and statistical intervals quantify descriptive historical differences only and do not measure avoidable delay, cost savings, or operational improvement.

## Attribution

- **Dataset and domain structure**: See [data_source.md](../data/data_source.md) for the BPI Challenge 2019 citation, DOI, and CC BY 4.0 license.
- **Adapted strict FTR definition**: Badakhshan, P., et al. (2019), *Process Mining in the Coatings and Paints Industry: The Purchase Order Handling Process* ([PDF](https://icpmconference.org/wp-content/uploads/BPI-Challenge-Submission-4.pdf)), adapted as the baseline single-pass activity list; this project applies its own eligibility filters, timestamp checks, and exclusion ordering and therefore produces project-specific totals.
- **Spend-area weighting and reference threshold**: Methodology for removal-weighted within-area comparisons and the 500-item-per-side reference check draws conceptually on Akshay Ashok's public payment-block analysis ([Axwolf13/p2p-process-mining](https://github.com/Axwolf13/p2p-process-mining)). All extraction scripts, open/closed observation windows, boundary-tie controls, sensitivity checks, and empirical outputs were independently implemented and computed for this project.
