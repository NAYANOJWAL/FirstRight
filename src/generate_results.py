"""Generate public aggregate result tables, management review shortlist, and evidence."""

import argparse
import os
import re
import time
from pathlib import Path

import numpy as np
import pandas as pd

try:
    from statistical_analysis import (
        ELIGIBLE_WORKFLOWS,
        KNOWN_EXCLUDED_SPEND_AREAS,
        WORKFLOWS,
        compare_duration_groups,
        load_and_validate_metrics,
        recompute_first_clearing_metrics,
        summarize_duration_group,
        write_aggregate_csv,
    )
except ModuleNotFoundError:
    from src.statistical_analysis import (
        ELIGIBLE_WORKFLOWS,
        KNOWN_EXCLUDED_SPEND_AREAS,
        WORKFLOWS,
        compare_duration_groups,
        load_and_validate_metrics,
        recompute_first_clearing_metrics,
        summarize_duration_group,
        write_aggregate_csv,
    )

ISSUE_SPECS = (
    ("change_price", "change_price_n", "first_clear_change_price_n", "correction", "no_named_corrections", "Purchasing",
     "Compare original purchase-order pricing with approved price revisions and supplier terms."),
    ("change_quantity", "change_quantity_n", "first_clear_change_quantity_n", "correction", "no_named_corrections", "Purchasing",
     "Compare original order quantities with approved quantity revisions and delivery requirements."),
    ("cancel_goods_receipt", "cancel_goods_receipt_n", "first_clear_cancel_goods_receipt_n", "correction", "no_named_corrections", "Receiving",
     "Inspect goods-receipt reversal reasons and supporting receipt records."),
    ("cancel_invoice_receipt", "cancel_invoice_receipt_n", "first_clear_cancel_invoice_receipt_n", "correction", "no_named_corrections", "Accounts Payable",
     "Inspect invoice cancellation reasons and original posting records."),
    ("remove_payment_block", "block_removal_n", "first_clear_block_removal_n", "payment_control", "no_recorded_removal", "Accounts Payable",
     "Review recorded block reasons, matching evidence and release authorisation."),
)
CORRECTION_TYPE_SPECS = (
    ("Change Price", "change_price_n"),
    ("Change Quantity", "change_quantity_n"),
    ("Cancel Goods Receipt", "cancel_goods_receipt_n"),
    ("Cancel Invoice Receipt", "cancel_invoice_receipt_n"),
)
EXCLUSION_REASONS = (
    "unresolved_workflow", "consignment", "missing_or_ambiguous_creation", "creation_outside_2018",
    "no_recorded_clearing", "missing_activity_name", "incomplete_timestamps", "clearing_before_creation",
)
FTR_REASONS = ("outside_set_only", "repetition_only", "both")
EXPLANATION_FLAG_COLS = (
    "full_history_repeated_receipt", "full_history_repeated_invoice",
    "full_history_block_removal", "other_strict_failure_signal",
)
EXTRA_ITEM_DTYPES = {
    "created_month": "string", "exclusion_reason": "string", "event_count": "Int64",
    "ftr_reason": "string", "path_status": "string", "process_path": "string",
    "receipt_days": "float64", "invoice_days": "float64", "elapsed_days": "float64",
    "full_history_repeated_receipt": "boolean", "full_history_repeated_invoice": "boolean",
    "full_history_block_removal": "boolean", "other_strict_failure_signal": "boolean",
    "outside_window_correction_n": "Int64", "correction_before_invoice_n": "Int64",
    "correction_at_invoice_n": "Int64", "correction_after_invoice_n": "Int64",
    "correction_missing_invoice_n": "Int64",
}
GAP_DTYPES = {
    "case_id": "string", "pair": "string", "usable_seconds": "float64",
    "usable_count": "Int64", "excluded_seconds": "float64",
    "excluded_count": "Int64", "median_days": "float64",
}
CORRECTION_GROUPS = ("none", "one_event", "repeated_single_type", "multiple_types")
METRIC_APPLICABILITY = {
    "window_days": ("A", "B", "C"),
    "receipt_days": ("A", "B", "D"),
    "invoice_days": ("A", "B", "C"),
}

