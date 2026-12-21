"""Generate management decision-support review tables and full candidate evidence."""

import argparse
import re
import time
from pathlib import Path

import numpy as np
import pandas as pd

try:
    from statistical_analysis import (
        ELIGIBLE_WORKFLOWS,
        KNOWN_EXCLUDED_SPEND_AREAS,
        compare_duration_groups,
        load_and_validate_metrics,
        recompute_first_clearing_metrics,
        write_aggregate_csv,
    )
except ModuleNotFoundError:
    from src.statistical_analysis import (
        ELIGIBLE_WORKFLOWS,
        KNOWN_EXCLUDED_SPEND_AREAS,
        compare_duration_groups,
        load_and_validate_metrics,
        recompute_first_clearing_metrics,
        write_aggregate_csv,
    )

ISSUE_SPECS = (
    (
        "change_price",
        "change_price_n",
        "first_clear_change_price_n",
        "correction",
        "no_named_corrections",
        "Purchasing",
        "Compare original purchase-order pricing with approved price revisions and supplier terms.",
    ),
    (
        "change_quantity",
        "change_quantity_n",
        "first_clear_change_quantity_n",
        "correction",
        "no_named_corrections",
        "Purchasing",
        "Compare original order quantities with approved quantity revisions and delivery requirements.",
    ),
    (
        "cancel_goods_receipt",
        "cancel_goods_receipt_n",
        "first_clear_cancel_goods_receipt_n",
        "correction",
        "no_named_corrections",
        "Receiving",
        "Inspect goods-receipt reversal reasons and supporting receipt records.",
    ),
    (
        "cancel_invoice_receipt",
        "cancel_invoice_receipt_n",
        "first_clear_cancel_invoice_receipt_n",
        "correction",
        "no_named_corrections",
        "Accounts Payable",
        "Inspect invoice cancellation reasons and original posting records.",
    ),
    (
        "remove_payment_block",
        "block_removal_n",
        "first_clear_block_removal_n",
        "payment_control",
        "no_recorded_removal",
        "Accounts Payable",
        "Review recorded block reasons, matching evidence and release authorisation.",
    ),
)

PUBLIC_COLUMNS = [
    "issue_id",
    "workflow",
    "spend_area",
    "area_status",
    "issue",
    "issue_family",
    "selection_reason",
    "brief_role",
    "owner",
    "next_check",
    "reference_group",
    "eligible_n",
    "affected_n",
    "event_n",
    "affected_rate",
    "affected_document_n",
    "reference_n",
    "reference_document_n",
    "other_scope_n",
    "mixed_type_affected_n",
    "affected_median_days",
    "reference_median_days",
    "affected_p90_days",
    "reference_p90_days",
    "gap_days",
    "gap_direction",
    "single_eligible_n",
    "single_affected_n",
    "single_reference_n",
    "single_gap_days",
    "single_gap_direction",
    "first_clear_eligible_n",
    "first_clear_affected_n",
    "first_clear_reference_n",
    "first_clear_gap_days",
    "first_clear_gap_direction",
    "common_eligible_n",
    "common_main_gap_days",
    "common_main_gap_direction",
    "common_first_gap_days",
    "common_first_gap_direction",
    "timing_status",
]

EVIDENCE_COLUMNS = [
    "issue_id",
    "workflow",
    "spend_area",
    "area_status",
    "issue",
    "issue_family",
    "scenario",
    "eligibility_definition",
    "source_table",
    "duration_field",
    "exposure_filter",
    "reference_filter",
    "reference_group",
    "eligible_n",
    "affected_n",
    "reference_n",
    "affected_document_n",
    "reference_document_n",
    "event_n",
    "other_scope_n",
    "mixed_type_affected_n",
    "affected_rate",
    "affected_median_days",
    "reference_median_days",
    "affected_p90_days",
    "reference_p90_days",
    "gap_days",
    "gap_direction",
    "comparison_status",
    "retained_from_main_n",
    "lost_from_main_n",
    "newly_eligible_n",
    "selection_reason",
    "brief_role",
    "timing_status",
    "sql_validation_query_id",
]


def make_issue_id(workflow, issue, spend_area):
    """Build a stable lowercase snake_case issue identifier from the three dimensions."""
    cleaned = f"{workflow}_{issue}_{spend_area}".lower().replace("&", " and ")
    return re.sub(r"[^a-z0-9]+", "_", cleaned).strip("_")


def _gap_direction(gap_days):
    """Convert a numeric duration difference into a directional label."""
    if pd.isna(gap_days):
        return "unavailable"
    return "positive" if gap_days > 0 else ("negative" if gap_days < 0 else "zero")


