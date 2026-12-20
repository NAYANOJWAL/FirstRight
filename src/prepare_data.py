import csv
import sys
import time
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ITEM_COLUMNS = (
    "trace_no",
    "case_id",
    "purchasing_document",
    "item",
    "item_category",
    "item_type",
    "goods_receipt",
    "gr_based_inv_verif",
    "vendor",
    "company",
    "source",
    "spend_area_text",
)

ITEM_ATTR_MAP = (
    ("case_id", "concept:name"),
    ("purchasing_document", "Purchasing Document"),
    ("item", "Item"),
    ("item_category", "Item Category"),
    ("item_type", "Item Type"),
    ("goods_receipt", "Goods Receipt"),
    ("gr_based_inv_verif", "GR-Based Inv. Verif."),
    ("vendor", "Vendor"),
    ("company", "Company"),
    ("source", "Source"),
    ("spend_area_text", "Spend area text"),
)

EVENT_COLUMNS = (
    "trace_no",
    "case_id",
    "event_position",
    "activity",
    "raw_time",
    "event_time",
    "time_issue",
)

SUMMARY_COLUMNS = (
    "metric",
    "expected",
    "observed",
    "status",
)

RETAINED_TRACE_KEYS = {source_key for _, source_key in ITEM_ATTR_MAP}
RETAINED_EVENT_KEYS = {"concept:name", "time:timestamp"}

DEFAULT_EXPECTED_COUNTS = {
    "purchase_documents": 76349,
    "purchase_items": 251734,
    "events": 1595923,
    "distinct_activities": 42,
}


def local_name(tag):
    return tag.split("}")[-1]


def parse_event_timestamp(raw_time):
    if not raw_time or not raw_time.strip():
        return "", "missing_timestamp"
    try:
        parsed = datetime.fromisoformat(raw_time)
    except ValueError:
        return "", "invalid_timestamp"
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return "", "missing_offset"
    return parsed.astimezone(timezone.utc).isoformat(), ""


def collect_direct_attributes(elem, skip_event_children=False):
    attrs = {}
    identical_dups = Counter()
    conflicting_dups = Counter()

    for child in elem:
        if skip_event_children and local_name(child.tag) == "event":
            continue
        if "key" not in child.attrib:
            continue
        key = child.attrib["key"]
        value = child.attrib.get("value", "")
        if key not in attrs:
            attrs[key] = value
        elif value == attrs[key]:
            identical_dups[key] += 1
        else:
            conflicting_dups[key] += 1

    return attrs, identical_dups, conflicting_dups


