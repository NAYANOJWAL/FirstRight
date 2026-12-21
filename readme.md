# Procurement Quality and Processing Performance Analysis

## Project Overview

Purchase orders often record price revisions, quantity amendments, reversals, and payment blocks before clearing. This project measures how often purchase items require corrections, examines where waiting time builds up, tests whether corrected items take longer to clear, and identifies records for review.

## Dataset

We analyse the anonymised [BPI Challenge 2019](data/data_source.md) purchase-to-pay event log from a coatings and paints company, where each trace records one purchase order item (see [data/data_source.md](data/data_source.md)):

| Attribute | Count |
|---|---:|
| Purchase documents | 76,349 |
| Purchase items | 251,734 |
| Recorded events | 1,595,923 |
| Activity types | 42 |

## Objectives

- Measure procurement quality using two definitions on a shared population.
- Identify recurring corrections and workflow bottlenecks.
- Examine the relationship between recorded corrections and processing duration.
- Identify purchasing records and payment controls requiring investigation.

## Tools and Methodology

We use Python (`pandas`, `NumPy`, `Matplotlib`, `Seaborn`), PostgreSQL, Jupyter Notebook, and Microsoft Excel to extract XES records, classify workflows, calculate quality and correction measures, compare processing durations, and prepare review recommendations.

## Key Findings

Eligibility separates the `183,627` strict-eligible items from the `183,443` main-window items (excluding `184` boundary-tied items):

| Metric | Value |
|---|---:|
| Strict First-Time-Right | 60.50% |
| Strict FTR on the common population | 60.56% |
| Four-event correction-free rate | 86.75% |
| Rework rate | 13.25% |
| Named correction events | 32,785 |
| Median processing duration | 77.6 days |

- The two quality definitions differ by `26.19` percentage points on the shared `183,443`-item window.
- Quantity and price changes account for `77.86%` (`15,507` and `10,020`) of all `32,785` named correction events.
- In Workflow B, corrected items show a median duration of `96.8` days versus `73.7` days without corrections (unrounded gap `23.2` days; 95% document bootstrap interval `18.0–24.9` days).
- Invoice receipt to invoice clearing contributes `40.48%` of Workflow B usable transition time.
- Payment-block removals in Workflow B show a `13.9`-day overall median gap and a `4.3`-day removal-weighted within-spend-area gap; these use different calculations and do not measure avoidable delay.

## Visualisations

![Pareto chart of correction events showing 77.86% share from quantity and price changes](results/figures/rework_pareto.png)

![Workflow median duration gaps with 95% bootstrap intervals](results/figures/group_comparison.png)

## Business Recommendations

**Packaging — Workflow B**

- `5,483` of `73,121` eligible items recorded quantity changes (`7.50%` affected rate).
- Observed median duration difference: `+7.2` days.
- Recommend reviewing original quantities, approved amendments, and delivery requirements.

**Latex & Monomers — Workflow B**

- `1,189` of `2,736` eligible items recorded payment-block removal (`43.46%` recorded removal rate).
- Observed median duration difference: `+1.8` days.
- Recommend investigating block reasons, matching evidence, and release authorisation without weakening or bypassing payment controls.

## Project Resources

- [notebooks/exploratory_analysis.ipynb](notebooks/exploratory_analysis.ipynb)
- [results/tables/](results/tables/)
- [results/figures/](results/figures/)
- [excel/procurement_quality_review.xlsx](excel/procurement_quality_review.xlsx)
- [reports/executive_summary.pdf](reports/executive_summary.pdf)
- [docs/methodology.md](docs/methodology.md)
- [docs/kpi_definitions.md](docs/kpi_definitions.md)
- [docs/data_dictionary.md](docs/data_dictionary.md)
- [docs/reproduction_guide.md](docs/reproduction_guide.md)

## Limitations

- Historical records span a fixed observation cutoff with incomplete clearing coverage.
- Observed gaps reflect associations rather than causal conclusions.
- Legitimate amendments can trigger correction signals without indicating errors.
- Anonymised monetary values in the source log were not included in this analysis.
- No operational improvement or saving has been demonstrated.

## Attribution

Dataset: Boudewijn F. van Dongen (2019), *BPI Challenge 2019*, 4TU.ResearchData, CC BY 4.0 ([https://doi.org/10.4121/uuid:d06aff4b-79f0-45e6-8ec8-e19730c248f1](https://doi.org/10.4121/uuid:d06aff4b-79f0-45e6-8ec8-e19730c248f1)). Interactive dashboard content will be added separately once completed.