def _overall_timing_status(directions):
    """Summarise direction stability across the five main and alternative scenarios."""
    available = {d for d in directions if d != "unavailable"}
    if len(available) > 1:
        return "mixed_direction"
    if "unavailable" in directions:
        return "unavailable_comparison"
    only_dir = next(iter(available))
    return f"consistent_{only_dir}"


def _build_next_check(base_instruction, area_status, timing_status):
    """Tailor next investigation instruction for unattributed or mixed/unavailable timing."""
    needs_caution = timing_status in ("mixed_direction", "unavailable_comparison")
    if area_status == "unattributed":
        text = "Confirm the spend-area classification first, then " + base_instruction[0].lower() + base_instruction[1:]
    else:
        text = base_instruction
    if needs_caution:
        text = f"{text} Check supporting records before considering procedure changes."
    return text


def _scenario_configs(work):
    """Define the five established main and alternative scenario populations."""
    main_mask = work["window_eligible"].to_numpy(dtype=bool)
    alt_mask = work["first_clear_window_eligible"].to_numpy(dtype=bool)
    single_mask = (
        main_mask
        & work["invoice_count"].eq(1).to_numpy()
        & work["clearing_count"].eq(1).to_numpy()
        & work["first_invoice"].notna().to_numpy()
        & work["first_clear"].notna().to_numpy()
        & (work["first_invoice"] < work["first_clear"]).fillna(False).to_numpy()
    )
    common_mask = main_mask & alt_mask

    return (
        {
            "name": "main_window",
            "prefix": "",
            "mask": main_mask,
            "duration_col": "window_days",
            "is_first_clear": False,
            "cf_col": "correction_free",
            "corr_col": "correction_n",
            "elig_def": "window_eligible = TRUE (positive last_clear - created_at without boundary tie)",
            "sql_id": "sql_main_window",
        },
        {
            "name": "single_ordered_invoice_and_clearing",
            "prefix": "single_",
            "mask": single_mask,
            "duration_col": "window_days",
            "is_first_clear": False,
            "cf_col": "correction_free",
            "corr_col": "correction_n",
            "elig_def": "window_eligible = TRUE AND invoice_count = 1 AND clearing_count = 1 AND first_invoice < first_clear",
            "sql_id": "sql_single_ordered",
        },
        {
            "name": "first_clear_window",
            "prefix": "first_clear_",
            "mask": alt_mask,
            "duration_col": "first_clear_window_days",
            "is_first_clear": True,
            "cf_col": "alt_correction_free",
            "corr_col": "alt_correction_n",
            "elig_def": "first_clear_window_eligible = TRUE (positive first_clear - created_at without first-clear boundary tie)",
            "sql_id": "sql_first_clear_window",
        },
        {
            "name": "main_window_on_common_items",
            "prefix": "common_main_",
            "mask": common_mask,
            "duration_col": "window_days",
            "is_first_clear": False,
            "cf_col": "correction_free",
            "corr_col": "correction_n",
            "elig_def": "window_eligible = TRUE AND first_clear_window_eligible = TRUE (last clearing endpoint)",
            "sql_id": "sql_common_main",
        },
        {
            "name": "first_clear_on_common_items",
            "prefix": "common_first_",
            "mask": common_mask,
            "duration_col": "first_clear_window_days",
            "is_first_clear": True,
            "cf_col": "alt_correction_free",
            "corr_col": "alt_correction_n",
            "elig_def": "window_eligible = TRUE AND first_clear_window_eligible = TRUE (first clearing endpoint)",
            "sql_id": "sql_common_first",
        },
    )