PUBLIC_COLUMNS = [
    "issue_id", "workflow", "spend_area", "area_status", "issue", "issue_family",
    "selection_reason", "brief_role", "owner", "next_check", "reference_group",
    "eligible_n", "affected_n", "event_n", "affected_rate", "affected_document_n",
    "reference_n", "reference_document_n", "other_scope_n", "mixed_type_affected_n",
    "affected_median_days", "reference_median_days", "affected_p90_days", "reference_p90_days",
    "gap_days", "gap_direction",
    "single_eligible_n", "single_affected_n", "single_reference_n", "single_gap_days", "single_gap_direction",
    "first_clear_eligible_n", "first_clear_affected_n", "first_clear_reference_n", "first_clear_gap_days", "first_clear_gap_direction",
    "common_eligible_n", "common_main_gap_days", "common_main_gap_direction", "common_first_gap_days", "common_first_gap_direction",
    "timing_status",
]
EVIDENCE_COLUMNS = [
    "issue_id", "workflow", "spend_area", "area_status", "issue", "issue_family", "scenario",
    "eligibility_definition", "source_table", "duration_field", "exposure_filter", "reference_filter",
    "reference_group", "eligible_n", "affected_n", "reference_n", "affected_document_n",
    "reference_document_n", "event_n", "other_scope_n", "mixed_type_affected_n", "affected_rate",
    "affected_median_days", "reference_median_days", "affected_p90_days", "reference_p90_days",
    "gap_days", "gap_direction", "comparison_status", "retained_from_main_n", "lost_from_main_n",
    "newly_eligible_n", "selection_reason", "brief_role", "timing_status", "sql_validation_query_id",
]
FTR_SUMMARY_COLUMNS = [
    "scope", "workflow", "created_month", "all_item_n", "recorded_clearing_n", "clearing_coverage",
    "strict_eligible_n", "strict_excluded_n", "window_eligible_n", "strict_to_window_excluded_n",
    "strict_pass_n", "strict_fail_n", "outside_set_only_n", "repetition_only_n", "both_n", "strict_ftr_rate",
    *[f"{r}_n" for r in EXCLUSION_REASONS], "zero_length_only_n", "boundary_tie_only_n", "zero_length_and_tie_n",
]
FTR_COMPARISON_COLUMNS = [
    "scope", "workflow", "created_month", "window_eligible_n", "common_strict_pass_n", "common_strict_fail_n",
    "correction_free_n", "affected_n", "common_strict_ftr_rate", "correction_free_rate", "rate_difference_pp",
    "strict_pass_correction_free_n", "strict_pass_affected_n", "strict_fail_correction_free_n", "strict_fail_affected_n",
    "repeated_receipt_n", "repeated_invoice_n", "full_history_block_removal_n",
    "other_strict_failure_signal_n", "outside_window_correction_item_n",
]
REWORK_SUMMARY_COLUMNS = [
    "scope", "workflow", "spend_area", "correction_type", "eligible_n", "affected_n", "correction_free_n",
    "event_n", "repeated_affected_n", "multiple_type_affected_n", "affected_rate", "intensity",
    "repetition_rate", "multiple_type_rate", "before_invoice_n", "at_invoice_n", "after_invoice_n",
    "missing_invoice_n", "event_share", "cumulative_event_share", "pareto_rank",
]
PROCESS_VARIANTS_COLUMNS = [
    "workflow", "path_status", "process_path", "item_n", "workflow_item_n", "complete_item_n",
    "share_of_workflow", "share_of_complete", "window_eligible_n", "median_days", "p90_days",
    "path_rank", "chart_group",
]
PROCESSING_TIME_COLUMNS = [
    "scope", "workflow", "metric", "correction_group", "population_n", "applicable_n", "valid_n",
    "excluded_n", "inapplicable_n", "valid_document_n", "min_days", "q1_days", "median_days",
    "q3_days", "iqr_days", "p90_days", "max_days",
]
BOTTLENECK_COLUMNS = [
    "workflow", "pair", "pair_item_n", "contributing_item_n", "excluded_item_n",
    "usable_transition_n", "excluded_transition_n", "usable_seconds", "excluded_seconds",
    "workflow_usable_seconds", "median_gap_days", "p90_gap_days", "waiting_share", "waiting_rank",
]
PUBLIC_FILENAMES = (
    "management_review.csv", "data_quality_summary.csv", "ftr_summary.csv", "ftr_comparison.csv",
    "rework_summary.csv", "process_variants.csv", "processing_time_summary.csv", "bottleneck_summary.csv",
)


def _is_same_file_alias(path_a, path_b):
    """Return True if both existing paths point to the same underlying file or inode."""
    if not (path_a.exists() and path_b.exists()):
        return False
    try:
        return os.path.samefile(path_a, path_b)
    except OSError:
        return False


def validate_io_paths(item_metrics_csv, quality_csv, pair_gaps_csv, output_dir, evidence_csv):
    """Validate input files, output directories, evidence separation, and path/link aliases."""
    raw_inputs = (item_metrics_csv, quality_csv, pair_gaps_csv)
    resolved_inputs = []
    for raw_p in raw_inputs:
        p = Path(raw_p)
        if not p.exists():
            raise FileNotFoundError(f"Input file not found: {p}")
        if not p.is_file():
            raise ValueError(f"Input path must be a regular file: {p}")
        resolved_inputs.append(p.resolve())

    if len(set(resolved_inputs)) != len(resolved_inputs) or any(
        _is_same_file_alias(resolved_inputs[i], resolved_inputs[j])
        for i in range(len(resolved_inputs)) for j in range(i + 1, len(resolved_inputs))
    ):
        raise ValueError("Input file paths must be distinct.")

    out_dir = Path(output_dir)
    if not out_dir.exists() or not out_dir.is_dir():
        raise FileNotFoundError(f"Output directory must already exist: {out_dir}")
    out_dir_res = out_dir.resolve()

    ev_raw = Path(evidence_csv)
    if not ev_raw.parent.exists() or not ev_raw.parent.is_dir():
        raise FileNotFoundError(f"Evidence register parent directory must already exist: {ev_raw.parent}")
    if ev_raw.is_symlink() or (ev_raw.exists() and ev_raw.is_dir()):
        raise ValueError(f"Evidence output path must be a regular file path, not a link or directory: {ev_raw}")

    ev_res = ev_raw.parent.resolve() / ev_raw.name
    if ev_res.resolve().is_relative_to(out_dir_res) or ev_res == out_dir_res:
        raise ValueError("Evidence register location must not reside inside the public output directory.")

    raw_outputs = [out_dir / name for name in PUBLIC_FILENAMES] + [ev_raw]
    resolved_outputs = []
    for out_p in raw_outputs:
        if out_p.is_symlink():
            raise ValueError(f"Output path must not be a symbolic link: {out_p}")
        if out_p.exists() and not out_p.is_file():
            raise ValueError(f"Output path exists and is not a file: {out_p}")
        resolved_outputs.append(out_p.resolve())

    all_paths = resolved_inputs + resolved_outputs
    if len(set(all_paths)) != len(all_paths):
        raise ValueError("Input and output file locations must be distinct.")

    for i, out_p in enumerate(raw_outputs):
        for in_p in raw_inputs:
            if _is_same_file_alias(out_p, Path(in_p)):
                raise ValueError(f"Output path aliases input file via link: {out_p}")
        for j in range(i + 1, len(raw_outputs)):
            if _is_same_file_alias(out_p, raw_outputs[j]):
                raise ValueError(f"Duplicate output file alias via link: {out_p}")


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
    return f"consistent_{next(iter(available))}"


