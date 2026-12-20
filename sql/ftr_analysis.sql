\set ON_ERROR_STOP on

BEGIN;

SET TIME ZONE 'UTC';

CREATE TABLE public.activity_dictionary AS
SELECT DISTINCT
    activity AS source_activity,
    activity AS canonical_activity,
    activity IN (
        'Clear Invoice',
        'Create Purchase Order Item',
        'Create Purchase Requisition Item',
        'Receive Order Confirmation',
        'Record Goods Receipt',
        'Record Invoice Receipt',
        'Record Service Entry Sheet',
        'Vendor creates invoice'
    ) AS is_allowed
FROM public.events
WHERE activity IS NOT NULL AND activity !~ '^[[:space:]]*$';

ALTER TABLE public.activity_dictionary
    ADD PRIMARY KEY (source_activity),
    ALTER COLUMN canonical_activity SET NOT NULL,
    ALTER COLUMN is_allowed SET NOT NULL;

CREATE TABLE public.ftr_activity_counts AS
WITH activity_counts AS (
    SELECT
        e.case_id,
        d.canonical_activity AS activity,
        d.is_allowed,
        COUNT(*) AS event_n
    FROM public.events e
    JOIN public.item_history h USING (case_id)
    JOIN public.activity_dictionary d ON e.activity = d.source_activity
    WHERE h.strict_eligible
    GROUP BY e.case_id, d.canonical_activity, d.is_allowed
)
SELECT
    case_id,
    activity,
    is_allowed,
    event_n,
    CASE
        WHEN is_allowed THEN GREATEST(event_n - 1, 0)
        ELSE 0
    END AS allowed_repeat_n,
    CASE
        WHEN NOT is_allowed THEN event_n
        ELSE 0
    END AS outside_event_n
FROM activity_counts;

ALTER TABLE public.ftr_activity_counts
    ADD PRIMARY KEY (case_id, activity),
    ADD FOREIGN KEY (case_id) REFERENCES public.item_history(case_id);

CREATE TABLE public.item_ftr AS
WITH totals AS (
    SELECT
        case_id,
        SUM(event_n)::bigint AS event_count,
        SUM(allowed_repeat_n)::bigint AS allowed_repeat_n,
        SUM(outside_event_n)::bigint AS outside_event_n
    FROM public.ftr_activity_counts
    GROUP BY case_id
)
SELECT
    totals.*,
    allowed_repeat_n = 0 AND outside_event_n = 0 AS strict_pass,
    CASE
        WHEN allowed_repeat_n > 0 AND outside_event_n > 0 THEN 'both'
        WHEN outside_event_n > 0 THEN 'outside_set_only'
        WHEN allowed_repeat_n > 0 THEN 'repetition_only'
        ELSE 'passes'
    END AS ftr_reason
FROM totals;

ALTER TABLE public.item_ftr
    ADD PRIMARY KEY (case_id),
    ADD FOREIGN KEY (case_id) REFERENCES public.item_history(case_id),
    ALTER COLUMN strict_pass SET NOT NULL,
    ALTER COLUMN ftr_reason SET NOT NULL,
    ADD CHECK (
        ftr_reason IN ('passes', 'outside_set_only', 'repetition_only', 'both')
    );

DO $$
BEGIN
    IF (SELECT COUNT(*) FROM public.activity_dictionary) <> 42
        OR (SELECT COUNT(*) FROM public.activity_dictionary
            WHERE is_allowed) <> 8
        OR (SELECT COUNT(*) FROM public.item_ftr) <> 183627
        OR EXISTS (
            SELECT 1
            FROM public.item_history h
            LEFT JOIN public.item_ftr f USING (case_id)
            WHERE h.strict_eligible IS DISTINCT FROM (f.case_id IS NOT NULL)
                OR (
                    h.strict_eligible
                    AND f.event_count IS DISTINCT FROM h.event_count
                )
        )
        OR EXISTS (
            SELECT 1
            FROM public.item_ftr
            WHERE strict_pass IS DISTINCT FROM (ftr_reason = 'passes')
        )
    THEN
        RAISE EXCEPTION 'Strict FTR reconciliation failed';
    END IF;
END $$;

SELECT
    COALESCE(w.workflow, 'Total') AS workflow,
    COUNT(h.case_id) AS all_items,
    COUNT(f.case_id) AS strict_eligible_count,
    COUNT(h.case_id) - COUNT(f.case_id) AS strict_excluded_count,
    COUNT(*) FILTER (WHERE f.strict_pass) AS passing_items,
    COUNT(*) FILTER (WHERE f.ftr_reason = 'outside_set_only') AS outside_set_only,
    COUNT(*) FILTER (WHERE f.ftr_reason = 'repetition_only') AS repetition_only,
    COUNT(*) FILTER (WHERE f.ftr_reason = 'both') AS both,
    ROUND(
        100.0 * COUNT(*) FILTER (WHERE f.strict_pass)
        / NULLIF(COUNT(f.case_id), 0), 2
    ) AS strict_ftr_pct
FROM (VALUES ('A'), ('B'), ('C'), ('D'), ('unresolved')) w(workflow)
LEFT JOIN public.item_history h ON h.workflow = w.workflow
LEFT JOIN public.item_ftr f ON f.case_id = h.case_id
GROUP BY GROUPING SETS ((w.workflow), ())
ORDER BY GROUPING(w.workflow), w.workflow;

SELECT
    activity,
    is_allowed,
    SUM(event_n) AS event_count,
    COUNT(*) FILTER (
        WHERE allowed_repeat_n > 0 OR outside_event_n > 0
    ) AS affected_items,
    SUM(allowed_repeat_n) AS allowed_repeat_events,
    SUM(outside_event_n) AS outside_events
FROM public.ftr_activity_counts
GROUP BY activity, is_allowed
ORDER BY SUM(allowed_repeat_n) + SUM(outside_event_n) DESC, activity;

COMMIT;
