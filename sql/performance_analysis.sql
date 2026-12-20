\set ON_ERROR_STOP on

BEGIN;

SET TIME ZONE 'UTC';

CREATE TABLE public.item_metrics AS
WITH event_signals AS (
    SELECT
        e.case_id,
        BOOL_OR(
            e.activity IN (
                'Change Price',
                'Change Quantity',
                'Cancel Goods Receipt',
                'Cancel Invoice Receipt',
                'Remove Payment Block'
            )
            AND e.event_time IN (h.created_at, h.first_clear)
        ) AS first_clear_boundary_tie,
        COUNT(*) FILTER (
            WHERE e.event_time > h.created_at
                AND e.event_time < h.first_clear
                AND e.activity = 'Change Price'
        ) AS alt_change_price_n,
        COUNT(*) FILTER (
            WHERE e.event_time > h.created_at
                AND e.event_time < h.first_clear
                AND e.activity = 'Change Quantity'
        ) AS alt_change_quantity_n,
        COUNT(*) FILTER (
            WHERE e.event_time > h.created_at
                AND e.event_time < h.first_clear
                AND e.activity = 'Cancel Goods Receipt'
        ) AS alt_cancel_goods_receipt_n,
        COUNT(*) FILTER (
            WHERE e.event_time > h.created_at
                AND e.event_time < h.first_clear
                AND e.activity = 'Cancel Invoice Receipt'
        ) AS alt_cancel_invoice_receipt_n,
        COUNT(*) FILTER (
            WHERE e.event_time > h.created_at
                AND e.event_time < h.first_clear
                AND e.activity = 'Remove Payment Block'
        ) AS alt_block_removal_n,
        COUNT(*) FILTER (
            WHERE h.window_eligible
                AND e.event_time > h.created_at
                AND e.event_time < h.last_clear
                AND e.activity IN (
                    'Change Price',
                    'Change Quantity',
                    'Cancel Goods Receipt',
                    'Cancel Invoice Receipt'
                )
                AND h.first_invoice IS NOT NULL
                AND e.event_time < h.first_invoice
        ) AS corr_before_invoice_n,
        COUNT(*) FILTER (
            WHERE h.window_eligible
                AND e.event_time > h.created_at
                AND e.event_time < h.last_clear
                AND e.activity IN (
                    'Change Price',
                    'Change Quantity',
                    'Cancel Goods Receipt',
                    'Cancel Invoice Receipt'
                )
                AND h.first_invoice IS NOT NULL
                AND e.event_time = h.first_invoice
        ) AS corr_at_invoice_n,
        COUNT(*) FILTER (
            WHERE h.window_eligible
                AND e.event_time > h.created_at
                AND e.event_time < h.last_clear
                AND e.activity IN (
                    'Change Price',
                    'Change Quantity',
                    'Cancel Goods Receipt',
                    'Cancel Invoice Receipt'
                )
                AND h.first_invoice IS NOT NULL
                AND e.event_time > h.first_invoice
        ) AS corr_after_invoice_n,
        COUNT(*) FILTER (
            WHERE h.window_eligible
                AND e.event_time > h.created_at
                AND e.event_time < h.last_clear
                AND e.activity IN (
                    'Change Price',
                    'Change Quantity',
                    'Cancel Goods Receipt',
                    'Cancel Invoice Receipt'
                )
                AND h.first_invoice IS NULL
        ) AS corr_missing_invoice_n
    FROM public.events e
    JOIN public.item_history h USING (case_id)
    WHERE h.strict_eligible
    GROUP BY e.case_id
),
prepared AS (
    SELECT
        h.case_id,
        h.document_id,
        h.item_id,
        h.workflow,
        h.item_type,
        h.vendor_id,
        h.spend_area,
        h.company,
        h.source,
        h.event_count,
        h.creation_count,
        h.receipt_count,
        h.invoice_count,
        h.clearing_count,
        h.created_at,
        h.first_gr,
        h.first_invoice,
        h.first_clear,
        h.last_clear,
        h.creation_raw_time,
        h.created_month,
        h.missing_activity_count,
        h.missing_timestamp_count,
        h.has_timestamp_tie,
        h.boundary_tie,
        h.path_status,
        h.process_path,
        h.exclusion_reason,
        h.strict_eligible,
        h.window_eligible,
        f.allowed_repeat_n,
        f.outside_event_n,
        f.strict_pass,
        f.ftr_reason,
        r.inside_window_event_n,
        r.outside_window_event_n,
        r.change_price_n,
        r.change_quantity_n,
        r.cancel_goods_receipt_n,
        r.cancel_invoice_receipt_n,
        r.outside_window_correction_n,
        r.block_removal_n,
        r.outside_window_block_n,
        r.window_receipt_n,
        r.window_invoice_n,
        r.correction_n,
        r.type_n,
        r.has_repeat,
        r.block_removed,
        r.correction_free,
        r.correction_group,
        r.full_history_repeated_receipt,
        r.full_history_repeated_invoice,
        r.full_history_block_removal,
        r.other_strict_failure_signal,
        r.invoice_before_gr,
        r.clear_before_gr,
        r.clear_before_invoice,
        CASE
            WHEN h.strict_eligible
                THEN EXTRACT(EPOCH FROM (h.last_clear - h.created_at)) / 86400.0
        END AS elapsed_days,
        CASE
            WHEN h.window_eligible
                THEN EXTRACT(EPOCH FROM (h.last_clear - h.created_at)) / 86400.0
        END AS window_days,
        CASE
            WHEN h.workflow IN ('A', 'B', 'D')
                AND h.creation_count = 1
                AND h.created_at IS NOT NULL
                AND h.first_gr IS NOT NULL
                AND h.missing_timestamp_count = 0
                AND h.first_gr >= h.created_at
                THEN EXTRACT(EPOCH FROM (h.first_gr - h.created_at)) / 86400.0
        END AS receipt_days,
        CASE
            WHEN h.workflow IN ('A', 'B', 'C')
                AND h.first_invoice IS NOT NULL
                AND h.first_clear IS NOT NULL
                AND h.missing_timestamp_count = 0
                AND h.first_clear >= h.first_invoice
                THEN EXTRACT(EPOCH FROM (h.first_clear - h.first_invoice)) / 86400.0
        END AS invoice_days,
        CASE
            WHEN h.strict_eligible THEN es.first_clear_boundary_tie
        END AS first_clear_boundary_tie,
        (
            h.strict_eligible
            AND h.first_clear > h.created_at
            AND NOT COALESCE(es.first_clear_boundary_tie, TRUE)
        ) AS first_clear_window_eligible,
        es.alt_change_price_n,
        es.alt_change_quantity_n,
        es.alt_cancel_goods_receipt_n,
        es.alt_cancel_invoice_receipt_n,
        es.alt_block_removal_n,
        CASE WHEN h.window_eligible THEN es.corr_before_invoice_n END
            AS correction_before_invoice_n,
        CASE WHEN h.window_eligible THEN es.corr_at_invoice_n END
            AS correction_at_invoice_n,
        CASE WHEN h.window_eligible THEN es.corr_after_invoice_n END
            AS correction_after_invoice_n,
        CASE WHEN h.window_eligible THEN es.corr_missing_invoice_n END
            AS correction_missing_invoice_n
    FROM public.item_history h
    LEFT JOIN public.item_ftr f USING (case_id)
    LEFT JOIN public.item_rework r USING (case_id)
    LEFT JOIN event_signals es USING (case_id)
)
SELECT
    case_id,
    document_id,
    item_id,
    workflow,
    item_type,
    vendor_id,
    spend_area,
    company,
    source,
    event_count,
    creation_count,
    receipt_count,
    invoice_count,
    clearing_count,
    created_at,
    first_gr,
    first_invoice,
    first_clear,
    last_clear,
    creation_raw_time,
    created_month,
    missing_activity_count,
    missing_timestamp_count,
    has_timestamp_tie,
    boundary_tie,
    path_status,
    process_path,
    exclusion_reason,
    strict_eligible,
    window_eligible,
    allowed_repeat_n,
    outside_event_n,
    strict_pass,
    ftr_reason,
    inside_window_event_n,
    outside_window_event_n,
    change_price_n,
    change_quantity_n,
    cancel_goods_receipt_n,
    cancel_invoice_receipt_n,
    outside_window_correction_n,
    block_removal_n,
    outside_window_block_n,
    window_receipt_n,
    window_invoice_n,
    correction_n,
    type_n,
    has_repeat,
    block_removed,
    correction_free,
    correction_group,
    full_history_repeated_receipt,
    full_history_repeated_invoice,
    full_history_block_removal,
    other_strict_failure_signal,
    invoice_before_gr,
    clear_before_gr,
    clear_before_invoice,
    elapsed_days,
    window_days,
    receipt_days,
    invoice_days,
    first_clear_boundary_tie,
    first_clear_window_eligible,
    CASE
        WHEN first_clear_window_eligible
            THEN EXTRACT(EPOCH FROM (first_clear - created_at)) / 86400.0
    END AS first_clear_window_days,
    CASE WHEN first_clear_window_eligible THEN alt_change_price_n END
        AS first_clear_change_price_n,
    CASE WHEN first_clear_window_eligible THEN alt_change_quantity_n END
        AS first_clear_change_quantity_n,
    CASE WHEN first_clear_window_eligible THEN alt_cancel_goods_receipt_n END
        AS first_clear_cancel_goods_receipt_n,
    CASE WHEN first_clear_window_eligible THEN alt_cancel_invoice_receipt_n END
        AS first_clear_cancel_invoice_receipt_n,
    CASE WHEN first_clear_window_eligible THEN alt_block_removal_n END
        AS first_clear_block_removal_n,
    correction_before_invoice_n,
    correction_at_invoice_n,
    correction_after_invoice_n,
    correction_missing_invoice_n
