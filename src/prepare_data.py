import argparse
import csv
import sys
import time
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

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
ITEM_COLUMNS = ("trace_no",) + tuple(col for col, _ in ITEM_ATTR_MAP)
EVENT_COLUMNS = (
    "trace_no",
    "case_id",
    "event_position",
    "activity",
    "raw_time",
    "event_time",
    "time_issue",
)
SUMMARY_COLUMNS = ("metric", "expected", "observed", "status")
RETAINED_TRACE_KEYS = {source_key for _, source_key in ITEM_ATTR_MAP}
RETAINED_EVENT_KEYS = {"concept:name", "time:timestamp"}

DEFAULT_EXPECTED_COUNTS = {
    "purchase_documents": 76349,
    "purchase_items": 251734,
    "events": 1595923,
    "distinct_activities": 42,
}
TIME_ISSUE_METRICS = {
    "": "valid_timestamps",
    "missing_timestamp": "missing_timestamps",
    "invalid_timestamp": "invalid_timestamps",
    "missing_offset": "timestamps_without_offsets",
}
ZERO_CHECKS = (
    "missing_case_ids",
    "duplicate_case_ids",
    "missing_purchasing_document_ids",
    "missing_item_ids",
    "duplicate_document_item_pairs",
)
INFO_METRICS = (
    "items_without_events",
    "missing_activity_names",
    "valid_timestamps",
    "missing_timestamps",
    "invalid_timestamps",
    "timestamps_without_offsets",
)


def local_name(tag):
    return tag.split("}")[-1]


def is_missing(value):
    return not value or not value.strip()


def parse_event_timestamp(raw_time):
    if is_missing(raw_time):
        return "", "missing_timestamp"
    try:
        parsed = datetime.fromisoformat(raw_time)
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            return "", "missing_offset"
        return parsed.astimezone(timezone.utc).isoformat(), ""
    except (ValueError, OverflowError):
        return "", "invalid_timestamp"


def collect_direct_attributes(elem, level, retained_keys, counts, sets, dups, skip_events=False):
    attrs = {}
    for child in elem:
        if skip_events and local_name(child.tag) == "event":
            continue
        if "key" not in child.attrib:
            continue
        key = child.attrib["key"]
        value = child.attrib.get("value", "")
        if key not in attrs:
            attrs[key] = value
        elif value == attrs[key]:
            dups[f"{level}_identical"][key] += 1
        else:
            dups[f"{level}_conflicting"][key] += 1
            if key in retained_keys:
                counts["conflicting_retained_attribute_keys"] += 1
    sets[f"seen_{level}_keys"].update(attrs.keys())
    return attrs


def build_summary_rows(counts, sets, dups, expected_counts):
    rows = []

    def add(metric, expected, observed, status):
        rows.append(
            {
                "metric": metric,
                "expected": "" if expected is None else str(expected),
                "observed": str(observed),
                "status": status,
            }
        )

    for metric, observed in (
        ("purchase_documents", len(sets["purchase_documents"])),
        ("purchase_items", counts["purchase_items"]),
        ("events", counts["events"]),
        ("distinct_activities", len(sets["distinct_activities"])),
    ):
        expected = expected_counts.get(metric) if expected_counts else None
        status = "info" if expected is None else ("pass" if observed == expected else "fail")
        add(metric, expected, observed, status)

    for metric in ZERO_CHECKS:
        add(metric, 0, counts[metric], "pass" if counts[metric] == 0 else "fail")
    for metric in INFO_METRICS:
        add(metric, None, counts[metric], "info")

    ts_mismatch = abs(counts["events"] - sum(counts[m] for m in TIME_ISSUE_METRICS.values()))
    add("timestamp_reconciliation_mismatch", 0, ts_mismatch, "pass" if ts_mismatch == 0 else "fail")

    for level in ("trace", "event"):
        for kind in ("identical", "conflicting"):
            add(f"duplicate_{level}_attribute_keys_{kind}", None, sum(dups[f"{level}_{kind}"].values()), "info")

    conflicting_retained = counts["conflicting_retained_attribute_keys"]
    add("conflicting_retained_attribute_keys", 0, conflicting_retained, "pass" if conflicting_retained == 0 else "fail")

    for level in ("trace", "event"):
        for kind in ("identical", "conflicting"):
            for key, count in sorted(dups[f"{level}_{kind}"].items()):
                add(f"duplicate_{level}_key_{kind}:{key}", None, count, "info")

    absent = [
        ("trace", sorted(RETAINED_TRACE_KEYS - sets["seen_trace_keys"])),
        ("event", sorted(RETAINED_EVENT_KEYS - sets["seen_event_keys"])),
    ]
    absent_total = sum(len(keys) for _, keys in absent)
    add("schema_absent_expected_attributes", 0, absent_total, "pass" if absent_total == 0 else "fail")
    for level, keys in absent:
        for key in keys:
            add(f"schema_absent_{level}_attribute:{key}", "present", 0, "fail")

    for col_name, _ in ITEM_ATTR_MAP:
        add(f"missing_item_field_{col_name}", None, counts[f"missing_item_field_{col_name}"], "info")
    return rows


