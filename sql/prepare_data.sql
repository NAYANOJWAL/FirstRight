\set ON_ERROR_STOP on

BEGIN;

SET TIME ZONE 'UTC';

CREATE TABLE public.items AS
WITH prepared AS (
    SELECT
        trace_no::integer AS trace_no,
        case_id,
        purchasing_document AS document_id,
        item AS item_id,
        item_category,
        item_type,
        goods_receipt AS goods_receipt_raw,
        gr_based_inv_verif AS gr_based_inv_verif_raw,
        CASE goods_receipt
            WHEN 'true' THEN TRUE
            WHEN 'false' THEN FALSE
            ELSE NULL
        END AS goods_receipt,
        CASE gr_based_inv_verif
            WHEN 'true' THEN TRUE
            WHEN 'false' THEN FALSE
            ELSE NULL
        END AS gr_based_inv_verif,
        vendor AS vendor_raw,
        CASE
            WHEN vendor IS NULL OR vendor ~ '^[[:space:]]*$'
                THEN 'unknown'
            ELSE vendor
        END AS vendor_id,
        company,
        source,
        spend_area_text,
        CASE
            WHEN spend_area_text IS NULL
                OR spend_area_text ~ '^[[:space:]]*$'
                THEN 'unknown'
            ELSE spend_area_text
        END AS spend_area
    FROM public.raw_items
)
SELECT
    prepared.*,
    CASE
        WHEN item_category = 'Consignment'
            AND item_type = 'Consignment'
            AND goods_receipt IS TRUE
            AND gr_based_inv_verif IS FALSE THEN 'D'
        WHEN item_category = 'Consignment'
            OR item_type = 'Consignment' THEN 'unresolved'
        WHEN item_type IS NULL
            OR item_type ~ '^[[:space:]]*$' THEN 'unresolved'
        WHEN item_category = '3-way match, invoice after GR'
            AND goods_receipt IS TRUE
            AND gr_based_inv_verif IS TRUE THEN 'A'
        WHEN item_category = '3-way match, invoice before GR'
            AND goods_receipt IS TRUE
            AND gr_based_inv_verif IS FALSE THEN 'B'
        WHEN item_category = '2-way match'
            AND goods_receipt IS FALSE
            AND gr_based_inv_verif IS FALSE THEN 'C'
        ELSE 'unresolved'
    END AS workflow
FROM prepared;

ALTER TABLE public.items
    ADD PRIMARY KEY (case_id),
    ALTER COLUMN trace_no SET NOT NULL,
    ALTER COLUMN document_id SET NOT NULL,
    ALTER COLUMN item_id SET NOT NULL,
    ALTER COLUMN workflow SET NOT NULL,
    ADD CHECK (workflow IN ('A', 'B', 'C', 'D', 'unresolved'));

CREATE TABLE public.events AS
SELECT
    trace_no::integer AS trace_no,
    case_id,
    event_position::integer AS event_position,
    activity,
    raw_time,
    NULLIF(event_time, '')::timestamptz AS event_time,
    time_issue
FROM public.raw_events;

ALTER TABLE public.events
    ALTER COLUMN trace_no SET NOT NULL,
    ADD PRIMARY KEY (case_id, event_position),
    ADD FOREIGN KEY (case_id) REFERENCES public.items(case_id),
    ADD CHECK (event_position > 0);

CREATE INDEX events_case_time_position_idx
    ON public.events (case_id, event_time, event_position);

DO $$
BEGIN
    IF (SELECT COUNT(*) FROM public.items) <> 251734
        OR (SELECT COUNT(*) FROM public.events) <> 1595923
        OR (SELECT COUNT(DISTINCT document_id)
            FROM public.items) <> 76349
        OR (SELECT COUNT(DISTINCT activity)
            FROM public.events
            WHERE activity !~ '^[[:space:]]*$') <> 42
        OR (SELECT COUNT(*) FROM public.items)
            <> (SELECT COUNT(*) FROM public.raw_items)
        OR (SELECT COUNT(*) FROM public.events)
            <> (SELECT COUNT(*) FROM public.raw_events)
        OR (SELECT COUNT(*)
            FROM public.events e
            JOIN public.items i USING (case_id)) <> 1595923
        OR EXISTS (
            SELECT 1
            FROM public.events e
            JOIN public.items i USING (case_id)
            WHERE e.trace_no IS DISTINCT FROM i.trace_no
        )
    THEN
        RAISE EXCEPTION 'Prepared data reconciliation failed';
    END IF;
END $$;

SELECT
    workflow,
    COUNT(*) AS item_count
FROM public.items
GROUP BY workflow
ORDER BY workflow;

SELECT
    i.workflow,
    COUNT(*) AS event_count
FROM public.events e
JOIN public.items i USING (case_id)
GROUP BY i.workflow
ORDER BY i.workflow;

COMMIT;