FROM prepared;

ALTER TABLE public.item_metrics
    ADD PRIMARY KEY (case_id),
    ADD FOREIGN KEY (case_id) REFERENCES public.item_history(case_id),
    ALTER COLUMN strict_eligible SET NOT NULL,
    ALTER COLUMN window_eligible SET NOT NULL,
    ALTER COLUMN first_clear_window_eligible SET NOT NULL;

CREATE TABLE public.item_pair_gaps AS
WITH timed_events AS (
    SELECT
        e.case_id,
        e.activity,
        e.event_time,
        e.event_position,
        COUNT(*) OVER (
            PARTITION BY e.case_id, e.event_time
        ) AS tie_count
    FROM public.events e
    JOIN public.item_history h USING (case_id)
    WHERE h.window_eligible
        AND e.event_time BETWEEN h.created_at
            AND h.last_clear
),
adjacent_events AS (
    SELECT
        *,
        LEAD(activity) OVER event_order AS next_activity,
        LEAD(event_time) OVER event_order AS next_time,
        LEAD(tie_count) OVER event_order AS next_tie_count
    FROM timed_events
    WINDOW event_order AS (
        PARTITION BY case_id
        ORDER BY event_time, event_position
    )
),
gaps AS (
    SELECT
        case_id,
        activity || ' -> ' || next_activity AS pair,
        EXTRACT(EPOCH FROM (next_time - event_time))
            AS gap_seconds,
        tie_count = 1 AND next_tie_count = 1
            AS usable
    FROM adjacent_events
    WHERE next_time IS NOT NULL
)
SELECT
    case_id,
    pair,
    COALESCE(SUM(gap_seconds) FILTER (WHERE usable), 0) AS usable_seconds,
    COUNT(*) FILTER (WHERE usable) AS usable_count,
    COALESCE(SUM(gap_seconds) FILTER (WHERE NOT usable), 0) AS excluded_seconds,
    COUNT(*) FILTER (WHERE NOT usable) AS excluded_count,
    (PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY gap_seconds)
        FILTER (WHERE usable)) / 86400.0 AS median_days