def _build_next_check(base_instruction, area_status, timing_status):
    """Tailor next investigation instruction for unattributed or mixed/unavailable timing."""
    if area_status == "unattributed":
        text = "Confirm the spend-area classification first, then " + base_instruction[0].lower() + base_instruction[1:]
    else:
        text = base_instruction
    if timing_status in ("mixed_direction", "unavailable_comparison"):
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

    raw_specs = (
        ("main_window", main_mask, False, "window_eligible = TRUE (positive last_clear - created_at without boundary tie)", "sql_main_window"),
        ("single_ordered_invoice_and_clearing", single_mask, False, "window_eligible = TRUE AND invoice_count = 1 AND clearing_count = 1 AND first_invoice < first_clear", "sql_single_ordered"),
        ("first_clear_window", alt_mask, True, "first_clear_window_eligible = TRUE (positive first_clear - created_at without first-clear boundary tie)", "sql_first_clear_window"),
        ("main_window_on_common_items", common_mask, False, "window_eligible = TRUE AND first_clear_window_eligible = TRUE (last clearing endpoint)", "sql_common_main"),
        ("first_clear_on_common_items", common_mask, True, "window_eligible = TRUE AND first_clear_window_eligible = TRUE (first clearing endpoint)", "sql_common_first"),
    )
    return tuple(
        {
            "name": name, "mask": mask, "is_first_clear": is_fc,
            "duration_col": "first_clear_window_days" if is_fc else "window_days",
            "cf_col": "alt_correction_free" if is_fc else "correction_free",
            "corr_col": "alt_correction_n" if is_fc else "correction_n",
            "elig_def": elig_def, "sql_id": sql_id,
        }
        for name, mask, is_fc, elig_def, sql_id in raw_specs
    )


def _evaluate_issue_in_scenario(area_df, pop_counts, issue_spec, scen, area_status, issue_id, wf, area):
    """Compute counts, medians, P90s, gap, and scenario evidence for one candidate slice."""
    issue, main_col, fc_col, family, ref_group, owner, base_check = issue_spec
    count_col = fc_col if scen["is_first_clear"] else main_col
    dur_col = scen["duration_col"]
    eligible_n, retained_n, lost_n, new_n = pop_counts

    exp_mask = area_df[count_col] > 0 if eligible_n > 0 else pd.Series(dtype=bool)
    exp_df = area_df[exp_mask] if eligible_n > 0 else area_df
    if family == "correction":
        ref_df = area_df[area_df[scen["cf_col"]]] if eligible_n > 0 else area_df
        ref_filter = f"{scen['cf_col']} = TRUE"
    else:
        ref_df = area_df[~exp_mask] if eligible_n > 0 else area_df
        ref_filter = f"{count_col} = 0"

    comp_res = compare_duration_groups(exp_df, ref_df, duration_col=dur_col)
    g1, g2 = comp_res["group_1"], comp_res["group_2"]
    affected_n, reference_n = int(g1["item_n"]), int(g2["item_n"])
    event_n = int(exp_df[count_col].sum()) if affected_n > 0 else 0

    if family == "correction":
        other_scope_n = eligible_n - affected_n - reference_n
        assert other_scope_n >= 0, f"Overlapping exposed and reference groups for {issue_id}"
        mixed_n = int((area_df.loc[exp_mask, scen["corr_col"]] > area_df.loc[exp_mask, count_col]).sum()) if affected_n > 0 else 0
    else:
        other_scope_n, mixed_n = 0, np.nan

    if area_status == "unattributed":
        comp_status, gap_days = "unavailable_unattributed_area", np.nan
    elif affected_n == 0 or reference_n == 0:
        comp_status, gap_days = "unavailable_empty_group", np.nan
    else:
        comp_status, gap_days = "available", comp_res["gap_days"]

    return {
        "issue_id": issue_id, "workflow": wf, "spend_area": area, "area_status": area_status,
        "issue": issue, "issue_family": family, "owner": owner, "base_check": base_check,
        "reference_group": ref_group, "scenario": scen["name"],
        "eligibility_definition": scen["elig_def"], "source_table": "item_metrics",
        "duration_field": dur_col, "exposure_filter": f"{count_col} > 0", "reference_filter": ref_filter,
        "eligible_n": eligible_n, "affected_n": affected_n, "reference_n": reference_n,
        "affected_document_n": int(g1["document_n"]), "reference_document_n": int(g2["document_n"]),
        "event_n": event_n, "other_scope_n": int(other_scope_n), "mixed_type_affected_n": mixed_n,
        "affected_rate": (affected_n / eligible_n) if eligible_n > 0 else np.nan,
        "affected_median_days": g1["median"], "reference_median_days": g2["median"],
        "affected_p90_days": g1["p90"], "reference_p90_days": g2["p90"],
        "gap_days": gap_days, "gap_direction": _gap_direction(gap_days),
        "comparison_status": comp_status, "retained_from_main_n": retained_n,
        "lost_from_main_n": lost_n, "newly_eligible_n": new_n, "sql_validation_query_id": scen["sql_id"],
    }


