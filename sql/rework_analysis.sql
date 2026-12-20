\set ON_ERROR_STOP on

BEGIN;

SET TIME ZONE 'UTC';

CREATE TABLE public.item_rework AS
WITH scoped_events AS (
    SELECT
        e.case_id,
        e.activity,
        e.event_time > h.created_at AND e.event_time < h.last_clear AS in_window
    FROM public.events e
    JOIN public.item_history h USING (case_id)
    WHERE h.window_eligible
),
event_counts AS (
    SELECT
        case_id,
        COUNT(*) FILTER (WHERE in_window) AS inside_window_event_n,
        COUNT(*) FILTER (WHERE NOT in_window) AS outside_window_event_n,
        COUNT(*) FILTER (
            WHERE in_window AND activity = 'Change Price'
        ) AS change_price_n,
        COUNT(*) FILTER (
            WHERE in_window AND activity = 'Change Quantity'
        ) AS change_quantity_n,
        COUNT(*) FILTER (
            WHERE in_window AND activity = 'Cancel Goods Receipt'
        ) AS cancel_goods_receipt_n,
        COUNT(*) FILTER (
            WHERE in_window AND activity = 'Cancel Invoice Receipt'
        ) AS cancel_invoice_receipt_n,
        COUNT(*) FILTER (
            WHERE NOT in_window AND activity IN (
                'Change Price', 'Change Quantity',
                'Cancel Goods Receipt', 'Cancel Invoice Receipt'
            )
        ) AS outside_window_correction_n,
        COUNT(*) FILTER (
            WHERE in_window AND activity = 'Remove Payment Block'
        ) AS block_removal_n,
        COUNT(*) FILTER (
            WHERE NOT in_window AND activity = 'Remove Payment Block'
        ) AS outside_window_block_n,
        COUNT(*) FILTER (
            WHERE in_window AND activity = 'Record Goods Receipt'
        ) AS window_receipt_n,
        COUNT(*) FILTER (
            WHERE in_window AND activity = 'Record Invoice Receipt'
        ) AS window_invoice_n
    FROM scoped_events
    GROUP BY case_id
),
metrics AS (
    SELECT
        event_counts.*,
        change_price_n + change_quantity_n
            + cancel_goods_receipt_n + cancel_invoice_receipt_n AS correction_n,
        (change_price_n > 0)::integer + (change_quantity_n > 0)::integer
            + (cancel_goods_receipt_n > 0)::integer
            + (cancel_invoice_receipt_n > 0)::integer AS type_n,
        GREATEST(
            change_price_n, change_quantity_n,
            cancel_goods_receipt_n, cancel_invoice_receipt_n
        ) > 1 AS has_repeat,
        block_removal_n > 0 AS block_removed
    FROM event_counts
)
SELECT
    m.*,
    m.correction_n = 0 AS correction_free,
    CASE
        WHEN m.type_n > 1 THEN 'multiple_types'
        WHEN m.correction_n = 0 THEN 'none'
        WHEN m.correction_n = 1 THEN 'one_event'
        ELSE 'repeated_single_type'
    END AS correction_group,
    h.receipt_count > 1 AS full_history_repeated_receipt,
    h.invoice_count > 1 AS full_history_repeated_invoice,
    m.block_removal_n + m.outside_window_block_n > 0 AS full_history_block_removal,
    (
        f.allowed_repeat_n > GREATEST(h.receipt_count - 1, 0)
            + GREATEST(h.invoice_count - 1, 0)
        OR f.outside_event_n > m.block_removal_n + m.outside_window_block_n
    ) AS other_strict_failure_signal,
    CASE
        WHEN h.workflow = 'A' AND h.first_invoice <> h.first_gr
            THEN h.first_invoice < h.first_gr
    END AS invoice_before_gr,
    CASE
        WHEN h.workflow IN ('A', 'B') AND h.first_clear <> h.first_gr
            THEN h.first_clear < h.first_gr
    END AS clear_before_gr,
    CASE
        WHEN h.first_clear <> h.first_invoice
            THEN h.first_clear < h.first_invoice
    END AS clear_before_invoice
FROM metrics m
JOIN public.item_history h USING (case_id)
JOIN public.item_ftr f USING (case_id);

ALTER TABLE public.item_rework
    ADD PRIMARY KEY (case_id),
    ADD FOREIGN KEY (case_id) REFERENCES public.item_history(case_id),
    ALTER COLUMN correction_free SET NOT NULL,
    ALTER COLUMN correction_group SET NOT NULL,
    ADD CHECK (
        correction_group IN ('none', 'one_event', 'repeated_single_type', 'multiple_types')
    );

CREATE TABLE public.item_corrections AS
SELECT
    r.case_id,
    c.correction_type,
    c.event_n
FROM public.item_rework r
CROSS JOIN LATERAL (
    VALUES
        ('Change Price', r.change_price_n),
        ('Change Quantity', r.change_quantity_n),
        ('Cancel Goods Receipt', r.cancel_goods_receipt_n),
        ('Cancel Invoice Receipt', r.cancel_invoice_receipt_n)
) c(correction_type, event_n)
WHERE c.event_n > 0;

ALTER TABLE public.item_corrections
    ADD PRIMARY KEY (case_id, correction_type),
    ADD FOREIGN KEY (case_id) REFERENCES public.item_rework(case_id),
    ADD CHECK (event_n > 0);