def build_summary_rows(stats, expected_counts):
    rows = []

    def add_row(metric, expected, observed, status):
        rows.append(
            {
                "metric": metric,
                "expected": "" if expected is None else str(expected),
                "observed": str(observed),
                "status": status,
            }
        )

    reconciliation_values = {
        "purchase_documents": len(stats["purchase_documents"]),
        "purchase_items": stats["purchase_items"],
        "events": stats["events"],
        "distinct_activities": len(stats["distinct_activities"]),
    }

    for metric, observed in reconciliation_values.items():
        if expected_counts and metric in expected_counts:
            expected = expected_counts[metric]
            status = "pass" if observed == expected else "fail"
        else:
            expected = None
            status = "info"
        add_row(metric, expected, observed, status)

    add_row(
        "missing_case_ids",
        0,
        stats["missing_case_ids"],
        "pass" if stats["missing_case_ids"] == 0 else "fail",
    )
    add_row(
        "duplicate_case_ids",
        0,
        stats["duplicate_case_ids"],
        "pass" if stats["duplicate_case_ids"] == 0 else "fail",
    )
    add_row(
        "missing_purchasing_document_ids",
        0,
        stats["missing_purchasing_document_ids"],
        "pass" if stats["missing_purchasing_document_ids"] == 0 else "fail",
    )
    add_row(
        "missing_item_ids",
        0,
        stats["missing_item_ids"],
        "pass" if stats["missing_item_ids"] == 0 else "fail",
    )
    add_row(
        "duplicate_document_item_pairs",
        0,
        stats["duplicate_document_item_pairs"],
        "pass" if stats["duplicate_document_item_pairs"] == 0 else "fail",
    )
    add_row("items_without_events", None, stats["items_without_events"], "info")
    add_row("missing_activity_names", None, stats["missing_activity_names"], "info")
    add_row("valid_timestamps", None, stats["valid_timestamps"], "info")
    add_row("missing_timestamps", None, stats["missing_timestamps"], "info")
    add_row("invalid_timestamps", None, stats["invalid_timestamps"], "info")
    add_row(
        "timestamps_without_offsets",
        None,
        stats["timestamps_without_offsets"],
        "info",
    )

    timestamp_total = (
        stats["valid_timestamps"]
        + stats["missing_timestamps"]
        + stats["invalid_timestamps"]
        + stats["timestamps_without_offsets"]
    )
    timestamp_mismatch = abs(stats["events"] - timestamp_total)
    add_row(
        "timestamp_reconciliation_mismatch",
        0,
        timestamp_mismatch,
        "pass" if timestamp_mismatch == 0 else "fail",
    )

    trace_identical_total = sum(stats["trace_dup_identical"].values())
    trace_conflicting_total = sum(stats["trace_dup_conflicting"].values())
    event_identical_total = sum(stats["event_dup_identical"].values())
    event_conflicting_total = sum(stats["event_dup_conflicting"].values())

    add_row("duplicate_trace_attribute_keys_identical", None, trace_identical_total, "info")
    add_row(
        "duplicate_trace_attribute_keys_conflicting",
        None,
        trace_conflicting_total,
        "info",
    )
    add_row("duplicate_event_attribute_keys_identical", None, event_identical_total, "info")
    add_row(
        "duplicate_event_attribute_keys_conflicting",
        None,
        event_conflicting_total,
        "info",
    )
    add_row(
        "conflicting_retained_attribute_keys",
        0,
        stats["conflicting_retained_attribute_keys"],
        "pass" if stats["conflicting_retained_attribute_keys"] == 0 else "fail",
    )

    for key, count in sorted(stats["trace_dup_identical"].items()):
        add_row(f"duplicate_trace_key_identical:{key}", None, count, "info")
    for key, count in sorted(stats["trace_dup_conflicting"].items()):
        add_row(f"duplicate_trace_key_conflicting:{key}", None, count, "info")
    for key, count in sorted(stats["event_dup_identical"].items()):
        add_row(f"duplicate_event_key_identical:{key}", None, count, "info")
    for key, count in sorted(stats["event_dup_conflicting"].items()):
        add_row(f"duplicate_event_key_conflicting:{key}", None, count, "info")

    absent_trace_keys = sorted(RETAINED_TRACE_KEYS - stats["seen_trace_keys"])
    absent_event_keys = sorted(RETAINED_EVENT_KEYS - stats["seen_event_keys"])
    absent_total = len(absent_trace_keys) + len(absent_event_keys)
    add_row(
        "schema_absent_expected_attributes",
        0,
        absent_total,
        "pass" if absent_total == 0 else "fail",
    )
    for key in absent_trace_keys:
        add_row(f"schema_absent_trace_attribute:{key}", "present", 0, "fail")
    for key in absent_event_keys:
        add_row(f"schema_absent_event_attribute:{key}", "present", 0, "fail")

    for column_name, _ in ITEM_ATTR_MAP:
        add_row(
            f"missing_item_field_{column_name}",
            None,
            stats["missing_item_fields"][column_name],
            "info",
        )

    return rows


