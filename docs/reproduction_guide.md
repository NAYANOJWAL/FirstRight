# Reproduction Guide

Follow these steps in order to reproduce the extraction, database tables, CSV exports, exploratory notebook, summary CSVs, figures, and Excel review workbook.

## Tested environment

| Tool | Tested Version | Purpose |
|---|---|---|
| Python | 3.11.9 | `.venv` virtual environment; package versions in [requirements.txt](../requirements.txt) |
| PostgreSQL | 18.6 | Local database server and `psql` client (session timezone UTC) |
| Microsoft Excel Desktop | 16.0.20625.20232 | Native PivotTable (`quality_pivot`), formula calculation, Data Validation |
| Power BI Desktop | 2.138.1452.0 | Installed; report implementation and PDF export pending |

Set up Python and verify installed dependencies on Windows:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m pip check
```

## 1. Obtain the source dataset

Download and extract the complete original BPI Challenge 2019 XES event log using [data_source.md](../data/data_source.md). Keep raw XES files, CSV extracts, and working files outside version control in local folders you choose. Ensure output parent directories exist before running commands, and replace every `<...>` placeholder below with your actual local file paths.

## 2. Extract raw CSVs from XES

Check CLI usage with `python src/prepare_data.py --help`, then extract items, events, and the quality check:

```powershell
python src/prepare_data.py "<xes_file>" "<items_csv>" "<events_csv>" "<quality_csv>"
```

`<items_csv>` receives 251,734 item rows, `<events_csv>` receives 1,595,923 event rows, and `<quality_csv>` receives 33 validation rows. All input, output, and `.tmp` paths must be distinct.

## 3. Create database, load staging tables, and run SQL scripts

Create a fresh database via `psql` connected to the `postgres` maintenance database using a valid local PostgreSQL account (never overwrite an existing production database; omit `-w` if your account prompts for a password instead of using local non-interactive authentication):

```powershell
psql -X -v ON_ERROR_STOP=1 -U "<pg_user>" -d postgres -c "CREATE DATABASE <database_name>;"
```

`sql/create_tables.sql` creates `public.raw_items` and `public.raw_events` without loading files. Run it together with both client-side `\copy` commands in a single transaction, substituting literal forward-slash CSV paths:

```powershell
psql -X -v ON_ERROR_STOP=1 --single-transaction -U "<pg_user>" -d "<database_name>" `
  -f sql/create_tables.sql `
  -c "\copy public.raw_items FROM '<items_csv>' WITH (FORMAT csv, HEADER true, ENCODING 'UTF8')" `
  -c "\copy public.raw_events FROM '<events_csv>' WITH (FORMAT csv, HEADER true, ENCODING 'UTF8')"
```

Run the remaining five SQL scripts in exact order once loading succeeds:

```powershell
psql -X -v ON_ERROR_STOP=1 -U "<pg_user>" -d "<database_name>" -f sql/prepare_data.sql
psql -X -v ON_ERROR_STOP=1 -U "<pg_user>" -d "<database_name>" -f sql/process_analysis.sql
psql -X -v ON_ERROR_STOP=1 -U "<pg_user>" -d "<database_name>" -f sql/ftr_analysis.sql
psql -X -v ON_ERROR_STOP=1 -U "<pg_user>" -d "<database_name>" -f sql/rework_analysis.sql
psql -X -v ON_ERROR_STOP=1 -U "<pg_user>" -d "<database_name>" -f sql/performance_analysis.sql
```

## 4. Export analytical CSVs

Connect interactively to `<database_name>` using your valid local account:

```powershell
psql -X -v ON_ERROR_STOP=1 -U "<pg_user>" -d "<database_name>"
```

At the `psql` prompt, set UTC and full floating-point precision, then export the three core analytical tables with substituted `<export_dir>` paths:

```sql
SET TIME ZONE 'UTC';
SET DATESTYLE TO ISO, YMD;
SET extra_float_digits = 3;

\copy (SELECT * FROM public.item_metrics ORDER BY case_id COLLATE "C") TO '<export_dir>/item_metrics.csv' WITH (FORMAT CSV, HEADER TRUE, ENCODING 'UTF8')
\copy (SELECT * FROM public.item_pair_gaps ORDER BY case_id COLLATE "C", pair COLLATE "C") TO '<export_dir>/item_pair_gaps.csv' WITH (FORMAT CSV, HEADER TRUE, ENCODING 'UTF8')
\copy (SELECT * FROM public.item_corrections ORDER BY case_id COLLATE "C", correction_type COLLATE "C") TO '<export_dir>/item_corrections.csv' WITH (FORMAT CSV, HEADER TRUE, ENCODING 'UTF8')
```