def _validate_production_issue_totals(work, configs):
    """Verify full-dataset issue, single-ordered, and alternative totals."""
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

    main_mask, alt_mask = configs[0]["mask"], configs[2]["mask"]
    scen_frames = {c["name"]: work.loc[c["mask"]] for c in configs}
    cand_rows, evidence_rows, seen_ids = [], [], set()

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
            scen_pops = {}
            for c in configs:
                cases = set(area_slices[c["name"]]["case_id"])
                scen_pops[c["name"]] = (len(cases), len(cases & main_cases), len(main_cases - cases), len(cases - main_cases))

            for spec in ISSUE_SPECS:
                issue = spec[0]
                issue_id = make_issue_id(wf, issue, area)
                assert issue_id not in seen_ids, f"Duplicate issue_id: {issue_id}"
                seen_ids.add(issue_id)

                per_scen = {
                    c["name"]: _evaluate_issue_in_scenario(
                        area_slices[c["name"]], scen_pops[c["name"]], spec, c, area_status, issue_id, wf, area,
                    )
                    for c in configs
                }
                timing_status = _overall_timing_status([per_scen[c["name"]]["gap_direction"] for c in configs])
                for c in configs:
                    evidence_rows.append({**per_scen[c["name"]], "timing_status": timing_status})

                m, cm, cf = per_scen["main_window"], per_scen["main_window_on_common_items"], per_scen["first_clear_on_common_items"]
                assert cm["eligible_n"] == cf["eligible_n"], f"Common window mismatch in {issue_id}"
                s, fc = per_scen["single_ordered_invoice_and_clearing"], per_scen["first_clear_window"]

                cand_rows.append({
                    **{k: m[k] for k in (
                        "issue_id", "workflow", "spend_area", "area_status", "issue", "issue_family",
                        "owner", "base_check", "reference_group", "eligible_n", "affected_n", "event_n",
                        "affected_rate", "affected_document_n", "reference_n", "reference_document_n",
                        "other_scope_n", "mixed_type_affected_n", "affected_median_days",
                        "reference_median_days", "affected_p90_days", "reference_p90_days",
                        "gap_days", "gap_direction",
                    )},
                    "single_eligible_n": s["eligible_n"], "single_affected_n": s["affected_n"],
                    "single_reference_n": s["reference_n"], "single_gap_days": s["gap_days"],
                    "single_gap_direction": s["gap_direction"],
                    "first_clear_eligible_n": fc["eligible_n"], "first_clear_affected_n": fc["affected_n"],
                    "first_clear_reference_n": fc["reference_n"], "first_clear_gap_days": fc["gap_days"],
                    "first_clear_gap_direction": fc["gap_direction"],
                    "common_eligible_n": cm["eligible_n"], "common_main_gap_days": cm["gap_days"],
                    "common_main_gap_direction": cm["gap_direction"], "common_first_gap_days": cf["gap_days"],
                    "common_first_gap_direction": cf["gap_direction"], "timing_status": timing_status,
                })

    return pd.DataFrame(cand_rows), pd.DataFrame(evidence_rows)


def select_management_review(candidates_df):
    """Select top-volume and top-rate issues per workflow/issue plus the two brief findings."""
    eligible = candidates_df[(candidates_df["eligible_n"] > 0) & (candidates_df["affected_n"] > 0)].copy()

    selection_reasons = {}
    for _, grp in eligible.groupby(["workflow", "issue"], sort=True):
        top_vol = grp.sort_values(["affected_n", "affected_rate", "spend_area"], ascending=[False, False, True], kind="mergesort").iloc[0]
        top_rate = grp.sort_values(["affected_rate", "affected_n", "spend_area"], ascending=[False, False, True], kind="mergesort").iloc[0]
        if top_vol["issue_id"] == top_rate["issue_id"]:
            selection_reasons[top_vol["issue_id"]] = "highest_volume_and_rate"
        else:
            selection_reasons[top_vol["issue_id"]] = "highest_volume"
            selection_reasons[top_rate["issue_id"]] = "highest_rate"

    brief_roles = {}
    corr_pool = eligible[eligible["issue_family"] == "correction"]
    if not corr_pool.empty:
        f1 = corr_pool.sort_values(["affected_n", "affected_rate", "workflow", "spend_area", "issue"], ascending=[False, False, True, True, True], kind="mergesort").iloc[0]
        brief_roles[f1["issue_id"]] = "high_volume_correction"

    b_rem_pool = eligible[(eligible["workflow"] == "B") & (eligible["issue"] == "remove_payment_block") & (eligible["area_status"] == "known")]
    if not b_rem_pool.empty:
        f2 = b_rem_pool.sort_values(["affected_rate", "affected_n", "spend_area"], ascending=[False, False, True], kind="mergesort").iloc[0]
        brief_roles[f2["issue_id"]] = "contrasting_removal_rate"
        selection_reasons.setdefault(f2["issue_id"], "brief_rate_contrast")

    selected = candidates_df[candidates_df["issue_id"].isin(selection_reasons)].copy()
    selected["selection_reason"] = selected["issue_id"].map(selection_reasons)
    selected["brief_role"] = selected["issue_id"].map(brief_roles)
    selected["next_check"] = [
        _build_next_check(base_c, a_stat, t_stat)
        for base_c, a_stat, t_stat in zip(selected["base_check"], selected["area_status"], selected["timing_status"])
    ]
    return selected.sort_values(["workflow", "issue", "spend_area"], kind="mergesort").reset_index(drop=True)[PUBLIC_COLUMNS]


def attach_evidence_metadata(evidence_df, review_df):
    """Map review selection reasons and brief roles onto the full evidence register."""
    ev = evidence_df.copy()
    ev["selection_reason"] = ev["issue_id"].map(dict(zip(review_df["issue_id"], review_df["selection_reason"])))
    ev["brief_role"] = ev["issue_id"].map(dict(zip(review_df["issue_id"], review_df["brief_role"])))
    return ev.sort_values(["workflow", "issue", "spend_area", "scenario"], kind="mergesort").reset_index(drop=True)[EVIDENCE_COLUMNS]


def load_extended_item_data(item_metrics_csv, quality_csv, pair_gaps_csv, check_expected_counts=True):
    """Load validated base metrics, additional item columns, quality summary, and pair gaps."""
    base_df = load_and_validate_metrics(item_metrics_csv, check_expected_counts=check_expected_counts)

    missing_cols = [c for c in EXTRA_ITEM_DTYPES if c not in base_df.columns]
    if missing_cols:
        extra_dtypes = {"case_id": "string", **{c: EXTRA_ITEM_DTYPES[c] for c in missing_cols}}
        extra_df = pd.read_csv(
            item_metrics_csv, usecols=list(extra_dtypes), dtype=extra_dtypes,
            keep_default_na=False, na_values=[""], true_values=["t"], false_values=["f"],
        )
        if extra_df["case_id"].isna().any() or not extra_df["case_id"].is_unique:
            raise ValueError("Supplementary item columns contain missing or duplicate case_id values.")
        if len(extra_df) != len(base_df) or set(extra_df["case_id"]) != set(base_df["case_id"]):
            raise ValueError("Case ID coverage mismatch when merging additional item columns.")
        full_df = base_df.merge(extra_df, on="case_id", how="inner", validate="one_to_one")
        if len(full_df) != len(base_df):
            raise ValueError("Item population changed when merging additional columns.")
    else:
        full_df = base_df

    quality_df = load_and_validate_quality_summary(quality_csv, check_expected_counts=check_expected_counts)
    gaps_df = load_and_validate_pair_gaps(pair_gaps_csv, full_df, check_expected_counts=check_expected_counts)
    return full_df, quality_df, gaps_df


