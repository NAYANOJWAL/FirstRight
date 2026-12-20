\set ON_ERROR_STOP on

BEGIN;

SET TIME ZONE 'UTC';

CREATE TABLE public.item_history AS
WITH milestones AS (
    SELECT
        case_id,
        COUNT(*) AS event_count,
        COUNT(*) FILTER (WHERE activity = 'Create Purchase Order Item') AS creation_count,
        COUNT(*) FILTER (WHERE activity = 'Record Goods Receipt') AS receipt_count,
        COUNT(*) FILTER (WHERE activity = 'Record Invoice Receipt') AS invoice_count,
        COUNT(*) FILTER (WHERE activity = 'Clear Invoice') AS clearing_count,
        MIN(event_time) FILTER (WHERE activity = 'Create Purchase Order Item') AS created_at,
        MIN(event_time) FILTER (WHERE activity = 'Record Goods Receipt') AS first_gr,
        MIN(event_time) FILTER (WHERE activity = 'Record Invoice Receipt') AS first_invoice,
        MIN(event_time) FILTER (WHERE activity = 'Clear Invoice') AS first_clear,
        MAX(event_time) FILTER (WHERE activity = 'Clear Invoice') AS last_clear,
        MAX(raw_time) FILTER (WHERE activity = 'Create Purchase Order Item') AS creation_raw_time,
        COUNT(*) FILTER (
            WHERE activity IS NULL OR activity ~ '^[[:space:]]*$'
        ) AS missing_activity_count,
        COUNT(*) FILTER (WHERE event_time IS NULL) AS missing_timestamp_count,
        COUNT(event_time) > COUNT(DISTINCT event_time) AS has_timestamp_tie,
        STRING_AGG(activity, ' -> ' ORDER BY event_time, event_position) AS ordered_path
    FROM public.events
    GROUP BY case_id
),
boundary_cases AS (
    SELECT DISTINCT e.case_id
    FROM public.events e
    JOIN milestones m USING (case_id)
    WHERE e.activity IN (
        'Change Price', 'Change Quantity', 'Cancel Goods Receipt',
        'Cancel Invoice Receipt', 'Remove Payment Block'
    )
        AND (
            (m.creation_count = 1 AND e.event_time = m.created_at)
            OR e.event_time = m.last_clear
        )
),
histories AS (
    SELECT
        i.case_id,
        i.document_id,
        i.item_id,
        i.workflow,
        i.item_type,
        i.vendor_id,
        i.spend_area,
        i.company,
        i.source,
        COALESCE(m.event_count, 0) AS event_count,
        COALESCE(m.creation_count, 0) AS creation_count,
        COALESCE(m.receipt_count, 0) AS receipt_count,
        COALESCE(m.invoice_count, 0) AS invoice_count,
        COALESCE(m.clearing_count, 0) AS clearing_count,
        m.created_at,
        m.first_gr,
        m.first_invoice,
        m.first_clear,
        m.last_clear,
        CASE WHEN m.creation_count = 1 THEN m.creation_raw_time END AS creation_raw_time,
        CASE
            WHEN m.creation_count = 1 AND m.created_at IS NOT NULL
                THEN DATE_TRUNC('month', m.creation_raw_time::timestamp)::date
        END AS created_month,
        COALESCE(m.missing_activity_count, 0) AS missing_activity_count,
        COALESCE(m.missing_timestamp_count, 0) AS missing_timestamp_count,
        COALESCE(m.has_timestamp_tie, FALSE) AS has_timestamp_tie,
        b.case_id IS NOT NULL AS boundary_tie,
        CASE
            WHEN COALESCE(m.event_count, 0) = 0
                OR m.missing_activity_count > 0
                OR m.missing_timestamp_count > 0 THEN 'incomplete'
            WHEN m.has_timestamp_tie THEN 'tied'
            ELSE 'complete'
        END AS path_status,
        CASE
            WHEN m.event_count > 0
                AND m.missing_activity_count = 0
                AND m.missing_timestamp_count = 0
                AND NOT m.has_timestamp_tie THEN m.ordered_path
        END AS process_path
    FROM public.items i
    LEFT JOIN milestones m USING (case_id)
    LEFT JOIN boundary_cases b USING (case_id)
),
classified AS (
    SELECT
        histories.*,
        CASE
            WHEN workflow = 'unresolved' THEN 'unresolved_workflow'
            WHEN workflow = 'D' THEN 'consignment'
            WHEN creation_count <> 1 OR created_at IS NULL
                OR created_month IS NULL THEN 'missing_or_ambiguous_creation'
            WHEN EXTRACT(YEAR FROM created_month) <> 2018 THEN 'creation_outside_2018'
            WHEN clearing_count = 0 THEN 'no_recorded_clearing'
            WHEN missing_activity_count > 0 THEN 'missing_activity_name'
            WHEN missing_timestamp_count > 0 THEN 'incomplete_timestamps'
            WHEN first_clear < created_at THEN 'clearing_before_creation'
            ELSE NULL
        END AS exclusion_reason
    FROM histories
)
SELECT
    classified.*,
    exclusion_reason IS NULL AS strict_eligible,
    exclusion_reason IS NULL
        AND last_clear > created_at
        AND NOT boundary_tie AS window_eligible
FROM classified;

ALTER TABLE public.item_history
    ADD PRIMARY KEY (case_id),
    ADD FOREIGN KEY (case_id) REFERENCES public.items(case_id),
    ALTER COLUMN strict_eligible SET NOT NULL,
    ALTER COLUMN window_eligible SET NOT NULL;

DO $$
BEGIN
    IF (SELECT COUNT(*) FROM public.item_history) <> 251734
        OR (SELECT COUNT(*) FROM public.item_history)
            <> (SELECT COUNT(*) FROM public.items)
        OR (SELECT COALESCE(SUM(event_count), 0)
            FROM public.item_history) <> 1595923
        OR EXISTS (
            SELECT 1
            FROM public.item_history
            WHERE window_eligible AND NOT strict_eligible
        )
        OR EXISTS (
            SELECT 1
            FROM public.item_history
            WHERE strict_eligible AND (
                created_at IS NULL
                OR first_clear IS NULL
                OR last_clear IS NULL
                OR first_clear < created_at
            )
        )
        OR EXISTS (
            SELECT 1
            FROM public.item_history
            WHERE (path_status = 'complete')
                IS DISTINCT FROM (process_path IS NOT NULL)
        )
    THEN
        RAISE EXCEPTION 'Purchase history reconciliation failed';
    END IF;
END $$;

SELECT
    workflow,
    COUNT(*) AS item_count,
    SUM(event_count) AS event_count,
    COUNT(*) FILTER (WHERE strict_eligible) AS strict_eligible_count,
    COUNT(*) FILTER (WHERE window_eligible) AS window_eligible_count,
    COUNT(*) FILTER (
        WHERE strict_eligible AND last_clear = created_at
    ) AS zero_length_count,
    COUNT(*) FILTER (
        WHERE strict_eligible AND last_clear > created_at AND boundary_tie
    ) AS positive_length_boundary_tie_count
FROM public.item_history
GROUP BY workflow
ORDER BY workflow;

SELECT
    workflow,
    COALESCE(exclusion_reason, 'eligible') AS population_status,
    COUNT(*) AS item_count
FROM public.item_history
GROUP BY workflow, COALESCE(exclusion_reason, 'eligible')
ORDER BY workflow, population_status;

COMMIT;
