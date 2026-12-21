# Methodology

## Objective

This analysis measures procurement quality, compares processing times, and finds purchasing records needing review. It applies two quality rules, traces transition waiting times, and checks whether duration gaps hold within comparable purchase groups.

## Data preparation

We use the complete BPI Challenge 2019 XES event log ([data_source.md](../data/data_source.md)). Each trace represents one purchase order item, and multiple items can share a purchase document.

`src/prepare_data.py` streams XML with text identifiers, separates trace and event fields, retains repeated deliveries, converts timestamps to UTC while preserving raw local offsets, and validates counts in `data_quality_summary.csv`. Extraction verified 76,349 documents, 251,734 items, 1,595,923 events, and 42 activities before loading into PostgreSQL (`sql/create_tables.sql`, `sql/prepare_data.sql`).

## Purchase workflows

`sql/prepare_data.sql` classifies items using `item_category`, `item_type`, `goods_receipt`, and `gr_based_inv_verif`. Consignment runs first, missing or conflicting rows become `unresolved`, and labels are never guessed from events. Blank vendor and spend-area fields map to `unknown` while keeping original text.

| Workflow | Classification rule | Business meaning |
|---|---|---|
| D | Category and type `Consignment`, `goods_receipt` true, `gr_based_inv_verif` false | Consignment stock with separate settlement |
| A | Non-blank `item_type`, `3-way match, invoice after GR`, both flags true | Three-way match expecting invoice receipt after delivery |
| B | Non-blank `item_type`, `3-way match, invoice before GR`, receipt true, GR verification false | Three-way match allowing early invoices |
| C | Non-blank `item_type`, `2-way match`, both flags false | Two-way match without required goods receipt |
| unresolved | Blank `item_type`, partial consignment, or unmatched fields | Incomplete or conflicting match (0 observed) |

Workflow B permits early invoices pending delivery, so invoices before goods receipt in Workflow B are not errors. In Workflow A, `Vendor creates invoice` before goods receipt is separate from `Record Invoice Receipt`.

## Item eligibility

All 251,734 items stay in coverage summaries (`sql/process_analysis.sql`). Strict-eligible items (`183,627`) are a subset of all items, whereas the main (`183,443`) and first-clearing (`183,023`) windows are separate subsets of strict-eligible items:

- All items (251,734): A 15,182; B 221,010; C 1,044; D 14,498; unresolved 0.
- Strict eligible (183,627): Items passing eight ordered rules (A 9,676; B 173,698; C 253).
- Main-window eligible (183,443): Positive duration and no boundary tie at creation or `last_clear` (A 9,674; B 173,516; C 253).
- First-clearing eligible (183,023): Positive duration and no boundary tie at creation or `first_clear` (A 9,642; B 173,128; C 253); 183,005 items qualify under both windows, and 18 become newly eligible only under the first-clearing definition.

Strict exclusions assign the first failing rule: `unresolved_workflow` (0), `consignment` (14,498), `missing_or_ambiguous_creation` (0), `creation_outside_2018` by local year (379), `no_recorded_clearing` (53,230), `missing_activity_name` (0), `incomplete_timestamps` (0), and `clearing_before_creation` (0).

Both window definitions exclude an item for a `boundary_tie` only when one of five specific activities (`Change Price`, `Change Quantity`, `Cancel Goods Receipt`, `Cancel Invoice Receipt`, or `Remove Payment Block`) shares the exact creation or relevant clearing timestamp (`last_clear` for the main window in `sql/process_analysis.sql`, or `first_clear` for the sensitivity window in `sql/performance_analysis.sql`). Other events sharing endpoint timestamps do not exclude an item. Although the main-window rule also excludes zero-length windows, all 184 observed exclusions from the strict population were positive-length items with a `boundary_tie` (zero zero-length exclusions); those items remain in strict FTR.

## Quality and rework

Process paths (`sql/process_analysis.sql`) order all 251,734 items by time then position. Untied valid histories marked `complete` confirm ordered logs rather than completed orders.