DO $$
BEGIN
    IF (SELECT COUNT(*) FROM public.item_rework) <> 183443
        OR EXISTS (
            SELECT 1
            FROM public.item_history h
            LEFT JOIN public.item_rework r USING (case_id)
            WHERE h.window_eligible IS DISTINCT FROM (r.case_id IS NOT NULL)
                OR (
                    h.window_eligible
                    AND r.inside_window_event_n + r.outside_window_event_n
                        IS DISTINCT FROM h.event_count
                )
        )
        OR (SELECT COALESCE(SUM(event_n), 0) FROM public.item_corrections)
            <> (SELECT COALESCE(SUM(correction_n), 0) FROM public.item_rework)
        OR (SELECT COUNT(*) FROM public.item_corrections)
            <> (SELECT COALESCE(SUM(type_n), 0) FROM public.item_rework)
        OR EXISTS (
            SELECT 1
            FROM public.item_rework r
            JOIN public.item_ftr f USING (case_id)
            WHERE f.strict_pass AND NOT r.correction_free
        )
        OR EXISTS (
            SELECT 1
            FROM public.item_rework r
            JOIN public.item_ftr f USING (case_id)
            WHERE NOT f.strict_pass
                AND r.correction_free
                AND NOT (
                    r.full_history_repeated_receipt
                    OR r.full_history_repeated_invoice
                    OR r.full_history_block_removal
                    OR r.other_strict_failure_signal
                )
        )
    THEN
        RAISE EXCEPTION 'Correction analysis reconciliation failed';
    END IF;
END $$;

WITH summary AS (
    SELECT
        COALESCE(w.workflow, 'Total') AS workflow,
        COUNT(h.case_id) AS all_items,
        COUNT(f.case_id) AS strict_eligible_n,
        COUNT(r.case_id) AS window_n,
        COUNT(*) FILTER (
            WHERE r.case_id IS NOT NULL AND f.strict_pass
        ) AS common_strict_pass_n,
        COUNT(*) FILTER (WHERE r.correction_free) AS correction_free_n,
        COUNT(*) FILTER (WHERE r.correction_n > 0) AS affected_n,
        COALESCE(SUM(r.correction_n), 0) AS correction_events,
        COUNT(*) FILTER (WHERE r.has_repeat) AS repeated_n,
        COUNT(*) FILTER (WHERE r.type_n > 1) AS multiple_type_n,
        COUNT(*) FILTER (WHERE r.block_removed) AS block_removed_n
    FROM (VALUES ('A'), ('B'), ('C'), ('D'), ('unresolved')) w(workflow)
    LEFT JOIN public.item_history h ON h.workflow = w.workflow
    LEFT JOIN public.item_ftr f ON f.case_id = h.case_id
    LEFT JOIN public.item_rework r ON r.case_id = h.case_id
    GROUP BY GROUPING SETS ((w.workflow), ())
)
SELECT
    summary.*,
    ROUND(100.0 * common_strict_pass_n / NULLIF(window_n, 0), 2)
        AS common_strict_ftr_pct,
    ROUND(100.0 * correction_free_n / NULLIF(window_n, 0), 2)
        AS four_event_correction_free_pct,
    ROUND(100.0 * affected_n / NULLIF(window_n, 0), 2)
        AS rework_rate_pct,
    ROUND(correction_events::numeric / NULLIF(affected_n, 0), 2)
        AS intensity,
    ROUND(100.0 * repeated_n / NULLIF(affected_n, 0), 2)
        AS repetition_rate_pct,
    ROUND(100.0 * multiple_type_n / NULLIF(affected_n, 0), 2)
        AS multiple_type_rate_pct
FROM summary
ORDER BY CASE WHEN workflow = 'Total' THEN 1 ELSE 0 END, workflow;

SELECT
    COALESCE(h.workflow, 'Total') AS workflow,
    COUNT(*) FILTER (
        WHERE f.strict_pass AND r.correction_free
    ) AS strict_pass_correction_free,
    COUNT(*) FILTER (
        WHERE f.strict_pass AND NOT r.correction_free
    ) AS strict_pass_affected,
    COUNT(*) FILTER (
        WHERE NOT f.strict_pass AND r.correction_free
    ) AS strict_fail_correction_free,
    COUNT(*) FILTER (
        WHERE NOT f.strict_pass AND NOT r.correction_free
    ) AS strict_fail_affected
FROM public.item_rework r
JOIN public.item_history h USING (case_id)
JOIN public.item_ftr f USING (case_id)
GROUP BY GROUPING SETS ((h.workflow), ())
ORDER BY GROUPING(h.workflow), h.workflow;

WITH type_summary AS (
    SELECT
        t.correction_type,
        COALESCE(SUM(c.event_n), 0) AS correction_events,
        COUNT(c.case_id) AS affected_items
    FROM (
        VALUES
            ('Change Price'),
            ('Change Quantity'),
            ('Cancel Goods Receipt'),
            ('Cancel Invoice Receipt')
    ) t(correction_type)
    LEFT JOIN public.item_corrections c USING (correction_type)
    GROUP BY t.correction_type
)
SELECT
    correction_type,
    correction_events,
    affected_items,
    ROUND(
        100.0 * SUM(correction_events) OVER (
            ORDER BY correction_events DESC, correction_type
            ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
        ) / NULLIF(SUM(correction_events) OVER (), 0), 2
    ) AS cumulative_event_pct
FROM type_summary
ORDER BY correction_events DESC, correction_type;

COMMIT;