FROM gaps
GROUP BY case_id, pair;

ALTER TABLE public.item_pair_gaps
    ADD PRIMARY KEY (case_id, pair),
    ADD FOREIGN KEY (case_id) REFERENCES public.item_metrics(case_id),
    ALTER COLUMN pair SET NOT NULL,
    ALTER COLUMN usable_seconds SET NOT NULL,
    ALTER COLUMN usable_count SET NOT NULL,
    ALTER COLUMN excluded_seconds SET NOT NULL,
    ALTER COLUMN excluded_count SET NOT NULL,
    ADD CHECK (usable_seconds >= 0 AND excluded_seconds >= 0),
    ADD CHECK (usable_count >= 0 AND excluded_count >= 0),
    ADD CHECK (usable_count + excluded_count > 0),
    ADD CHECK (
        (usable_count = 0 AND median_days IS NULL)
        OR (usable_count > 0 AND median_days IS NOT NULL AND median_days >= 0)
    );

DO $$
BEGIN
    IF (SELECT COUNT(*) FROM public.item_metrics) <> 251734
        OR (SELECT COUNT(*) FROM public.item_metrics WHERE strict_eligible) <> 183627
        OR (SELECT COUNT(*) FROM public.item_metrics WHERE window_eligible) <> 183443
        OR EXISTS (
            SELECT 1
            FROM public.item_metrics m
            LEFT JOIN (SELECT DISTINCT case_id FROM public.item_pair_gaps) g USING (case_id)
            WHERE m.window_eligible IS DISTINCT FROM (g.case_id IS NOT NULL)
        )
        OR EXISTS (
            SELECT 1
            FROM public.item_metrics
            WHERE window_eligible
                AND (
                    correction_before_invoice_n
                    + correction_at_invoice_n
                    + correction_after_invoice_n
                    + correction_missing_invoice_n
                ) IS DISTINCT FROM correction_n
        )
        OR EXISTS (
            SELECT 1
            FROM public.item_metrics m
            JOIN (
                SELECT
                    case_id,
                    SUM(usable_seconds + excluded_seconds) AS total_gap_seconds
                FROM public.item_pair_gaps
                GROUP BY case_id
            ) g USING (case_id)
            WHERE g.total_gap_seconds IS DISTINCT FROM EXTRACT(EPOCH FROM (m.last_clear - m.created_at))
        )
    THEN
        RAISE EXCEPTION 'Processing performance reconciliation failed';
    END IF;