def load_and_validate_quality_summary(quality_csv, check_expected_counts=True):
    """Validate and preserve the original extraction data-quality summary."""
    q_df = pd.read_csv(
        quality_csv,
        dtype={"metric": "string", "expected": "Int64", "observed": "Int64", "status": "string"},
        keep_default_na=False, na_values=[""],
    )
    if list(q_df.columns) != ["metric", "expected", "observed", "status"]:
        raise ValueError("Unexpected columns in quality summary CSV.")
    if q_df["metric"].isna().any() or not q_df["metric"].is_unique or not q_df["status"].isin(["pass", "info"]).all():
        raise ValueError("Invalid or failed rows found in data quality summary.")

    if check_expected_counts:
        if len(q_df) != 33:
            raise ValueError(f"Expected 33 quality-summary rows, found {len(q_df)}.")
        q_map = q_df.set_index("metric")
        checks = {
            "purchase_documents": (76349, 76349, "pass"),
            "purchase_items": (251734, 251734, "pass"),
            "events": (1595923, 1595923, "pass"),
            "distinct_activities": (42, 42, "pass"),
        }
        for m, (exp_v, obs_v, stat) in checks.items():
            row = q_map.loc[m]
            if int(row["expected"]) != exp_v or int(row["observed"]) != obs_v or row["status"] != stat:
                raise ValueError(f"Source count verification failed in quality summary for {m}.")
        if int(q_map.loc["missing_item_field_spend_area_text", "observed"]) != 3289:
            raise ValueError("Unexpected missing spend_area count in quality summary.")
    return q_df


def load_and_validate_pair_gaps(pair_gaps_csv, full_df, check_expected_counts=True):
    """Load and validate item_pair_gaps.csv against window-eligible cases."""
    gaps_df = pd.read_csv(pair_gaps_csv, dtype=GAP_DTYPES, keep_default_na=False, na_values=[""])
    if list(gaps_df.columns) != list(GAP_DTYPES):
        raise ValueError("Unexpected columns in item_pair_gaps.csv.")
    if gaps_df[["case_id", "pair", "usable_seconds", "usable_count", "excluded_seconds", "excluded_count"]].isna().any().any():
        raise ValueError("Missing required keys or counts in item_pair_gaps.csv.")
    if gaps_df.duplicated(subset=["case_id", "pair"]).any():
        raise ValueError("Duplicate (case_id, pair) keys found in item_pair_gaps.csv.")
    if check_expected_counts and len(gaps_df) != 887303:
        raise ValueError(f"Expected 887,303 pair-gap rows, found {len(gaps_df)}.")

    win_cases = set(full_df.loc[full_df["window_eligible"], "case_id"])
    if not set(gaps_df["case_id"]).issubset(win_cases):
        raise ValueError("Pair gaps contain cases outside the window-eligible population.")

    if (gaps_df[["usable_seconds", "excluded_seconds", "usable_count", "excluded_count"]] < 0).any().any():
        raise ValueError("Negative counts or durations found in item_pair_gaps.csv.")
    if (gaps_df["usable_count"] + gaps_df["excluded_count"] <= 0).any():
        raise ValueError("Transition row found with zero usable and zero excluded count.")

    zero_usable = gaps_df["usable_count"].eq(0)
    if not (gaps_df["median_days"].isna() == zero_usable).fillna(False).all():
        raise ValueError("median_days must be missing strictly when usable_count == 0.")
    if (gaps_df.loc[~zero_usable, "median_days"] < 0).any():
        raise ValueError("Negative median_days found in item_pair_gaps.csv.")
    return gaps_df


def _iter_ftr_scopes(df):
    """Yield (scope, workflow, created_month, subset) matching total, workflow, and month keys."""
    yield "total", "total", np.nan, df
    for wf in WORKFLOWS:
        yield "workflow", wf, np.nan, df[df["workflow"] == wf]
    work = df.assign(_month=df["created_month"].fillna("unknown"))
    for (wf, mon), sub in work.groupby(["workflow", "_month"], sort=True):
        yield "month", wf, mon, sub


def build_ftr_summary(df):
    """Build coverage, exclusion-reason, and strict-FTR summary rows across scopes."""
    rows = []
    for scope, wf, mon, sub in _iter_ftr_scopes(df):
        all_n = len(sub)
        cleared_n = int((sub["clearing_count"] > 0).sum())
        strict = sub["strict_eligible"].to_numpy(dtype=bool)
        win = sub["window_eligible"].to_numpy(dtype=bool)
        strict_sub = sub.loc[strict]
        strict_n, win_n = int(strict.sum()), int(win.sum())
        pass_n = int(strict_sub["strict_pass"].sum()) if strict_n > 0 else 0
        fail_n = strict_n - pass_n

        excl_sub = sub.loc[~strict]
        excl_counts = {f"{r}_n": int((excl_sub["exclusion_reason"] == r).sum()) for r in EXCLUSION_REASONS}
        sw = sub.loc[strict & ~win]
        is_zero = (sw["last_clear"] == sw["created_at"]) if len(sw) > 0 else pd.Series(dtype=bool)
        is_tie = sw["boundary_tie"].fillna(False) if len(sw) > 0 else pd.Series(dtype=bool)

        row = {
            "scope": scope, "workflow": wf, "created_month": mon,
            "all_item_n": all_n, "recorded_clearing_n": cleared_n,
            "clearing_coverage": (cleared_n / all_n) if all_n > 0 else np.nan,
            "strict_eligible_n": strict_n, "strict_excluded_n": all_n - strict_n,
            "window_eligible_n": win_n, "strict_to_window_excluded_n": strict_n - win_n,
            "strict_pass_n": pass_n, "strict_fail_n": fail_n,
            **{f"{r}_n": int((strict_sub["ftr_reason"] == r).sum()) if strict_n > 0 else 0 for r in FTR_REASONS},
            "strict_ftr_rate": (pass_n / strict_n) if strict_n > 0 else np.nan,
            **excl_counts,
            "zero_length_only_n": int((is_zero & ~is_tie).sum()) if len(sw) > 0 else 0,
            "boundary_tie_only_n": int((~is_zero & is_tie).sum()) if len(sw) > 0 else 0,
            "zero_length_and_tie_n": int((is_zero & is_tie).sum()) if len(sw) > 0 else 0,
        }
        assert sum(excl_counts.values()) == row["strict_excluded_n"]
        assert row["zero_length_only_n"] + row["boundary_tie_only_n"] + row["zero_length_and_tie_n"] == row["strict_to_window_excluded_n"]
        rows.append(row)
    return pd.DataFrame(rows, columns=FTR_SUMMARY_COLUMNS)