def extract_xes_data(
    xes_path,
    items_csv_path,
    events_csv_path,
    summary_csv_path,
    expected_counts=None,
):
    xes_path = Path(xes_path)
    items_csv_path = Path(items_csv_path)
    events_csv_path = Path(events_csv_path)
    summary_csv_path = Path(summary_csv_path)

    for target_path in (items_csv_path, events_csv_path, summary_csv_path):
        target_path.parent.mkdir(parents=True, exist_ok=True)

    items_tmp = items_csv_path.with_name(items_csv_path.name + ".tmp")
    events_tmp = events_csv_path.with_name(events_csv_path.name + ".tmp")
    summary_tmp = summary_csv_path.with_name(summary_csv_path.name + ".tmp")

    stats = {
        "purchase_documents": set(),
        "purchase_items": 0,
        "events": 0,
        "distinct_activities": set(),
        "missing_case_ids": 0,
        "duplicate_case_ids": 0,
        "missing_purchasing_document_ids": 0,
        "missing_item_ids": 0,
        "duplicate_document_item_pairs": 0,
        "items_without_events": 0,
        "missing_activity_names": 0,
        "valid_timestamps": 0,
        "missing_timestamps": 0,
        "invalid_timestamps": 0,
        "timestamps_without_offsets": 0,
        "trace_dup_identical": Counter(),
        "trace_dup_conflicting": Counter(),
        "event_dup_identical": Counter(),
        "event_dup_conflicting": Counter(),
        "conflicting_retained_attribute_keys": 0,
        "seen_trace_keys": set(),
        "seen_event_keys": set(),
        "missing_item_fields": Counter({col: 0 for col, _ in ITEM_ATTR_MAP}),
    }

    seen_case_ids = set()
    seen_doc_item_pairs = set()
    root = None

    try:
        with (
            open(items_tmp, "w", encoding="utf-8", newline="") as items_fh,
            open(events_tmp, "w", encoding="utf-8", newline="") as events_fh,
        ):
            items_writer = csv.DictWriter(items_fh, fieldnames=ITEM_COLUMNS)
            events_writer = csv.DictWriter(events_fh, fieldnames=EVENT_COLUMNS)
            items_writer.writeheader()
            events_writer.writeheader()

            for xml_event, elem in ET.iterparse(xes_path, events=("start", "end")):
                tag = local_name(elem.tag)
                if xml_event == "start" and root is None:
                    root = elem
                    if tag != "log":
                        raise ValueError(f"Expected XML root tag 'log', found '{tag}'")
                    continue

                if xml_event == "end" and tag == "trace":
                    if root is None:
                        raise ValueError("Missing XML root element before trace end.")

                    stats["purchase_items"] += 1
                    trace_no = stats["purchase_items"]

                    trace_attrs, trace_ident_dups, trace_conf_dups = collect_direct_attributes(
                        elem, skip_event_children=True
                    )
                    stats["seen_trace_keys"].update(trace_attrs.keys())
                    stats["trace_dup_identical"].update(trace_ident_dups)
                    stats["trace_dup_conflicting"].update(trace_conf_dups)
                    for key, count in trace_conf_dups.items():
                        if key in RETAINED_TRACE_KEYS:
                            stats["conflicting_retained_attribute_keys"] += count

                    item_row = {"trace_no": trace_no}
                    for col_name, source_key in ITEM_ATTR_MAP:
                        val = trace_attrs.get(source_key, "")
                        item_row[col_name] = val
                        if val == "":
                            stats["missing_item_fields"][col_name] += 1

                    case_id = item_row["case_id"]
                    purchasing_document = item_row["purchasing_document"]
                    item_id = item_row["item"]

                    if case_id == "":
                        stats["missing_case_ids"] += 1
                    elif case_id in seen_case_ids:
                        stats["duplicate_case_ids"] += 1
                    else:
                        seen_case_ids.add(case_id)

                    if purchasing_document == "":
                        stats["missing_purchasing_document_ids"] += 1
                    else:
                        stats["purchase_documents"].add(purchasing_document)

                    if item_id == "":
                        stats["missing_item_ids"] += 1

                    if purchasing_document != "" and item_id != "":
                        doc_item_pair = (purchasing_document, item_id)
                        if doc_item_pair in seen_doc_item_pairs:
                            stats["duplicate_document_item_pairs"] += 1
                        else:
                            seen_doc_item_pairs.add(doc_item_pair)

                    items_writer.writerow(item_row)

                    event_position = 0
                    for child in elem:
                        if local_name(child.tag) != "event":
                            continue

                        event_position += 1
                        stats["events"] += 1

                        event_attrs, ev_ident_dups, ev_conf_dups = collect_direct_attributes(
                            child, skip_event_children=False
                        )
                        stats["seen_event_keys"].update(event_attrs.keys())
                        stats["event_dup_identical"].update(ev_ident_dups)
                        stats["event_dup_conflicting"].update(ev_conf_dups)
                        for key, count in ev_conf_dups.items():
                            if key in RETAINED_EVENT_KEYS:
                                stats["conflicting_retained_attribute_keys"] += count

                        activity = event_attrs.get("concept:name", "")
                        if activity == "":
                            stats["missing_activity_names"] += 1
                        else:
                            stats["distinct_activities"].add(activity)

                        raw_time = event_attrs.get("time:timestamp", "")
                        event_time, time_issue = parse_event_timestamp(raw_time)
                        if time_issue == "":
                            stats["valid_timestamps"] += 1
                        elif time_issue == "missing_timestamp":
                            stats["missing_timestamps"] += 1
                        elif time_issue == "invalid_timestamp":
                            stats["invalid_timestamps"] += 1
                        elif time_issue == "missing_offset":
                            stats["timestamps_without_offsets"] += 1

                        events_writer.writerow(
                            {
                                "trace_no": trace_no,
                                "case_id": case_id,
                                "event_position": event_position,
                                "activity": activity,
                                "raw_time": raw_time,
                                "event_time": event_time,
                                "time_issue": time_issue,
                            }
                        )

                    if event_position == 0:
                        stats["items_without_events"] += 1

                    elem.clear()
                    root.remove(elem)

        if root is None:
            raise ValueError("Empty XML document; missing 'log' root element.")

        summary_rows = build_summary_rows(stats, expected_counts)
        with open(summary_tmp, "w", encoding="utf-8", newline="") as summary_fh:
            summary_writer = csv.DictWriter(summary_fh, fieldnames=SUMMARY_COLUMNS)
            summary_writer.writeheader()
            summary_writer.writerows(summary_rows)

        approved = all(row["status"] != "fail" for row in summary_rows)
        summary_tmp.replace(summary_csv_path)

        if approved:
            items_tmp.replace(items_csv_path)
            events_tmp.replace(events_csv_path)
        else:
            items_tmp.unlink(missing_ok=True)
            events_tmp.unlink(missing_ok=True)

        return approved, stats, summary_rows

    except Exception:
        for tmp_path in (items_tmp, events_tmp, summary_tmp):
            tmp_path.unlink(missing_ok=True)
        raise