def _evaluate_issue_in_scenario(area_df, main_cases, issue_spec, scen, area_status, issue_id, wf, area):
    """Compute counts, medians, P90s, gap, and scenario evidence for one candidate slice."""
    issue, main_col, fc_col, family, ref_group, owner, base_check = issue_spec
    count_col = fc_col if scen["is_first_clear"] else main_col
    dur_col = scen["duration_col"]

    eligible_n = len(area_df)
    scen_cases = set(area_df["case_id"])
    retained_n = len(scen_cases & main_cases)
    lost_n = len(main_cases - scen_cases)
    new_n = len(scen_cases - main_cases)

    exp_mask = area_df[count_col] > 0 if eligible_n > 0 else pd.Series(dtype=bool)
    exp_df = area_df[exp_mask] if eligible_n > 0 else area_df
    if family == "correction":
        ref_df = area_df[area_df[scen["cf_col"]]] if eligible_n > 0 else area_df
        exp_filter = f"{count_col} > 0"
        ref_filter = f"{scen['cf_col']} = TRUE"
    else:
        ref_df = area_df[~exp_mask] if eligible_n > 0 else area_df
        exp_filter = f"{count_col} > 0"
        ref_filter = f"{count_col} = 0"

    comp_res = compare_duration_groups(exp_df, ref_df, duration_col=dur_col)
    g1, g2 = comp_res["group_1"], comp_res["group_2"]
    affected_n = int(g1["item_n"])
    reference_n = int(g2["item_n"])
    event_n = int(exp_df[count_col].sum()) if affected_n > 0 else 0

    if family == "correction":
        other_scope_n = eligible_n - affected_n - reference_n
        assert other_scope_n >= 0, f"Overlapping exposed and reference groups for {issue_id}"
        mixed_n = int((area_df.loc[exp_mask, scen["corr_col"]] > area_df.loc[exp_mask, count_col]).sum()) if affected_n > 0 else 0
    else:
        other_scope_n = 0
        mixed_n = np.nan

    if area_status == "unattributed":
        comp_status = "unavailable_unattributed_area"
        gap_days = np.nan
    elif affected_n == 0 or reference_n == 0:
        comp_status = "unavailable_empty_group"
        gap_days = np.nan
    else:
        comp_status = "available"
        gap_days = comp_res["gap_days"]

    return {
        "issue_id": issue_id,
        "workflow": wf,
        "spend_area": area,
        "area_status": area_status,
        "issue": issue,
        "issue_family": family,
        "owner": owner,
        "base_check": base_check,
        "reference_group": ref_group,
        "scenario": scen["name"],
        "eligibility_definition": scen["elig_def"],
        "source_table": "item_metrics",
        "duration_field": dur_col,
        "exposure_filter": exp_filter,
        "reference_filter": ref_filter,
        "eligible_n": int(eligible_n),
        "affected_n": affected_n,
        "reference_n": reference_n,
        "affected_document_n": int(g1["document_n"]),
        "reference_document_n": int(g2["document_n"]),
        "event_n": event_n,
        "other_scope_n": int(other_scope_n),
        "mixed_type_affected_n": mixed_n,
        "affected_rate": (affected_n / eligible_n) if eligible_n > 0 else np.nan,
        "affected_median_days": g1["median"],
        "reference_median_days": g2["median"],
        "affected_p90_days": g1["p90"],
        "reference_p90_days": g2["p90"],
        "gap_days": gap_days,
        "gap_direction": _gap_direction(gap_days),
        "comparison_status": comp_status,
        "retained_from_main_n": int(retained_n),
        "lost_from_main_n": int(lost_n),
        "newly_eligible_n": int(new_n),
        "sql_validation_query_id": scen["sql_id"],
    }


def _validate_production_issue_totals(work, configs):
    """Verify full-dataset issue, union, single-ordered, and alternative totals."""
    scen_map = {c["name"]: c["mask"] for c in configs}
    if int(scen_map["single_ordered_invoice_and_clearing"].sum()) != 172989:
        raise ValueError("Unexpected single_ordered_invoice_and_clearing count.")
    if int(scen_map["main_window_on_common_items"].sum()) != 183005:
        raise ValueError("Unexpected common-window eligibility count.")

    main_df = work.loc[scen_map["main_window"]]
    expected = {
        "change_price_n": (8957, 10020),
        "change_quantity_n": (12573, 15507),
        "cancel_goods_receipt_n": (1188, 1604),
        "cancel_invoice_receipt_n": (5071, 5654),
        "block_removal_n": (50427, 51629),
    }
    for col, (exp_items, exp_events) in expected.items():
        got = (int((main_df[col] > 0).sum()), int(main_df[col].sum()))
        if got != (exp_items, exp_events):
            raise ValueError(f"Main-window mismatch for {col}: {got} != {(exp_items, exp_events)}")