def build_ftr_comparison(df):
    """Compare strict FTR and correction-free rates on the shared window population."""
    rows = []
    for scope, wf, mon, sub in _iter_ftr_scopes(df):
        w_sub = sub[sub["window_eligible"]]
        win_n = len(w_sub)
        sp = w_sub["strict_pass"].to_numpy(dtype=bool) if win_n > 0 else np.array([], dtype=bool)
        cf = w_sub["correction_free"].to_numpy(dtype=bool) if win_n > 0 else np.array([], dtype=bool)

        pass_n, cf_n = int(sp.sum()), int(cf.sum())
        common_rate = (pass_n / win_n) if win_n > 0 else np.nan
        cf_rate = (cf_n / win_n) if win_n > 0 else np.nan
        diff_pp = 100.0 * (cf_rate - common_rate) if win_n > 0 else np.nan

        sf_cf = w_sub.loc[~sp & cf] if win_n > 0 else w_sub
        rows.append({
            "scope": scope, "workflow": wf, "created_month": mon,
            "window_eligible_n": win_n,
            "common_strict_pass_n": pass_n, "common_strict_fail_n": win_n - pass_n,
            "correction_free_n": cf_n, "affected_n": win_n - cf_n,
            "common_strict_ftr_rate": common_rate, "correction_free_rate": cf_rate,
            "rate_difference_pp": diff_pp,
            "strict_pass_correction_free_n": int((sp & cf).sum()),
            "strict_pass_affected_n": int((sp & ~cf).sum()),
            "strict_fail_correction_free_n": len(sf_cf),
            "strict_fail_affected_n": int((~sp & ~cf).sum()),
            "repeated_receipt_n": int(sf_cf["full_history_repeated_receipt"].sum()) if len(sf_cf) > 0 else 0,
            "repeated_invoice_n": int(sf_cf["full_history_repeated_invoice"].sum()) if len(sf_cf) > 0 else 0,
            "full_history_block_removal_n": int(sf_cf["full_history_block_removal"].sum()) if len(sf_cf) > 0 else 0,
            "other_strict_failure_signal_n": int(sf_cf["other_strict_failure_signal"].sum()) if len(sf_cf) > 0 else 0,
            "outside_window_correction_item_n": int((sf_cf["outside_window_correction_n"] > 0).sum()) if len(sf_cf) > 0 else 0,
        })
    return pd.DataFrame(rows, columns=FTR_COMPARISON_COLUMNS)


def _summarize_rework_slice(scope, wf, area, sub):
    """Aggregate correction reach, intensity, repeat/multi rates, and invoice timing for a slice."""
    elig_n = len(sub)
    aff_n = int((sub["correction_n"] > 0).sum()) if elig_n > 0 else 0
    cf_n = elig_n - aff_n
    event_n = int(sub["correction_n"].sum()) if elig_n > 0 else 0
    rep_n = int(sub["has_repeat"].sum()) if elig_n > 0 else 0
    mult_n = int((sub["type_n"] > 1).sum()) if elig_n > 0 else 0
    return {
        "scope": scope, "workflow": wf, "spend_area": area, "correction_type": np.nan,
        "eligible_n": elig_n, "affected_n": aff_n, "correction_free_n": cf_n, "event_n": event_n,
        "repeated_affected_n": rep_n, "multiple_type_affected_n": mult_n,
        "affected_rate": (aff_n / elig_n) if elig_n > 0 else np.nan,
        "intensity": (event_n / aff_n) if aff_n > 0 else np.nan,
        "repetition_rate": (rep_n / aff_n) if aff_n > 0 else np.nan,
        "multiple_type_rate": (mult_n / aff_n) if aff_n > 0 else np.nan,
        "before_invoice_n": int(sub["correction_before_invoice_n"].sum()) if elig_n > 0 else 0,
        "at_invoice_n": int(sub["correction_at_invoice_n"].sum()) if elig_n > 0 else 0,
        "after_invoice_n": int(sub["correction_after_invoice_n"].sum()) if elig_n > 0 else 0,
        "missing_invoice_n": int(sub["correction_missing_invoice_n"].sum()) if elig_n > 0 else 0,
        "event_share": np.nan, "cumulative_event_share": np.nan, "pareto_rank": np.nan,
    }


