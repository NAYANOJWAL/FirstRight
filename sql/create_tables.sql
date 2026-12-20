\set ON_ERROR_STOP on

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