def build_management_candidates(df, check_expected_counts=True):
    """Build wide candidate summaries and full five-scenario evidence rows."""
    work = df.join(recompute_first_clearing_metrics(df))
    configs = _scenario_configs(work)
    if check_expected_counts:
        _validate_production_issue_totals(work, configs)

    main_mask = configs[0]["mask"]
    alt_mask = configs[2]["mask"]
    scen_frames = {c["name"]: work.loc[c["mask"]] for c in configs}

    cand_rows = []
    evidence_rows = []
    seen_ids = set()

    for wf in ELIGIBLE_WORKFLOWS:
        wf_areas = sorted(set(work.loc[(work["workflow"] == wf) & (main_mask | alt_mask), "spend_area"]))
        for area in wf_areas:
            area_status = "unattributed" if area in KNOWN_EXCLUDED_SPEND_AREAS else "known"
            area_slices = {
                c["name"]: scen_frames[c["name"]][
                    (scen_frames[c["name"]]["workflow"] == wf) & (scen_frames[c["name"]]["spend_area"] == area)
                ]
                for c in configs
            }
            main_cases = set(area_slices["main_window"]["case_id"])

            for spec in ISSUE_SPECS:
                issue = spec[0]
                issue_id = make_issue_id(wf, issue, area)
                assert issue_id not in seen_ids, f"Duplicate issue_id: {issue_id}"
                seen_ids.add(issue_id)

                per_scen = {}
                for c in configs:
                    res = _evaluate_issue_in_scenario(
                        area_slices[c["name"]], main_cases, spec, c, area_status, issue_id, wf, area,
                    )
                    per_scen[c["name"]] = res

                directions = [per_scen[c["name"]]["gap_direction"] for c in configs]
                timing_status = _overall_timing_status(directions)
                for c in configs:
                    row_ev = {**per_scen[c["name"]], "timing_status": timing_status}
                    evidence_rows.append(row_ev)

                m = per_scen["main_window"]
                s = per_scen["single_ordered_invoice_and_clearing"]
                fc = per_scen["first_clear_window"]
                cm = per_scen["main_window_on_common_items"]
                cf = per_scen["first_clear_on_common_items"]
                assert cm["eligible_n"] == cf["eligible_n"], f"Common window mismatch in {issue_id}"

                cand_rows.append({
                    "issue_id": issue_id,
                    "workflow": wf,
                    "spend_area": area,
                    "area_status": area_status,
                    "issue": issue,
                    "issue_family": m["issue_family"],
                    "owner": m["owner"],
                    "base_check": m["base_check"],
                    "reference_group": m["reference_group"],
                    "eligible_n": m["eligible_n"],
                    "affected_n": m["affected_n"],
                    "event_n": m["event_n"],
                    "affected_rate": m["affected_rate"],
                    "affected_document_n": m["affected_document_n"],
                    "reference_n": m["reference_n"],
                    "reference_document_n": m["reference_document_n"],
                    "other_scope_n": m["other_scope_n"],
                    "mixed_type_affected_n": m["mixed_type_affected_n"],
                    "affected_median_days": m["affected_median_days"],
                    "reference_median_days": m["reference_median_days"],
                    "affected_p90_days": m["affected_p90_days"],
                    "reference_p90_days": m["reference_p90_days"],
                    "gap_days": m["gap_days"],
                    "gap_direction": m["gap_direction"],
                    "single_eligible_n": s["eligible_n"],
                    "single_affected_n": s["affected_n"],
                    "single_reference_n": s["reference_n"],
                    "single_gap_days": s["gap_days"],
                    "single_gap_direction": s["gap_direction"],
                    "first_clear_eligible_n": fc["eligible_n"],
                    "first_clear_affected_n": fc["affected_n"],
                    "first_clear_reference_n": fc["reference_n"],
                    "first_clear_gap_days": fc["gap_days"],
                    "first_clear_gap_direction": fc["gap_direction"],
                    "common_eligible_n": cm["eligible_n"],
                    "common_main_gap_days": cm["gap_days"],
                    "common_main_gap_direction": cm["gap_direction"],
                    "common_first_gap_days": cf["gap_days"],
                    "common_first_gap_direction": cf["gap_direction"],
                    "timing_status": timing_status,
                })

    return pd.DataFrame(cand_rows), pd.DataFrame(evidence_rows)