def build_rework_summary(df):
    """Build 66-row rework summary covering total, workflow, spend_area, and correction_type."""
    win_df = df[df["window_eligible"]]
    rows = [_summarize_rework_slice("total", "total", np.nan, win_df)]
    for wf in WORKFLOWS:
        rows.append(_summarize_rework_slice("workflow", wf, np.nan, win_df[win_df["workflow"] == wf]))

    for wf in sorted(win_df["workflow"].unique()):
        wf_sub = win_df[win_df["workflow"] == wf]
        for area in sorted(wf_sub["spend_area"].unique()):
            rows.append(_summarize_rework_slice("spend_area", wf, area, wf_sub[wf_sub["spend_area"] == area]))

    for scope_wf, wf_sub in [("total", win_df), *[(wf, win_df[win_df["workflow"] == wf]) for wf in ELIGIBLE_WORKFLOWS]]:
        elig_n = len(wf_sub)
        type_items = [
            {
                "correction_type": c_type,
                "affected_n": int((wf_sub[col] > 0).sum()) if elig_n > 0 else 0,
                "event_n": int(wf_sub[col].sum()) if elig_n > 0 else 0,
            }
            for c_type, col in CORRECTION_TYPE_SPECS
        ]
        type_items.sort(key=lambda r: (-r["event_n"], r["correction_type"]))
        tot_events = sum(r["event_n"] for r in type_items)
        cum_events = 0
        for rank, item in enumerate(type_items, start=1):
            cum_events += item["event_n"]
            rows.append({
                "scope": "correction_type", "workflow": scope_wf, "spend_area": np.nan,
                "correction_type": item["correction_type"], "eligible_n": elig_n,
                "affected_n": item["affected_n"], "correction_free_n": np.nan,
                "event_n": item["event_n"], "repeated_affected_n": np.nan,
                "multiple_type_affected_n": np.nan,
                "affected_rate": (item["affected_n"] / elig_n) if elig_n > 0 else np.nan,
                "intensity": np.nan, "repetition_rate": np.nan, "multiple_type_rate": np.nan,
                "before_invoice_n": np.nan, "at_invoice_n": np.nan, "after_invoice_n": np.nan, "missing_invoice_n": np.nan,
                "event_share": (item["event_n"] / tot_events) if tot_events > 0 else np.nan,
                "cumulative_event_share": (cum_events / tot_events) if tot_events > 0 else np.nan,
                "pareto_rank": rank,
            })
    return pd.DataFrame(rows, columns=REWORK_SUMMARY_COLUMNS)


def build_process_variants(df):
    """Build workflow-level complete process variants and separate tied/incomplete groups."""
    rows = []
    for wf in WORKFLOWS:
        wf_df = df[df["workflow"] == wf]
        wf_n = len(wf_df)
        if wf_n == 0:
            continue

        comp_df = wf_df[wf_df["path_status"] == "complete"]
        comp_n = len(comp_df)
        if comp_n > 0:
            grouped = []
            for path_seq, sub in comp_df.groupby("process_path", sort=False):
                grouped.append((len(sub), path_seq, sub))
            grouped.sort(key=lambda x: (-x[0], x[1]))

            for rank, (item_n, path_seq, sub) in enumerate(grouped, start=1):
                win_durs = sub.loc[sub["window_eligible"], "window_days"].dropna().to_numpy(dtype=float)
                rows.append({
                    "workflow": wf, "path_status": "complete", "process_path": path_seq,
                    "item_n": item_n, "workflow_item_n": wf_n, "complete_item_n": comp_n,
                    "share_of_workflow": item_n / wf_n, "share_of_complete": item_n / comp_n,
                    "window_eligible_n": len(win_durs),
                    "median_days": float(np.quantile(win_durs, 0.50, method="linear")) if len(win_durs) > 0 else np.nan,
                    "p90_days": float(np.quantile(win_durs, 0.90, method="linear")) if len(win_durs) > 0 else np.nan,
                    "path_rank": rank,
                    "chart_group": f"path_{rank}" if (item_n > 1 and rank <= 5) else "other",
                })

        for p_stat in ("tied", "incomplete"):
            sub = wf_df[wf_df["path_status"] == p_stat]
            if len(sub) == 0:
                continue
            win_durs = sub.loc[sub["window_eligible"], "window_days"].dropna().to_numpy(dtype=float)
            rows.append({
                "workflow": wf, "path_status": p_stat, "process_path": np.nan,
                "item_n": len(sub), "workflow_item_n": wf_n, "complete_item_n": comp_n,
                "share_of_workflow": len(sub) / wf_n, "share_of_complete": np.nan,
                "window_eligible_n": len(win_durs),
                "median_days": float(np.quantile(win_durs, 0.50, method="linear")) if len(win_durs) > 0 else np.nan,
                "p90_days": float(np.quantile(win_durs, 0.90, method="linear")) if len(win_durs) > 0 else np.nan,
                "path_rank": np.nan, "chart_group": p_stat,
            })
    return pd.DataFrame(rows, columns=PROCESS_VARIANTS_COLUMNS)


def _summarize_duration_slice(scope, wf, metric, grp_lbl, pop_n, app_sub, valid_sub):
    """Assemble min, quartiles, IQR, P90, max, and population accounting for one slice."""
    stats = summarize_duration_group(valid_sub, duration_col=metric)
    valid_n = stats["item_n"]
    app_n = len(app_sub)
    vals = valid_sub[metric].to_numpy(dtype=float) if valid_n > 0 else np.array([], dtype=float)
    return {
        "scope": scope, "workflow": wf, "metric": metric, "correction_group": grp_lbl,
        "population_n": pop_n, "applicable_n": app_n, "valid_n": valid_n,
        "excluded_n": app_n - valid_n, "inapplicable_n": pop_n - app_n,
        "valid_document_n": stats["document_n"],
        "min_days": float(vals.min()) if valid_n > 0 else np.nan,
        "q1_days": stats["q1"], "median_days": stats["median"], "q3_days": stats["q3"],
        "iqr_days": stats["iqr"], "p90_days": stats["p90"],
        "max_days": float(vals.max()) if valid_n > 0 else np.nan,
    }