def process_trace(elem, trace_no, items_writer, events_writer, counts, sets, dups):
    trace_attrs = collect_direct_attributes(elem, "trace", RETAINED_TRACE_KEYS, counts, sets, dups, skip_events=True)
    item_row = {"trace_no": trace_no}
    for col_name, source_key in ITEM_ATTR_MAP:
        val = trace_attrs.get(source_key, "")
        item_row[col_name] = val
        if is_missing(val):
            counts[f"missing_item_field_{col_name}"] += 1

    case_id = item_row["case_id"]
    doc_id = item_row["purchasing_document"]
    item_id = item_row["item"]

    if is_missing(case_id):
        counts["missing_case_ids"] += 1
    elif case_id in sets["seen_case_ids"]:
        counts["duplicate_case_ids"] += 1
    else:
        sets["seen_case_ids"].add(case_id)

    if is_missing(doc_id):
        counts["missing_purchasing_document_ids"] += 1
    else:
        sets["purchase_documents"].add(doc_id)

    if is_missing(item_id):
        counts["missing_item_ids"] += 1
    elif not is_missing(doc_id):
        pair = (doc_id, item_id)
        if pair in sets["seen_doc_items"]:
            counts["duplicate_document_item_pairs"] += 1
        else:
            sets["seen_doc_items"].add(pair)
    items_writer.writerow(item_row)

    event_position = 0
    for child in elem:
        if local_name(child.tag) != "event":
            continue
        event_position += 1
        counts["events"] += 1
        event_attrs = collect_direct_attributes(child, "event", RETAINED_EVENT_KEYS, counts, sets, dups)
        activity = event_attrs.get("concept:name", "")
        if is_missing(activity):
            counts["missing_activity_names"] += 1
        else:
            sets["distinct_activities"].add(activity)

        raw_time = event_attrs.get("time:timestamp", "")
        event_time, time_issue = parse_event_timestamp(raw_time)
        counts[TIME_ISSUE_METRICS[time_issue]] += 1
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
        counts["items_without_events"] += 1


