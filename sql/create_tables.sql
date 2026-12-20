\set ON_ERROR_STOP on

BEGIN;

SET TIME ZONE 'UTC';

CREATE TABLE public.raw_items (
    trace_no TEXT,
    case_id TEXT,
    purchasing_document TEXT,
    item TEXT,
    item_category TEXT,
    item_type TEXT,
    goods_receipt TEXT,
    gr_based_inv_verif TEXT,
    vendor TEXT,
    company TEXT,
    source TEXT,
    spend_area_text TEXT
);

CREATE TABLE public.raw_events (
    trace_no TEXT,
    case_id TEXT,
    event_position TEXT,
    activity TEXT,
    raw_time TEXT,
    event_time TEXT,
    time_issue TEXT
);

\copy public.raw_items FROM 'internal/prepared/purchase_items.csv' WITH (FORMAT csv, HEADER MATCH, ENCODING 'UTF8')
\copy public.raw_events FROM 'internal/prepared/purchase_events.csv' WITH (FORMAT csv, HEADER MATCH, ENCODING 'UTF8')

DO $$
BEGIN
    IF (SELECT COUNT(*) FROM public.raw_items) <> 251734
        OR (SELECT COUNT(*) FROM public.raw_events) <> 1595923
        OR (SELECT COUNT(DISTINCT purchasing_document)
            FROM public.raw_items) <> 76349
        OR (SELECT COUNT(DISTINCT activity)
            FROM public.raw_events
            WHERE activity !~ '^[[:space:]]*$') <> 42
    THEN
        RAISE EXCEPTION 'Loaded counts do not match source totals';
    END IF;
END $$;

COMMIT;

SELECT
    item_category,
    item_type,
    goods_receipt,
    gr_based_inv_verif,
    COUNT(*) AS item_count
FROM public.raw_items
GROUP BY
    item_category,
    item_type,
    goods_receipt,
    gr_based_inv_verif
ORDER BY
    item_category,
    item_type,
    goods_receipt,
    gr_based_inv_verif;

SELECT
    activity,
    COUNT(*) AS event_count
FROM public.raw_events
GROUP BY activity
ORDER BY event_count DESC, activity;