There is no stored `activity_summary` database table. Because `psql`'s `\copy` does not accept bare multiline SQL without line continuations, use standard PostgreSQL `COPY (...) TO STDOUT` followed immediately on the next line by `\g` (with no semicolon between `COPY` and `\g`, per [PostgreSQL 18 psql documentation](https://www.postgresql.org/docs/18/app-psql.html)):

```sql
COPY (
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
) TO STDOUT WITH (FORMAT CSV, HEADER TRUE, ENCODING 'UTF8')
\g '<export_dir>/activity_summary.csv'
```

## 5. Run the exploratory notebook

Set `PROCUREMENT_EXPORT_DIR` in PowerShell inside the active `.venv`, launch JupyterLab, open `notebooks/exploratory_analysis.ipynb`, select the `.venv` kernel, and choose Restart Kernel and Run All Cells:

```powershell
$env:PROCUREMENT_EXPORT_DIR = "<export_dir>"
jupyter lab
```

## 6. Generate public result tables and figures

Run statistical and payment-block comparisons first so the three supplementary CSVs exist in `results/tables` before generating figures:

```powershell
python src/statistical_analysis.py "<export_dir>/item_metrics.csv" results/tables
python src/payment_block_analysis.py "<export_dir>/item_metrics.csv" results/tables
python src/generate_results.py "<export_dir>/item_metrics.csv" results/tables "<evidence_csv>" --quality-csv "<quality_csv>" --pair-gaps-csv "<export_dir>/item_pair_gaps.csv" --figures-dir results/figures
```

Keep `<evidence_csv>` outside public folders and Git. `src/generate_results.py` does not build the Excel workbook.

## 7. Rebuild or refresh the Excel workbook

[excel/procurement_quality_review.xlsx](../excel/procurement_quality_review.xlsx) has no live PostgreSQL connection; clicking Refresh in Excel updates the PivotTable from the in-sheet `quality` table, not directly from PostgreSQL.

### Preparing or updating aggregate inputs

1. **`quality_summary` (`quality` at `A25:G452` and `quality_pivot` at `A3`)**: Extract 427 grouped rows for table `quality`:

```sql
SELECT
    workflow,
    spend_area,
    TO_CHAR(created_month, 'YYYY-MM') AS created_month,
    COUNT(*) AS window_n,
    COUNT(*) FILTER (WHERE strict_pass) AS strict_pass_n,
    COUNT(*) FILTER (WHERE correction_free) AS correction_free_n,
    COUNT(*) FILTER (WHERE correction_n > 0) AS affected_n
FROM public.item_metrics
WHERE window_eligible
GROUP BY workflow, spend_area, created_month
ORDER BY workflow, spend_area, created_month;
```

   When rebuilding `quality_pivot` from named table `quality`, add Report Filters `created_month` and `spend_area`, Row field `workflow`, and Value fields (all Sum, formatted `#,##0` with Values across Columns): `window_n`, `strict_pass_n`, `correction_free_n`, and `affected_n`. In `F7:H10`, add the three percentage formulas alongside the pivot table:
   - Strict FTR (`F7:F10`): `=IF(OR($A7="",$B7=0),"",C7/$B7)`
   - Correction-free rate (`G7:G10`): `=IF(OR($A7="",$B7=0),"",D7/$B7)`
   - Affected rate (`H7:H10`): `=IF(OR($A7="",$B7=0),"",E7/$B7)`

2. **`supplier_review` (`suppliers` at `A4:J2216`)**: Replace source `vendor_id` values with deterministic anonymous supplier labels before populating the workbook (`1,975` sorted distinct known vendors across all `251,734` items mapped to `supplier_000001`..`supplier_001975`). Compute window-eligible counts (`2,212` rows, leaving peer counts blank for unattributed spend areas or `'unknown'` vendors):