def extract_xes_data(xes_path, items_csv_path, events_csv_path, summary_csv_path, expected_counts=None):
    xes_path = Path(xes_path).resolve()
    if not xes_path.is_file():
        raise FileNotFoundError(f"Input XES file not found: {xes_path}")

    supplied_outputs = (items_csv_path, events_csv_path, summary_csv_path)
    if any(Path(path).is_symlink() for path in supplied_outputs):
        raise ValueError("Output files must not be symbolic links.")

    output_paths = tuple(Path(path).resolve() for path in supplied_outputs)
    items_csv_path, events_csv_path, summary_csv_path = output_paths

    for path in output_paths:
        if not path.parent.is_dir():
            raise FileNotFoundError(f"Output folder does not exist: {path.parent}")
        if path.exists() and not path.is_file():
            raise ValueError(f"Output path is not a file: {path}")

    tmp_files = tuple(path.with_name(path.name + ".tmp") for path in output_paths)
    items_tmp, events_tmp, summary_tmp = tmp_files
    all_paths = (xes_path,) + output_paths + tmp_files

    if len(set(all_paths)) != len(all_paths):
        raise ValueError("Input, output, and temporary file paths must be distinct.")

    for tmp_path in tmp_files:
        if tmp_path.exists() or tmp_path.is_symlink():
            raise FileExistsError(f"Temporary file already exists: {tmp_path}")

    counts, sets, dups = Counter(), defaultdict(set), defaultdict(Counter)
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
                elif xml_event == "end" and tag == "trace":
                    if root is None:
                        raise ValueError("Missing XML root element before trace end.")
                    counts["purchase_items"] += 1
                    process_trace(elem, counts["purchase_items"], items_writer, events_writer, counts, sets, dups)
                    elem.clear()
                    root.remove(elem)

        if root is None:
            raise ValueError("Empty XML document; missing 'log' root element.")

        summary_rows = build_summary_rows(counts, sets, dups, expected_counts)
        with open(summary_tmp, "w", encoding="utf-8", newline="") as summary_fh:
            writer = csv.DictWriter(summary_fh, fieldnames=SUMMARY_COLUMNS)
            writer.writeheader()
            writer.writerows(summary_rows)

        approved = all(row["status"] != "fail" for row in summary_rows)
        summary_tmp.replace(summary_csv_path)
        if approved:
            items_tmp.replace(items_csv_path)
            events_tmp.replace(events_csv_path)
        else:
            items_tmp.unlink(missing_ok=True)
            events_tmp.unlink(missing_ok=True)
        return approved, {"counts": counts, "sets": sets, "dups": dups}, summary_rows
    except Exception:
        for tmp_path in tmp_files:
            tmp_path.unlink(missing_ok=True)
        raise


def main():
    parser = argparse.ArgumentParser(description="Extract purchase items and events from an XES log.")
    parser.add_argument("xes_path", type=Path)
    parser.add_argument("items_csv_path", type=Path)
    parser.add_argument("events_csv_path", type=Path)
    parser.add_argument("summary_csv_path", type=Path)
    args = parser.parse_args()

    print(f"Input XES: {args.xes_path}")
    print(f"Output items CSV: {args.items_csv_path}")
    print(f"Output events CSV: {args.events_csv_path}")
    print(f"Output quality summary CSV: {args.summary_csv_path}")

    start_time = time.perf_counter()
    try:
        approved, state, summary_rows = extract_xes_data(
            args.xes_path,
            args.items_csv_path,
            args.events_csv_path,
            args.summary_csv_path,
            DEFAULT_EXPECTED_COUNTS,
        )
    except (OSError, ValueError, ET.ParseError) as exc:
        print(f"FAILED: {exc}", file=sys.stderr)
        sys.exit(1)

    elapsed = time.perf_counter() - start_time
    print(f"Purchase documents: {len(state['sets']['purchase_documents'])}")
    print(f"Purchase items: {state['counts']['purchase_items']}")
    print(f"Events: {state['counts']['events']}")
    print(f"Distinct activities: {len(state['sets']['distinct_activities'])}")
    print(f"Execution time (seconds): {elapsed:.2f}")

    for row in summary_rows:
        if row["status"] != "pass" or row["metric"] in DEFAULT_EXPECTED_COUNTS:
            print(
                f"  - {row['metric']}: observed={row['observed']} "
                f"expected={row['expected']} status={row['status']}"
            )

    if not approved:
        print("FAILED: One or more mandatory validations failed.")
        sys.exit(1)
    print("COMPLETED: All mandatory validations passed.")


if __name__ == "__main__":
    main()