Strict FTR (`sql/ftr_analysis.sql`) checks full histories of strict items against eight allowed labels (`Clear Invoice`, `Create Purchase Order Item`, `Create Purchase Requisition Item`, `Receive Order Confirmation`, `Record Goods Receipt`, `Record Invoice Receipt`, `Record Service Entry Sheet`, `Vendor creates invoice`). Absent optional steps pass; outside labels or repeated allowed labels fail.

The four-event correction-free rate (`sql/rework_analysis.sql`) counts `Change Price`, `Change Quantity`, `Cancel Goods Receipt`, and `Cancel Invoice Receipt` inside `(created_at, last_clear)` across the 183,443 window items, keeping repeated receipts and `Remove Payment Block` separate. Both rates compare on this shared window (`ftr_comparison.csv`). Affected items take one exclusive group (`multiple_types`, `one_event`, or `repeated_single_type`) alongside `none` and `has_repeat`.

## Processing time and transitions

`sql/performance_analysis.sql` measures `window_days` (window eligible), `receipt_days` (A, B, D), and `invoice_days` (A, B, C) when valid and non-negative, timing corrections against `first_invoice`. Adjacent pairs (`item_pair_gaps`) cover `[created_at, last_clear]`; tie-touching transitions move to `excluded_seconds` so total seconds balance. `sql/performance_analysis.sql` calculates per-item-per-pair medians, and `src/generate_results.py` calculates across-item median and P90 summaries.

## Statistical and control analysis

`src/statistical_analysis.py` computes signed median gaps (`affected` minus `correction_free`) and four supporting contrasts (`strict_fail_vs_pass`, `one_event_vs_none`, `repeated_single_type_vs_one_event`, `price_only_vs_quantity_only`) across full workflows, pooled comparable known spend areas, and affected-weighted area means, excluding `unknown` and `Spend Area Unidentified`. We sample documents across 2,000 bootstrap draws (`seed = 42`) rather than items because same-document items may relate, leaving the 95% interval blank if a group drops out. Sensitivity checks cover single-invoice/clearing cases, `first_clear`, and their overlap.

`src/payment_block_analysis.py` compares in-window `Remove Payment Block` items across A, B, and C, tracks correction overlap, splits Workflow B by invoice-receipt order, and checks a `>= 500` items-per-side reference subset. Management review (`src/generate_results.py`) selects top volume and rate areas plus two brief highlights without composite scores; exposed groups may hold multi-type items against a correction-free baseline.

## Limitations

- Data comes from one organisation and anonymised systems.
- Late-2018 clearing falls near the cutoff and does not prove non-payment.
- Valid amendments, partial receipts, and B early invoices trigger signals without implying fault.
- Longer windows allow more revisions; contractual payment terms, batch payment runs, and purchase complexity were not controlled for.
- Although the [BPI Challenge 2019 documentation](https://icpmconference.org/2019/icpm-2019/contests-challenges/bpi-challenge-2019/) notes anonymised monetary values in the source event log, this project did not include them in its analysis.
- Small groups (Workflow C: 14 affected items) yield unstable rates.
- `Remove Payment Block` omits block length and whether unflagged items were blocked.
- Gaps show historical associations rather than causal effects or cost savings.

## References

- Source log: Boudewijn F. van Dongen (2019), BPI Challenge 2019, 4TU.ResearchData ([data_source.md](../data/data_source.md)).
- Adapted strict FTR: P. Badakhshan et al. (2019), *Process Mining in the Coatings and Paints Industry: The Purchase Order Handling Process* ([PDF](https://icpmconference.org/wp-content/uploads/BPI-Challenge-Submission-4.pdf)), using project-specific rules.
- Area weighting and 500-item threshold: Aligned conceptually with Akshay Ashok's p2p analysis ([github.com/Axwolf13/p2p-process-mining](https://github.com/Axwolf13/p2p-process-mining)), using independent windows.