def select_management_review(candidates_df):
    """Select top-volume and top-rate issues per workflow/issue plus the two brief findings."""
    eligible = candidates_df[(candidates_df["eligible_n"] > 0) & (candidates_df["affected_n"] > 0)].copy()

    vol_pick = {}
    rate_pick = {}
    for (wf, issue), grp in eligible.groupby(["workflow", "issue"], sort=True):
        top_vol = grp.sort_values(
            ["affected_n", "affected_rate", "spend_area"],
            ascending=[False, False, True],
            kind="mergesort",
        ).iloc[0]
        top_rate = grp.sort_values(
            ["affected_rate", "affected_n", "spend_area"],
            ascending=[False, False, True],
            kind="mergesort",
        ).iloc[0]
        vol_pick[(wf, issue)] = top_vol["issue_id"]
        rate_pick[(wf, issue)] = top_rate["issue_id"]

    selection_reasons = {}
    for key in sorted(vol_pick):
        v_id, r_id = vol_pick[key], rate_pick[key]
        if v_id == r_id:
            selection_reasons[v_id] = "highest_volume_and_rate"
        else:
            selection_reasons[v_id] = "highest_volume"
            selection_reasons[r_id] = "highest_rate"

    # Two brief findings selected strictly by Section 10 criteria
    brief_roles = {}
    corr_pool = eligible[eligible["issue_family"] == "correction"]
    if not corr_pool.empty:
        f1 = corr_pool.sort_values(
            ["affected_n", "affected_rate", "workflow", "spend_area", "issue"],
            ascending=[False, False, True, True, True],
            kind="mergesort",
        ).iloc[0]
        brief_roles[f1["issue_id"]] = "high_volume_correction"

    b_rem_pool = eligible[
        (eligible["workflow"] == "B")
        & (eligible["issue"] == "remove_payment_block")
        & (eligible["area_status"] == "known")
    ]
    if not b_rem_pool.empty:
        f2 = b_rem_pool.sort_values(
            ["affected_rate", "affected_n", "spend_area"],
            ascending=[False, False, True],
            kind="mergesort",
        ).iloc[0]
        brief_roles[f2["issue_id"]] = "contrasting_removal_rate"
        if f2["issue_id"] not in selection_reasons:
            selection_reasons[f2["issue_id"]] = "brief_rate_contrast"

    selected = candidates_df[candidates_df["issue_id"].isin(selection_reasons)].copy()
    selected["selection_reason"] = selected["issue_id"].map(selection_reasons)
    selected["brief_role"] = selected["issue_id"].map(brief_roles)
    selected["next_check"] = [
        _build_next_check(base_c, a_stat, t_stat)
        for base_c, a_stat, t_stat in zip(selected["base_check"], selected["area_status"], selected["timing_status"])
    ]
    selected = selected.sort_values(["workflow", "issue", "spend_area"], kind="mergesort").reset_index(drop=True)
    return selected[PUBLIC_COLUMNS]


def attach_evidence_metadata(evidence_df, review_df):
    """Map review selection reasons and brief roles onto the full evidence register."""
    ev = evidence_df.copy()
    reason_map = dict(zip(review_df["issue_id"], review_df["selection_reason"]))
    role_map = dict(zip(review_df["issue_id"], review_df["brief_role"]))
    ev["selection_reason"] = ev["issue_id"].map(reason_map)
    ev["brief_role"] = ev["issue_id"].map(role_map)
    ev = ev.sort_values(["workflow", "issue", "spend_area", "scenario"], kind="mergesort").reset_index(drop=True)
    return ev[EVIDENCE_COLUMNS]


def parse_args():
    """Parse runtime item_metrics CSV, public output directory, and evidence CSV path."""
    parser = argparse.ArgumentParser(description="Generate management review shortlist and evidence register.")
    parser.add_argument("item_metrics_csv", type=Path, help="Input item_metrics.csv path")
    parser.add_argument("output_dir", type=Path, help="Directory for management_review.csv")
    parser.add_argument("evidence_csv", type=Path, help="Output path for private evidence register CSV")
    return parser.parse_args()


def main():
    """Run candidate evaluation, shortlist selection, and CSV exports."""
    start = time.perf_counter()
    args = parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    args.evidence_csv.parent.mkdir(parents=True, exist_ok=True)

    df = load_and_validate_metrics(args.item_metrics_csv, check_expected_counts=True)
    candidates_df, raw_evidence_df = build_management_candidates(df, check_expected_counts=True)
    review_df = select_management_review(candidates_df)
    evidence_df = attach_evidence_metadata(raw_evidence_df, review_df)

    write_aggregate_csv(review_df, args.output_dir / "management_review.csv")
    write_aggregate_csv(evidence_df, args.evidence_csv)

    elapsed = time.perf_counter() - start
    print(f"management_review.csv: {len(review_df)} rows, {review_df.shape[1]} columns")
    print(f"evidence_register: {len(evidence_df)} rows, {evidence_df.shape[1]} columns ({len(candidates_df)} candidates)")
    for wf in ELIGIBLE_WORKFLOWS:
        print(f"  Workflow {wf}: selected={(review_df['workflow'] == wf).sum()}")
    print(f"Completed in {elapsed:.2f}s")


if __name__ == "__main__":
    main()