END $$;

SELECT
    COALESCE(w.workflow, 'Total') AS workflow,
    COUNT(m.case_id) AS all_items,
    COUNT(*) FILTER (WHERE m.strict_eligible) AS strict_eligible_items,
    COUNT(*) FILTER (WHERE m.window_eligible) AS window_eligible_items,
    ROUND(
        (PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY m.window_days))::numeric,
        1
    ) AS median_window_days,
    ROUND(
        (PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY m.window_days))::numeric,
        1
    ) AS p90_window_days
FROM (VALUES ('A'), ('B'), ('C'), ('D'), ('unresolved')) w(workflow)
LEFT JOIN public.item_metrics m ON m.workflow = w.workflow
GROUP BY GROUPING SETS ((w.workflow), ())
ORDER BY CASE WHEN COALESCE(w.workflow, 'Total') = 'Total' THEN 1 ELSE 0 END, w.workflow;

SELECT
    w.workflow,
    w.workflow IN ('A', 'B', 'D') AS receipt_applicable,
    COUNT(m.receipt_days) AS receipt_valid_n,
    COUNT(*) FILTER (WHERE w.workflow IN ('A', 'B', 'D') AND m.receipt_days IS NULL)
        AS receipt_excluded_n,
    ROUND(
        (PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY m.receipt_days))::numeric,
        1
    ) AS receipt_median_days,
    ROUND(
        (PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY m.receipt_days))::numeric,
        1
    ) AS receipt_p90_days,
    w.workflow IN ('A', 'B', 'C') AS invoice_applicable,
    COUNT(m.invoice_days) AS invoice_valid_n,
    COUNT(*) FILTER (WHERE w.workflow IN ('A', 'B', 'C') AND m.invoice_days IS NULL)
        AS invoice_excluded_n,
    ROUND(
        (PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY m.invoice_days))::numeric,
        1
    ) AS invoice_median_days,
    ROUND(
        (PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY m.invoice_days))::numeric,
        1
    ) AS invoice_p90_days