```sql
WITH vendor_map AS (
    SELECT
        vendor_id,
        'supplier_' || LPAD(ROW_NUMBER() OVER (ORDER BY vendor_id)::text, 6, '0') AS supplier_label
    FROM (
        SELECT DISTINCT vendor_id
        FROM public.item_metrics
        WHERE vendor_id <> 'unknown'
    ) known
),
grp AS (
    SELECT workflow, spend_area, vendor_id,
           COUNT(*) FILTER (WHERE correction_n > 0) AS affected,
           COUNT(*) AS eligible
    FROM public.item_metrics
    WHERE window_eligible
    GROUP BY workflow, spend_area, vendor_id
),
tot AS (
    SELECT workflow, spend_area,
           SUM(affected) AS tot_aff,
           SUM(eligible) AS tot_elig
    FROM grp
    WHERE spend_area NOT IN ('unknown', 'Spend Area Unidentified')
      AND vendor_id <> 'unknown'
    GROUP BY workflow, spend_area
)
SELECT g.workflow, g.spend_area,
       COALESCE(m.supplier_label, 'unknown') AS vendor_id,
       g.affected, g.eligible,
       CASE WHEN g.spend_area IN ('unknown', 'Spend Area Unidentified') OR g.vendor_id = 'unknown' THEN NULL
            ELSE (t.tot_aff - g.affected) END AS peer_affected,
       CASE WHEN g.spend_area IN ('unknown', 'Spend Area Unidentified') OR g.vendor_id = 'unknown' THEN NULL
            ELSE (t.tot_elig - g.eligible) END AS peer_eligible
FROM grp g
LEFT JOIN vendor_map m ON g.vendor_id = m.vendor_id
LEFT JOIN tot t ON g.workflow = t.workflow AND g.spend_area = t.spend_area
ORDER BY g.workflow, g.spend_area, COALESCE(m.supplier_label, 'unknown');
```

   Populate the three calculated columns in `suppliers` using:
   - `rate`: `=IF([@eligible]=0,"",[@affected]/[@eligible])`
   - `peer_rate`: `=IF(OR([@peer_eligible]="",[@peer_eligible]=0),"",[@peer_affected]/[@peer_eligible])`
   - `gap_pp`: `=IF(OR([@rate]="",[@peer_rate]=""),"",100*([@rate]-[@peer_rate]))`

3. **`rework_review` (`review` at `A4:X27`)**: Populate the 23 selected findings from `results/tables/management_review.csv` with amber formatting on the six small-denominator (`<= 2`) and two `mixed_direction` rows.
4. **`action_tracker` (`actions` at `A4:E27`)**: Link `issue_id` values with `=XLOOKUP([@issue_id],review[issue_id],review[owner],"Check ID")` and `review[next_check]`, plus a Stop list dropdown (`Open,In review,Closed`) on `status`.

### Refreshing an existing workbook safely

To update a working review copy without losing manually recorded statuses and investigation notes, paste or reload updated aggregate rows into `quality` (`quality_summary`), `suppliers` (`supplier_review`), and `review` (`rework_review`) only. Match and preserve manual `status` and `notes` entries in `action_tracker` by `issue_id` (rather than assuming row position never shifts), then run **Data -> Refresh All** so `quality_pivot` (bound to table `quality`) updates unfiltered totals to 183,443 | 60.56% | 86.75% | 13.25%.

## 8. Power BI dashboard status

Power BI Desktop (`2.138.1452.0`) is installed, but the dashboard and PDF export remain pending and will be completed separately.

## 9. Verification checklist

Repeat runs should use a fresh database and separate output folders (no end-to-end fresh rerun was executed during documentation preparation):

- Source extraction: 76,349 documents, 251,734 items, 1,595,923 events, 42 activities (all checks passing in `data_quality_summary.csv`).
- Populations: 183,627 strict eligible, 183,443 window eligible, 183,023 first-clearing eligible, 14,498 consignment, 0 unresolved.
- Quality & time: Strict FTR 60.50%, Common FTR 60.56%, Correction-free 86.75%, Affected 24,310, Events 32,785 (1.35 intensity), Median window 77.6 days, P90 128.0 days.
- Transitions: 887,303 `item_pair_gaps` rows across 183,443 items (857,022 usable and 127,689 excluded transitions).
- Preserved blanks: Unavailable rates, durations, and peer comparisons stay blank across all 11 files in `results/tables/`.
