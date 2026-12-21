# Reproduction Guide

This guide explains how to reproduce the analytical tables, exploratory notebook outputs, figures, and Excel review workbook for the Procurement Quality and Processing Performance Analysis.

## Tested Environment

| Tool | Verified Version | Notes |
|---|---|---|
| Python | 3.11.9 | Project `.venv` virtual environment; package versions pinned in [requirements.txt](../requirements.txt) |
| PostgreSQL | 18.6 | Local server (`psql` client, session timezone `UTC`) |
| Microsoft Excel Desktop | 16.0.20625.20232 | Used for native PivotTable creation (`quality_pivot`), formula calculation, and Data Validation |
| Power BI Desktop | 2.138.1452.0 | Installed; dashboard `.pbix` implementation and PDF export are pending |

### Python Environment Setup

On Windows with Python 3.11 installed:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m pip check
```

## Dataset Acquisition

Follow [data_source.md](../data/data_source.md) to download and extract the complete original BPI Challenge 2019 XES event log from 4TU.ResearchData. Keep the raw `.xes` file and all private intermediate exports outside Git tracking (use a separate local data directory chosen for your machine). Parent directories for output arguments must already exist before running Python or SQL export commands.

## Execution Sequence

Substitute your actual local file paths for every quoted `<...>` placeholder before running commands.

### 1. Streaming XES Extraction

Verify parser arguments with `python src/prepare_data.py --help`, then extract the raw XES file:

```powershell
python src/prepare_data.py "<xes_file>" "<items_csv>" "<events_csv>" "<quality_csv>"
```

- `<xes_file>`: Extracted original BPI Challenge 2019 XES file.
- `<items_csv>`: Destination CSV path for raw purchase items (`251,734` rows expected).
- `<events_csv>`: Destination CSV path for raw purchase events (`1,595,923` rows expected).
- `<quality_csv>`: Destination CSV path for the extraction data-quality summary (`33` rows expected).

All four paths and their `.tmp` staging filenames must be distinct, and parent folders must already exist.

### 2. Database Creation and Ordered SQL Execution

For a clean reproduction, create a new empty database (do not overwrite an existing production database):

```powershell
createdb "<database_name>"
```

`sql/create_tables.sql` defines `public.raw_items` and `public.raw_events` without hardcoded CSV paths. Load both staging files in the same single transaction right after creating the staging tables by replacing `<items_csv>` and `<events_csv>` with real forward-slash file paths:

```powershell
psql -X -w -v ON_ERROR_STOP=1 --single-transaction -d "<database_name>" `
  -f sql/create_tables.sql `
  -c "\copy public.raw_items FROM '<items_csv>' WITH (FORMAT csv, HEADER true, ENCODING 'UTF8')" `
  -c "\copy public.raw_events FROM '<events_csv>' WITH (FORMAT csv, HEADER true, ENCODING 'UTF8')"
```

Note: `\copy` requires literal substituted filenames (no unexpanded shell variables inside quotes). Wait for confirmation before executing the five analytical SQL scripts in exact order:

```powershell
psql -X -w -v ON_ERROR_STOP=1 -d "<database_name>" -f sql/prepare_data.sql
psql -X -w -v ON_ERROR_STOP=1 -d "<database_name>" -f sql/process_analysis.sql
psql -X -w -v ON_ERROR_STOP=1 -d "<database_name>" -f sql/ftr_analysis.sql
psql -X -w -v ON_ERROR_STOP=1 -d "<database_name>" -f sql/rework_analysis.sql
psql -X -w -v ON_ERROR_STOP=1 -d "<database_name>" -f sql/performance_analysis.sql
```

### 3. Analytical CSV Exports

Export the four sorted CSV files with consistent `UTC`, ISO `YMD`, and full numeric precision (`extra_float_digits = 3`). Substitute `<export_dir>` with your existing export folder path:

```sql
SET TIME ZONE 'UTC';
SET DATESTYLE TO ISO, YMD;
SET extra_float_digits = 3;

\copy (SELECT * FROM public.item_metrics ORDER BY case_id COLLATE "C") TO '<export_dir>/item_metrics.csv' WITH (FORMAT CSV, HEADER TRUE, ENCODING 'UTF8')

\copy (SELECT * FROM public.item_pair_gaps ORDER BY case_id COLLATE "C", pair COLLATE "C") TO '<export_dir>/item_pair_gaps.csv' WITH (FORMAT CSV, HEADER TRUE, ENCODING 'UTF8')

\copy (SELECT * FROM public.item_corrections ORDER BY case_id COLLATE "C", correction_type COLLATE "C") TO '<export_dir>/item_corrections.csv' WITH (FORMAT CSV, HEADER TRUE, ENCODING 'UTF8')
```

There is no stored `activity_summary` database table; reproduce `<export_dir>/activity_summary.csv` (`103` rows, `11` columns) using this aggregation query over `events`, `items`, `item_history`, `activity_dictionary`, and `ftr_activity_counts`:

```sql
\copy (
    WITH all_act AS (
        SELECT
            i.workflow,
            e.activity,
            COUNT(*) AS all_event_n,
            COUNT(DISTINCT e.case_id) AS all_item_n
        FROM public.events e
        JOIN public.items i USING (case_id)
        GROUP BY i.workflow, e.activity
    ),
    strict_act AS (
        SELECT
            h.workflow,
            c.activity,
            SUM(c.event_n)::bigint AS strict_event_n,
            COUNT(*)::bigint AS strict_item_n,
            SUM(c.allowed_repeat_n)::bigint AS allowed_repeat_n,
            COUNT(*) FILTER (WHERE c.allowed_repeat_n > 0) AS repeated_item_n,
            SUM(c.outside_event_n)::bigint AS outside_event_n,
            COUNT(*) FILTER (WHERE c.outside_event_n > 0) AS outside_item_n
        FROM public.ftr_activity_counts c
        JOIN public.item_history h USING (case_id)
        GROUP BY h.workflow, c.activity
    )
    SELECT
        a.workflow,
        a.activity,
        d.is_allowed,
        a.all_event_n,
        a.all_item_n,
        COALESCE(s.strict_event_n, 0) AS strict_event_n,
        COALESCE(s.strict_item_n, 0) AS strict_item_n,
        COALESCE(s.allowed_repeat_n, 0) AS allowed_repeat_n,
        COALESCE(s.repeated_item_n, 0) AS repeated_item_n,
        COALESCE(s.outside_event_n, 0) AS outside_event_n,
        COALESCE(s.outside_item_n, 0) AS outside_item_n
    FROM all_act a
    JOIN public.activity_dictionary d
        ON a.activity = d.source_activity
    LEFT JOIN strict_act s
        ON a.workflow = s.workflow AND a.activity = s.activity
    ORDER BY a.workflow COLLATE "C", a.activity COLLATE "C"
) TO '<export_dir>/activity_summary.csv' WITH (FORMAT CSV, HEADER TRUE, ENCODING 'UTF8')
```

### 4. Exploratory Notebook

Set `PROCUREMENT_EXPORT_DIR` in Windows PowerShell before launching JupyterLab (keep `.venv` active):

```powershell
$env:PROCUREMENT_EXPORT_DIR = "<export_dir>"
jupyter lab
```

Open `notebooks/exploratory_analysis.ipynb`, select the `.venv` Python kernel, and choose **Kernel -> Restart Kernel and Run All Cells**.

### 5. Statistical and Payment-Block Analyses

Run both scripts before figure generation so supplementary tables (`statistical_comparisons.csv`, `sensitivity_analysis.csv`, `payment_block_analysis.csv`) exist in `results/tables`:

```powershell
python src/statistical_analysis.py "<export_dir>/item_metrics.csv" results/tables
python src/payment_block_analysis.py "<export_dir>/item_metrics.csv" results/tables
```

### 6. Public Result Tables and Analytical Figures

Run `src/generate_results.py` to generate the remaining 8 public CSVs (`management_review.csv`, `data_quality_summary.csv`, `ftr_summary.csv`, `ftr_comparison.csv`, `rework_summary.csv`, `process_variants.csv`, `processing_time_summary.csv`, `bottleneck_summary.csv`), the private evidence register CSV (stored outside public folders), and all 8 PNG figures under `results/figures` (note: this script does not generate the Excel workbook):