def build_processing_time_summary(df):
    """Build 30-row duration summary for window, receipt, invoice, and correction groups."""
    rows = []
    for metric, app_wfs in METRIC_APPLICABILITY.items():
        app_all = df[df["workflow"].isin(app_wfs)]
        rows.append(_summarize_duration_slice(
            "total", "total", metric, np.nan, len(df), app_all, app_all[app_all[metric].notna()],
        ))
        for wf in WORKFLOWS:
            wf_df = df[df["workflow"] == wf]
            app_sub = wf_df if wf in app_wfs else wf_df.iloc[0:0]
            rows.append(_summarize_duration_slice(
                "workflow", wf, metric, np.nan, len(wf_df), app_sub, app_sub[app_sub[metric].notna()],
            ))

    win_df = df[df["window_eligible"]]
    for wf in ELIGIBLE_WORKFLOWS:
        wf_win = win_df[win_df["workflow"] == wf]
        for grp in CORRECTION_GROUPS:
            sub = wf_win[wf_win["correction_group"] == grp]
            rows.append(_summarize_duration_slice("correction_group", wf, "window_days", grp, len(sub), sub, sub))
    return pd.DataFrame(rows, columns=PROCESSING_TIME_COLUMNS)


def build_bottleneck_summary(df, gaps_df):
    """Merge item_pair_gaps to workflows and rank activity pairs by usable wait share."""
    wf_lookup = df[["case_id", "workflow"]]
    merged = gaps_df.merge(wf_lookup, on="case_id", how="left", validate="many_to_one")
    if merged["workflow"].isna().any():
        raise ValueError("Missing workflow after merging item_pair_gaps.")

    rows = []
    for wf in sorted(merged["workflow"].unique()):
        wf_gaps = merged[merged["workflow"] == wf]
        wf_usable_secs = float(wf_gaps["usable_seconds"].sum())
        wf_rows = []
        for pair, sub in wf_gaps.groupby("pair", sort=True):
            usable_n = int(sub["usable_count"].sum())
            usable_secs = float(sub["usable_seconds"].sum())
            med_vals = sub.loc[sub["usable_count"] > 0, "median_days"].to_numpy(dtype=float)
            wf_rows.append({
                "workflow": wf, "pair": pair, "pair_item_n": len(sub),
                "contributing_item_n": int((sub["usable_count"] > 0).sum()),
                "excluded_item_n": int((sub["excluded_count"] > 0).sum()),
                "usable_transition_n": usable_n, "excluded_transition_n": int(sub["excluded_count"].sum()),
                "usable_seconds": usable_secs, "excluded_seconds": float(sub["excluded_seconds"].sum()),
                "workflow_usable_seconds": wf_usable_secs,
                "median_gap_days": float(np.quantile(med_vals, 0.50, method="linear")) if len(med_vals) > 0 else np.nan,
                "p90_gap_days": float(np.quantile(med_vals, 0.90, method="linear")) if len(med_vals) > 0 else np.nan,
                "waiting_share": (usable_secs / wf_usable_secs) if wf_usable_secs > 0 else np.nan,
                "waiting_rank": np.nan,
            })

        usable_rows = [r for r in wf_rows if r["usable_transition_n"] > 0]
        usable_rows.sort(key=lambda r: (-r["waiting_share"], r["pair"]))
        for rank, r in enumerate(usable_rows, start=1):
            r["waiting_rank"] = rank
        wf_rows.sort(key=lambda r: (r["waiting_rank"] if pd.notna(r["waiting_rank"]) else float("inf"), r["pair"]))
        rows.extend(wf_rows)
    return pd.DataFrame(rows, columns=BOTTLENECK_COLUMNS)


def parse_args():
    """Parse runtime input files, public output directory, and evidence CSV path."""
    parser = argparse.ArgumentParser(description="Generate all public result tables and review evidence.")
    parser.add_argument("item_metrics_csv", type=Path, help="Input item_metrics.csv path")
    parser.add_argument("output_dir", type=Path, help="Existing directory for public result CSV files")
    parser.add_argument("evidence_csv", type=Path, help="Output path for private evidence register CSV")
    parser.add_argument("--quality-csv", required=True, type=Path, help="Input extraction data_quality_summary.csv path")
    parser.add_argument("--pair-gaps-csv", required=True, type=Path, help="Input item_pair_gaps.csv path")
    return parser.parse_args()


def main():
    """Validate paths, load data, compute all tables in memory, and write CSV outputs."""
    start = time.perf_counter()
    args = parse_args()
    validate_io_paths(args.item_metrics_csv, args.quality_csv, args.pair_gaps_csv, args.output_dir, args.evidence_csv)

    df, quality_df, gaps_df = load_extended_item_data(
        args.item_metrics_csv, args.quality_csv, args.pair_gaps_csv, check_expected_counts=True,
    )
    candidates_df, raw_evidence_df = build_management_candidates(df, check_expected_counts=True)
    review_df = select_management_review(candidates_df)
    evidence_df = attach_evidence_metadata(raw_evidence_df, review_df)

    outputs = (
        ("management_review.csv", review_df, None),
        ("data_quality_summary.csv", quality_df, ["expected", "observed"]),
        ("ftr_summary.csv", build_ftr_summary(df), None),
        ("ftr_comparison.csv", build_ftr_comparison(df), None),
        ("rework_summary.csv", build_rework_summary(df), [c for c in REWORK_SUMMARY_COLUMNS if c.endswith(("_n", "_rank"))]),
        ("process_variants.csv", build_process_variants(df), [c for c in PROCESS_VARIANTS_COLUMNS if c.endswith(("_n", "_rank"))]),
        ("processing_time_summary.csv", build_processing_time_summary(df), None),
        ("bottleneck_summary.csv", build_bottleneck_summary(df, gaps_df), [c for c in BOTTLENECK_COLUMNS if c.endswith(("_n", "_rank"))]),
    )
    for name, table_df, int_cols in outputs:
        write_aggregate_csv(table_df, args.output_dir / name, int_cols=int_cols)
    write_aggregate_csv(evidence_df, args.evidence_csv)

    elapsed = time.perf_counter() - start
    for name, table_df, _ in outputs:
        print(f"{name}: {len(table_df)} rows, {table_df.shape[1]} columns")
    print(f"evidence_register: {len(evidence_df)} rows, {evidence_df.shape[1]} columns")
    print(f"Completed in {elapsed:.2f}s")


if __name__ == "__main__":
    main()