def main():
    repo_root = Path(__file__).resolve().parents[1]
    xes_path = repo_root / "internal" / "raw" / "purchases.xes"
    items_csv_path = repo_root / "internal" / "prepared" / "purchase_items.csv"
    events_csv_path = repo_root / "internal" / "prepared" / "purchase_events.csv"
    summary_csv_path = repo_root / "internal" / "checks" / "data_quality_summary.csv"

    print(f"Input XES: {xes_path}")
    print(f"Output items CSV: {items_csv_path}")
    print(f"Output events CSV: {events_csv_path}")
    print(f"Output quality summary CSV: {summary_csv_path}")

    start_time = time.perf_counter()
    approved, stats, summary_rows = extract_xes_data(
        xes_path=xes_path,
        items_csv_path=items_csv_path,
        events_csv_path=events_csv_path,
        summary_csv_path=summary_csv_path,
        expected_counts=DEFAULT_EXPECTED_COUNTS,
    )
    elapsed_seconds = time.perf_counter() - start_time

    print(f"Purchase documents: {len(stats['purchase_documents'])}")
    print(f"Purchase items: {stats['purchase_items']}")
    print(f"Events: {stats['events']}")
    print(f"Distinct activities: {len(stats['distinct_activities'])}")
    print(f"Execution time (seconds): {elapsed_seconds:.2f}")

    failed_rows = [row for row in summary_rows if row["status"] == "fail"]
    print("Key validation findings:")
    for row in summary_rows:
        if row["status"] != "pass" or row["metric"] in DEFAULT_EXPECTED_COUNTS:
            print(
                f"  - {row['metric']}: observed={row['observed']} expected={row['expected']} status={row['status']}"
            )

    if not approved:
        print(f"FAILED: {len(failed_rows)} validation check(s) failed.")
        sys.exit(1)

    print("COMPLETED: All mandatory validations passed.")


if __name__ == "__main__":
    main()