FROM (VALUES ('A'), ('B'), ('C'), ('D'), ('unresolved')) w(workflow)
LEFT JOIN public.item_metrics m ON m.workflow = w.workflow
GROUP BY w.workflow
ORDER BY w.workflow;

SELECT
    workflow,
    correction_group,
    COUNT(*) AS item_count,
    COUNT(DISTINCT document_id) AS distinct_document_count,
    ROUND((PERCENTILE_CONT(0.25) WITHIN GROUP (ORDER BY window_days))::numeric, 1)
        AS q1_days,
    ROUND((PERCENTILE_CONT(0.50) WITHIN GROUP (ORDER BY window_days))::numeric, 1)
        AS median_days,
    ROUND((PERCENTILE_CONT(0.75) WITHIN GROUP (ORDER BY window_days))::numeric, 1)
        AS q3_days,
    ROUND(
        (
            PERCENTILE_CONT(0.75) WITHIN GROUP (ORDER BY window_days)
            - PERCENTILE_CONT(0.25) WITHIN GROUP (ORDER BY window_days)
        )::numeric,
        1
    ) AS iqr_days,
    ROUND((PERCENTILE_CONT(0.90) WITHIN GROUP (ORDER BY window_days))::numeric, 1)
        AS p90_days
FROM public.item_metrics
WHERE window_eligible
GROUP BY workflow, correction_group
ORDER BY workflow,
    CASE correction_group
        WHEN 'none' THEN 1
        WHEN 'one_event' THEN 2
        WHEN 'repeated_single_type' THEN 3
        ELSE 4
    END;

WITH pair_stats AS (
    SELECT
        m.workflow,
        g.pair,
        COUNT(*) FILTER (WHERE g.usable_count > 0) AS contributing_items,
        SUM(g.usable_count) AS usable_transitions,
        SUM(g.excluded_count) AS excluded_transitions,
        SUM(g.usable_seconds) AS usable_seconds,
        SUM(g.excluded_seconds) AS excluded_seconds,
        ROUND((PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY g.median_days))::numeric, 1)
            AS median_days,
        ROUND((PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY g.median_days))::numeric, 1)
            AS p90_days,
        SUM(g.usable_seconds)
            / NULLIF(SUM(SUM(g.usable_seconds)) OVER (PARTITION BY m.workflow), 0)
            AS waiting_share
    FROM public.item_pair_gaps g
    JOIN public.item_metrics m USING (case_id)
    GROUP BY m.workflow, g.pair
),
ranked_pairs AS (
    SELECT
        *,
        ROW_NUMBER() OVER (
            PARTITION BY workflow
            ORDER BY waiting_share DESC NULLS LAST, pair
        ) AS pair_rank
    FROM pair_stats
    WHERE usable_transitions > 0
)
SELECT
    workflow,
    pair_rank,
    pair,
    contributing_items,
    usable_transitions,
    excluded_transitions,
    usable_seconds,
    excluded_seconds,
    median_days,
    p90_days,
    ROUND((100.0 * waiting_share)::numeric, 2) AS waiting_share_pct
FROM ranked_pairs
WHERE pair_rank <= 5
ORDER BY workflow, pair_rank;

SELECT
    COALESCE(w.workflow, 'Total') AS workflow,
    COUNT(*) FILTER (WHERE m.window_eligible) AS main_window_eligible,
    COUNT(*) FILTER (WHERE m.first_clear_window_eligible) AS first_clear_window_eligible,
    COUNT(*) FILTER (WHERE m.window_eligible AND m.first_clear_window_eligible)
        AS eligible_under_both,
    COUNT(*) FILTER (WHERE m.window_eligible AND NOT m.first_clear_window_eligible)
        AS lost_from_main_window,
    COUNT(*) FILTER (WHERE NOT m.window_eligible AND m.first_clear_window_eligible)
        AS newly_eligible_alt_window
FROM (VALUES ('A'), ('B'), ('C'), ('D'), ('unresolved')) w(workflow)
LEFT JOIN public.item_metrics m ON m.workflow = w.workflow
GROUP BY GROUPING SETS ((w.workflow), ())
ORDER BY CASE WHEN COALESCE(w.workflow, 'Total') = 'Total' THEN 1 ELSE 0 END, w.workflow;

COMMIT;