```powershell
python src/generate_results.py "<export_dir>/item_metrics.csv" results/tables "<evidence_csv>" --quality-csv "<quality_csv>" --pair-gaps-csv "<export_dir>/item_pair_gaps.csv" --figures-dir results/figures
```

## Excel Management Workbook

[excel/procurement_quality_review.xlsx](../excel/procurement_quality_review.xlsx) contains four worksheets (`quality_summary`, `supplier_review`, `rework_review`, `action_tracker`) built from aggregate database queries and `results/tables/management_review.csv`:

1. **`quality_summary`**: Read-only SQL query over `public.item_metrics` (`WHERE window_eligible`) grouped by `(workflow, spend_area, TO_CHAR(created_month, 'YYYY-MM'))` populates the 427-row Excel Table `quality` starting at cell `A25`. A native Excel Desktop PivotTable (`quality_pivot`) sits at `A3:E10` (filters at `A3:B4`; row summary at `A6:E10`; `Rows`: `workflow`; `Filters`: `created_month`, `spend_area`; `Values`: Sums of `window_n`, `strict_pass_n`, `correction_free_n`, `affected_n`) sourced directly from the named table `quality`. Adjacent rate formulas (`F6:H10`) divide the summed counts on the shared population (`0.00%`).
2. **`supplier_review`**: Deterministic anonymous supplier labels (`supplier_000001`..`supplier_001975`) are assigned once by lexicographically sorting all `1,975` distinct known `vendor_id` values across all 251,734 prepared items, then aggregating the `183,443` window-eligible items into 2,212 rows (`suppliers` table). For each known supplier in a known spend area, `peer_affected` and `peer_eligible` subtract that supplier's counts from the combined known-area totals (excluding itself and leaving unattributed areas blank). Native calculated columns compute `rate`, `peer_rate`, and `gap_pp`.
3. **`rework_review`**: Contains the 23 selected rows from `results/tables/management_review.csv` (`review` table) with live `affected_rate` formulas and amber highlights on the six small-denominator (`eligible_n <= 2`) and two `mixed_direction` findings.
4. **`action_tracker`**: Maps all 23 `issue_id` keys (`actions` table) using `XLOOKUP` formulas pulling `owner` and `next_check` dynamically from `review`, plus a `Data Validation` Stop dropdown (`Open`, `In review`, `Closed`) on `status`. Keep published `status` and `notes` blank; during active team reviews, refresh source data into a staging input or updated `review` table rather than overwriting a working `action_tracker` sheet containing team statuses and notes.

## Power BI Dashboard Status

Power BI Desktop (`2.138.1452.0`) is installed, but the dashboard report implementation and PDF export are pending and will be completed separately. No Power BI DAX model or report pages have been built or tested yet.

## Verification Checklist

When repeating the complete pipeline against a fresh database and separate output directories (note: an end-to-end fresh-database rerun was not executed during documentation creation):

- [ ] **Source counts**: `76,349` documents, `251,734` items, `1,595,923` events, `42` activities (`0` failed rows in `data_quality_summary.csv`).
- [ ] **Unique keys & parity**: `251,734` non-null `case_id` values in `items` and `item_metrics`; zero orphan cases across `events`, `item_pair_gaps`, and `item_corrections`.
- [ ] **Populations**: `183,627` strict eligible, `183,443` window eligible (`183,023` first-clearing eligible), `14,498` consignment (`D`), `0` unresolved.
- [ ] **Quality & rework**: Strict FTR `60.50%` (`111,092`), Common FTR `60.56%`, Correction-free `86.75%` (`159,133`), Affected `24,310`, Correction events `32,785` (`1.35` intensity).
- [ ] **Transitions**: `887,303` pair-gap rows across all `183,443` window-eligible items (`857,022` usable transitions, `127,689` excluded transitions).
- [ ] **Result tables & missing values**: Check row counts across all 11 files in `results/tables/`, confirm `NULL`/blank preservation on unavailable cells, and verify PivotTable `quality_pivot` refreshes to `183,443 | 60.56% | 86.75% | 13.25%`.
