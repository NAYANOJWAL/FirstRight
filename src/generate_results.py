"""Generate public aggregate result tables, management review shortlist, and evidence."""

import argparse
import os
import re
import time
from pathlib import Path

import numpy as np
import pandas as pd
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.ticker as mticker
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch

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
SUPPLEMENTARY_FILENAMES = (
    "statistical_comparisons.csv", "sensitivity_analysis.csv", "payment_block_analysis.csv",
)
FIGURE_FILENAMES = (
    "ftr_trend.png", "rework_pareto.png", "process_map.png", "processing_time_distribution.png",
    "bottleneck_analysis.png", "rework_duration_comparison.png", "group_comparison.png",
    "payment_block_comparison.png",
)
CLR_BLUE = "#2B5B84"
CLR_TEAL = "#1E847F"
CLR_AMBER = "#D9822B"
CLR_GREY = "#64748B"
CLR_LIGHT_GREY = "#CBD5E1"
CLR_TEXT = "#1B2430"
CLR_MUTED = "#4A5568"
CLR_RUST = "#B4533C"


def _is_same_file_alias(path_a, path_b):
    """Return True if both existing paths point to the same underlying file or inode."""
    if not (path_a.exists() and path_b.exists()):
        return False
    try:
        return os.path.samefile(path_a, path_b)
    except OSError:
        return False


def validate_io_paths(
    item_metrics_csv, quality_csv, pair_gaps_csv, output_dir, evidence_csv, figures_dir=None,
):
    """Validate input files, output directories, evidence separation, and path/link aliases."""
    out_dir = Path(output_dir)
    if not out_dir.exists() or not out_dir.is_dir():
        raise FileNotFoundError(f"Output directory must already exist: {out_dir}")
    out_dir_res = out_dir.resolve()

    raw_inputs = [item_metrics_csv, quality_csv, pair_gaps_csv]
    if figures_dir is not None:
        raw_inputs.extend(out_dir / name for name in SUPPLEMENTARY_FILENAMES)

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

    ev_raw = Path(evidence_csv)
    if not ev_raw.parent.exists() or not ev_raw.parent.is_dir():
        raise FileNotFoundError(f"Evidence register parent directory must already exist: {ev_raw.parent}")
    if ev_raw.is_symlink() or (ev_raw.exists() and ev_raw.is_dir()):
        raise ValueError(f"Evidence output path must be a regular file path, not a link or directory: {ev_raw}")

    ev_res = ev_raw.parent.resolve() / ev_raw.name
    if ev_res.resolve().is_relative_to(out_dir_res) or ev_res == out_dir_res:
        raise ValueError("Evidence register location must not reside inside the public output directory.")

    raw_outputs = [out_dir / name for name in PUBLIC_FILENAMES] + [ev_raw]
    if figures_dir is not None:
        fig_dir = Path(figures_dir)
        if fig_dir.is_symlink() and not fig_dir.is_dir():
            raise ValueError(f"Figure output directory must not be an invalid symlink: {fig_dir}")
        if fig_dir.exists() and not fig_dir.is_dir():
            raise ValueError(f"Figure output directory path is not a directory: {fig_dir}")
        if fig_dir.exists():
            fig_dir_res = fig_dir.resolve()
            if ev_res.resolve().is_relative_to(fig_dir_res) or ev_res == fig_dir_res:
                raise ValueError("Evidence register location must not reside inside the figure output directory.")
        raw_outputs.extend(fig_dir / name for name in FIGURE_FILENAMES)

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
    if q_df["observed"].isna().any() or (q_df["observed"] < 0).any():
        raise ValueError("Observed values in quality summary must be present and non-negative.")

    pass_rows = q_df[q_df["status"] == "pass"]
    if pass_rows["expected"].isna().any() or (pass_rows["expected"] != pass_rows["observed"]).any():
        raise ValueError("Pass rows in quality summary must have matching non-missing expected and observed counts.")

    info_rows = q_df[q_df["status"] == "info"]
    if info_rows["expected"].notna().any():
        raise ValueError("Info rows in quality summary must leave expected blank.")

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

    gap_cases = set(gaps_df["case_id"])
    win_cases = set(full_df.loc[full_df["window_eligible"], "case_id"])
    if gap_cases != win_cases:
        raise ValueError(
            "Pair-gap case_id set must match window-eligible cases "
            f"(missing={len(win_cases - gap_cases)}, unexpected={len(gap_cases - win_cases)})."
        )

    for sec_col in ("usable_seconds", "excluded_seconds"):
        vals = gaps_df[sec_col].to_numpy(dtype=float)
        if not np.isfinite(vals).all() or (vals < 0).any():
            raise ValueError(f"Infinite or negative values found in {sec_col}.")
    if (gaps_df[["usable_count", "excluded_count"]] < 0).any().any():
        raise ValueError("Negative counts found in item_pair_gaps.csv.")
    if (gaps_df["usable_count"] + gaps_df["excluded_count"] <= 0).any():
        raise ValueError("Transition row found with zero usable and zero excluded count.")

    zero_usable = gaps_df["usable_count"].eq(0)
    if not (gaps_df["median_days"].isna() == zero_usable).fillna(False).all():
        raise ValueError("median_days must be missing strictly when usable_count == 0.")
    present_med = gaps_df.loc[~zero_usable, "median_days"].to_numpy(dtype=float)
    if not np.isfinite(present_med).all() or (present_med < 0).any():
        raise ValueError("Infinite or negative median_days found in item_pair_gaps.csv.")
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


def _style_axis(ax, grid_axis="x"):
    """Apply consistent minimal white-background styling to a Matplotlib axis."""
    ax.set_facecolor("white")
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color(CLR_LIGHT_GREY)
    ax.spines["bottom"].set_color(CLR_LIGHT_GREY)
    ax.tick_params(colors=CLR_TEXT, labelsize=8.5)
    if grid_axis in ("x", "y", "both"):
        ax.grid(axis=grid_axis, linestyle="--", linewidth=0.6, color=CLR_LIGHT_GREY, alpha=0.7)
        ax.set_axisbelow(True)


def _save_figure(fig, out_path, dpi=220):
    """Save a finished Matplotlib figure to PNG and close it immediately."""
    fig.savefig(out_path, dpi=dpi, facecolor="white", metadata={"Software": "Matplotlib"})
    plt.close(fig)


def _read_figure_tables(output_dir):
    """Read required aggregate public result tables for plotting."""
    def _load(name):
        return pd.read_csv(output_dir / name, keep_default_na=False, na_values=[""])

    return {
        "ftr_summary": _load("ftr_summary.csv"),
        "ftr_comparison": _load("ftr_comparison.csv"),
        "rework_summary": _load("rework_summary.csv"),
        "processing_time_summary": _load("processing_time_summary.csv"),
        "bottleneck_summary": _load("bottleneck_summary.csv"),
        "statistical_comparisons": _load("statistical_comparisons.csv"),
        "sensitivity_analysis": _load("sensitivity_analysis.csv"),
        "payment_block_analysis": _load("payment_block_analysis.csv"),
    }


def plot_ftr_trend(ftr_comp_df, ftr_sum_df, out_path):
    """Figure 1: Monthly Common Strict FTR, Correction-Free Rate, and Eligible Volume (2018)."""
    months = [f"2018-{m:02d}-01" for m in range(1, 13)]
    m_lbls = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    fig, axes = plt.subplots(
        2, 3, figsize=(15.5, 8.2), gridspec_kw={"height_ratios": [2.1, 1.0], "hspace": 0.14, "wspace": 0.22},
    )
    fig.patch.set_facecolor("white")

    comp_m = ftr_comp_df[(ftr_comp_df["scope"] == "month") & (ftr_comp_df["created_month"].isin(months))].copy()
    sum_m = ftr_sum_df[(ftr_sum_df["scope"] == "month") & (ftr_sum_df["created_month"].isin(months))].copy()
    comp_w = ftr_comp_df[ftr_comp_df["scope"] == "workflow"].set_index("workflow")
    sum_w = ftr_sum_df[ftr_sum_df["scope"] == "workflow"].set_index("workflow")

    x = np.arange(len(months))
    for col_idx, wf in enumerate(ELIGIBLE_WORKFLOWS):
        ax_top, ax_bot = axes[0, col_idx], axes[1, col_idx]
        w_comp = comp_m[comp_m["workflow"] == wf].set_index("created_month").reindex(months)
        w_sum = sum_m[sum_m["workflow"] == wf].set_index("created_month").reindex(months)

        elig_n = w_comp["window_eligible_n"].fillna(0).astype(int).to_numpy()
        ftr_pct = np.where(elig_n > 0, w_comp["common_strict_ftr_rate"].astype(float) * 100.0, np.nan)
        cf_pct = np.where(elig_n > 0, w_comp["correction_free_rate"].astype(float) * 100.0, np.nan)

        ax_top.plot(x, ftr_pct, color=CLR_BLUE, linestyle="-", marker="o", markersize=4.5, linewidth=2.0, label="Common-population strict FTR")
        ax_top.plot(x, cf_pct, color=CLR_TEAL, linestyle="--", marker="s", markersize=4.2, linewidth=2.0, label="Four-event correction-free rate")
        _style_axis(ax_top, grid_axis="y")
        ax_top.set_ylim(-3, 106)
        ax_top.set_yticks([0, 20, 40, 60, 80, 100])
        ax_top.yaxis.set_major_formatter(mticker.PercentFormatter(decimals=0))
        ax_top.set_xticks(x)
        ax_top.tick_params(axis="x", labelbottom=False)
        if col_idx == 0:
            ax_top.set_ylabel("Quality rate (%)", fontsize=9.5, color=CLR_TEXT, fontweight="bold")

        wf_row = comp_w.loc[wf]
        cov_den = int(w_sum["all_item_n"].fillna(0).sum())
        cov_num = int(w_sum["recorded_clearing_n"].fillna(0).sum())
        wf_cov = (cov_num / cov_den * 100.0) if cov_den > 0 else np.nan
        sub_note = f" (small monthly n={int(elig_n.min())}–{int(elig_n.max())})" if wf == "C" else ""
        ax_top.set_title(
            f"Workflow {wf} (window n = {int(wf_row['window_eligible_n']):,}{sub_note})\n"
            f"Strict: {float(wf_row['common_strict_ftr_rate']) * 100:.2f}% | "
            f"Corr-free: {float(wf_row['correction_free_rate']) * 100:.2f}% | 2018 clearing cov: {wf_cov:.2f}%",
            fontsize=9.2, color=CLR_TEXT, fontweight="bold", pad=8,
        )
        if col_idx == 0:
            ax_top.legend(loc="lower left", frameon=True, facecolor="white", edgecolor=CLR_LIGHT_GREY, fontsize=8.3)
        if wf == "C":
            ax_top.annotate(
                f"Strict FTR = 0.00% in all 12 months\n(only {int(wf_row['window_eligible_n']):,} total window items)",
                xy=(6, 0.0), xytext=(5.5, 22.0), ha="center", fontsize=8.0, color=CLR_BLUE,
                bbox=dict(boxstyle="round,pad=0.3", facecolor="white", edgecolor=CLR_LIGHT_GREY),
                arrowprops=dict(arrowstyle="->", color=CLR_BLUE, lw=0.9),
            )

        ax_bot.bar(x, elig_n, color=CLR_GREY, alpha=0.82, width=0.66)
        _style_axis(ax_bot, grid_axis="y")
        ax_bot.yaxis.set_major_formatter(mticker.StrMethodFormatter("{x:,.0f}"))
        ax_bot.set_ylim(0, max(int(elig_n.max()) * 1.24, 10))
        ax_bot.set_xticks(x)
        ax_bot.set_xticklabels(m_lbls, rotation=45, ha="right", fontsize=8.2)
        if col_idx == 0:
            ax_bot.set_ylabel("Window items", fontsize=9.0, color=CLR_TEXT, fontweight="bold")
        dec_cov = float(w_sum.loc["2018-12-01", "clearing_coverage"]) * 100.0
        ax_bot.annotate(
            f"Dec: n={elig_n[-1]:,}\n({dec_cov:.2f}% cleared)",
            xy=(11, elig_n[-1]), xytext=(8.1, float(elig_n.max()) * 0.98 if wf == "C" else float(elig_n.max()) * 0.90),
            ha="center", fontsize=7.6, color=CLR_MUTED,
            arrowprops=dict(arrowstyle="->", color=CLR_MUTED, lw=0.8),
        )
        if wf == "C":
            ax_bot.set_ylim(0, max(int(elig_n.max()) * 1.32, 10))

    jan19 = ftr_sum_df[(ftr_sum_df["scope"] == "month") & (ftr_sum_df["created_month"] == "2019-01-01")].set_index("workflow")
    jan19_txt = ", ".join(
        f"{w}={int(jan19.loc[w, 'all_item_n']):,}" if w in jan19.index else f"{w}=0"
        for w in ("A", "B", "C", "D")
    )
    d_n, u_n = int(sum_w.loc["D", "all_item_n"]), int(sum_w.loc["unresolved", "all_item_n"])
    dec_a = float(sum_m[(sum_m["workflow"] == "A") & (sum_m["created_month"] == "2018-12-01")]["clearing_coverage"].iloc[0]) * 100.0
    dec_b = float(sum_m[(sum_m["workflow"] == "B") & (sum_m["created_month"] == "2018-12-01")]["clearing_coverage"].iloc[0]) * 100.0

    fig.suptitle(
        "Monthly Quality Comparison on the Common Window Population (Creation Months Jan–Dec 2018)",
        fontsize=13.2, fontweight="bold", color=CLR_TEXT, y=0.97,
    )
    fig.subplots_adjust(left=0.065, right=0.98, top=0.865, bottom=0.195)
    fig.text(
        0.065, 0.025,
        f"Scope: 2018 common window items (A: {int(comp_w.loc['A', 'window_eligible_n']):,}; B: {int(comp_w.loc['B', 'window_eligible_n']):,}; C: {int(comp_w.loc['C', 'window_eligible_n']):,}). "
        f"Jan 2019 ({jan19_txt}), Workflow D ({d_n:,} consignment items), and unresolved ({u_n:,}) lack eligible comparison windows.\n"
        f"Observation: Correction-free rates exceed common strict FTR in every month; Dec 2018 clearing coverage drops to {dec_a:.2f}% (A) and {dec_b:.2f}% (B).\n"
        "Note: Late-year clearing coverage may be affected by the observation cutoff. Missing recorded clearing does not establish non-payment. Review later clearing records before comparing monthly performance.",
        fontsize=8.0, color=CLR_MUTED, linespacing=1.35,
    )
    _save_figure(fig, out_path)


def plot_rework_pareto(rework_df, out_path):
    """Figure 2: Pareto Chart of In-Window Correction Events and Overlapping Affected Items."""
    sub = rework_df[(rework_df["scope"] == "correction_type") & (rework_df["workflow"] == "total")].copy()
    sub = sub.sort_values("pareto_rank", kind="mergesort")
    tot_row = rework_df[(rework_df["scope"] == "total") & (rework_df["workflow"] == "total")].iloc[0]

    labels = sub["correction_type"].tolist()
    events = sub["event_n"].astype(int).to_numpy()
    items = sub["affected_n"].astype(int).to_numpy()
    cum_pct = sub["cumulative_event_share"].astype(float).to_numpy() * 100.0
    total_events = int(tot_row["event_n"])
    distinct_affected = int(tot_row["affected_n"])
    eligible_n = int(tot_row["eligible_n"])
    top2_pct = float(cum_pct[1])

    fig, ax1 = plt.subplots(figsize=(10.5, 6.6))
    fig.patch.set_facecolor("white")
    x = np.arange(len(labels))
    bars = ax1.bar(x, events, width=0.54, color=CLR_BLUE, alpha=0.90, label="Correction events (left axis)")
    _style_axis(ax1, grid_axis="y")
    ax1.set_ylim(0, max(events) * 1.25)
    ax1.yaxis.set_major_formatter(mticker.StrMethodFormatter("{x:,.0f}"))
    ax1.set_ylabel("Correction event count", fontsize=9.5, fontweight="bold", color=CLR_BLUE)
    ax1.set_xticks(x)
    ax1.set_xticklabels(labels, fontsize=9.2, color=CLR_TEXT, fontweight="bold")

    ax2 = ax1.twinx()
    ax2.plot(x, cum_pct, color=CLR_AMBER, marker="D", markersize=6, linewidth=2.2, label="Cumulative event share (right axis)")
    ax2.spines["top"].set_visible(False)
    ax2.spines["left"].set_visible(False)
    ax2.spines["right"].set_color(CLR_AMBER)
    ax2.set_ylim(0, 112)
    ax2.set_yticks([0, 20, 40, 60, 80, 100])
    ax2.yaxis.set_major_formatter(mticker.PercentFormatter(decimals=0))
    ax2.tick_params(colors=CLR_AMBER, labelsize=8.5)
    ax2.set_ylabel("Cumulative share of all correction events (%)", fontsize=9.5, fontweight="bold", color=CLR_AMBER)

    for idx, (bar, ev_n, it_n, cp) in enumerate(zip(bars, events, items, cum_pct)):
        ax1.text(
            bar.get_x() + bar.get_width() / 2.0, bar.get_height() + max(events) * 0.025,
            f"{ev_n:,} events\n({it_n:,} items)", ha="center", va="bottom", fontsize=8.4, color=CLR_TEXT, fontweight="bold",
        )
        y_off = 5.0 if idx < 3 else -9.0
        ax2.text(idx, cp + y_off, f"{cp:.2f}%", ha="center", va="center", fontsize=8.6, color=CLR_AMBER, fontweight="bold")

    h1, l1 = ax1.get_legend_handles_labels()
    h2, l2 = ax2.get_legend_handles_labels()
    ax1.legend(h1 + h2, l1 + l2, loc="center right", bbox_to_anchor=(0.98, 0.56), frameon=True, facecolor="white", edgecolor=CLR_LIGHT_GREY, fontsize=8.5)

    fig.suptitle("In-Window Correction Event Pareto Concentration (Workflows A–C Combined)", fontsize=12.8, fontweight="bold", color=CLR_TEXT, y=0.96)
    ax1.set_title(
        f"Total events: {total_events:,} | Distinct affected items: {distinct_affected:,} / {eligible_n:,} eligible | "
        f"Top 2 types share: {top2_pct:.2f}%",
        fontsize=9.3, color=CLR_MUTED, pad=10,
    )
    fig.subplots_adjust(left=0.09, right=0.90, top=0.855, bottom=0.225)
    fig.text(
        0.05, 0.025,
        f"Observation: Change Quantity (15,507 events) and Change Price (10,020) make up {top2_pct:.2f}% of all {total_events:,} correction events;\n"
        f"type-level affected-item counts overlap (27,789 sum across types vs {distinct_affected:,} unique affected items).\n"
        "Limitation & Follow-up: Quantity and price amendments are not automatically purchasing errors and may reflect buyer-approved revisions. Audit reason codes.",
        fontsize=8.0, color=CLR_MUTED, linespacing=1.35,
    )
    _save_figure(fig, out_path)


def plot_process_map(bottleneck_df, out_path):
    """Figure 3: Top Five Observed Usable Adjacent Activity Pairs per Eligible Workflow."""
    short_lbl = {
        "Create Purchase Order Item": "Create PO\nItem (CPO)",
        "Change Approval for Purchase Order": "Change Approval\nfor PO (CAP)",
        "Vendor creates invoice": "Vendor creates\ninvoice (VCI)",
        "Record Goods Receipt": "Record Goods\nReceipt (RGR)",
        "Record Invoice Receipt": "Record Invoice\nReceipt (RIR)",
        "Clear Invoice": "Clear Invoice\n(CI)",
    }
    coords = {
        "A": {
            "Create Purchase Order Item": (5.0, 8.8), "Vendor creates invoice": (5.0, 6.8),
            "Record Goods Receipt": (2.2, 4.9), "Record Invoice Receipt": (5.5, 3.0), "Clear Invoice": (5.5, 1.1),
        },
        "B": {
            "Create Purchase Order Item": (5.0, 8.8), "Vendor creates invoice": (5.0, 6.8),
            "Record Goods Receipt": (2.2, 4.9), "Record Invoice Receipt": (5.5, 3.0), "Clear Invoice": (5.5, 1.1),
        },
        "C": {
            "Create Purchase Order Item": (3.8, 8.8), "Change Approval for Purchase Order": (3.8, 6.5),
            "Vendor creates invoice": (7.9, 5.7), "Record Invoice Receipt": (5.2, 3.0), "Clear Invoice": (5.2, 1.1),
        },
    }
    edge_layout = {
        ("Create Purchase Order Item", "Vendor creates invoice"): (0.0, (6.5, 7.8)),
        ("Vendor creates invoice", "Record Goods Receipt"): (0.0, (2.3, 6.1)),
        ("Vendor creates invoice", "Record Invoice Receipt"): (-0.28, (7.9, 4.95)),
        ("Record Goods Receipt", "Record Invoice Receipt"): (0.0, (2.6, 3.7)),
        ("Record Invoice Receipt", "Clear Invoice"): (0.0, (7.0, 2.05)),
        ("Create Purchase Order Item", "Change Approval for Purchase Order"): (0.0, (5.5, 7.65)),
        ("Change Approval for Purchase Order", "Record Invoice Receipt"): (0.0, (2.9, 4.55)),
    }

    fig, axes = plt.subplots(1, 3, figsize=(16.5, 8.6), gridspec_kw={"wspace": 0.10})
    fig.patch.set_facecolor("white")

    for col_idx, wf in enumerate(ELIGIBLE_WORKFLOWS):
        ax = axes[col_idx]
        ax.set_facecolor("white")
        ax.set_xlim(0.0, 10.0)
        ax.set_ylim(0.0, 10.0)
        ax.axis("off")

        wf_all = bottleneck_df[bottleneck_df["workflow"] == wf].copy()
        usable = wf_all[wf_all["usable_transition_n"] > 0].sort_values(
            ["contributing_item_n", "pair"], ascending=[False, True], kind="mergesort",
        )
        excl_n = int((wf_all["usable_transition_n"] == 0).sum())
        top5 = usable.head(5)
        omit_usable = len(usable) - len(top5)
        wf_coords = coords[wf]

        shown_nodes = set()
        for _, row in top5.iterrows():
            src, dst = row["pair"].split(" -> ", 1)
            shown_nodes.update((src, dst))
        node_patches = {}
        for node in shown_nodes:
            x, y = wf_coords[node]
            box = FancyBboxPatch(
                (x - 1.55, y - 0.56), 3.10, 1.12, boxstyle="round,pad=0.08,rounding_size=0.18",
                facecolor="#F1F5F9", edgecolor=CLR_BLUE, linewidth=1.4, zorder=3,
            )
            ax.add_patch(box)
            node_patches[node] = box
            ax.text(x, y, short_lbl[node], ha="center", va="center", fontsize=8.3, fontweight="bold", color=CLR_TEXT, zorder=4)

        for _, row in top5.iterrows():
            src, dst = row["pair"].split(" -> ", 1)
            cnt_n = int(row["contributing_item_n"])
            med_d = float(row["median_gap_days"])
            lbl = f"{cnt_n:,} items\nmed {med_d:.1f}d"
            x1, y1 = wf_coords[src]
            x2, y2 = wf_coords[dst]

            if src == dst:
                loop = FancyArrowPatch(
                    (x1 - 1.63, y1 + 0.25), (x1 - 1.65, y1 - 0.25),
                    connectionstyle="arc3,rad=1.55", arrowstyle="-|>,head_length=6.5,head_width=3.8",
                    color=CLR_AMBER, linewidth=1.7, zorder=4,
                )
                ax.add_patch(loop)
                ax.text(1.45, 5.15, lbl, ha="center", va="center", fontsize=7.9, color=CLR_AMBER, fontweight="bold",
                        bbox=dict(boxstyle="round,pad=0.22", facecolor="white", edgecolor=CLR_LIGHT_GREY, lw=0.8), zorder=5)
                continue

            if wf == "C" and (src, dst) == ("Vendor creates invoice", "Record Invoice Receipt"):
                rad, (lx, ly) = 0.0, (7.85, 4.15)
            else:
                rad, (lx, ly) = edge_layout[(src, dst)]
            is_top1 = (src, dst) == ("Record Invoice Receipt", "Clear Invoice")
            e_clr = CLR_TEAL if is_top1 else CLR_BLUE
            arrow = FancyArrowPatch(
                (x1, y1), (x2, y2), patchA=node_patches[src], patchB=node_patches[dst],
                shrinkA=2, shrinkB=2, connectionstyle=f"arc3,rad={rad}",
                arrowstyle="-|>,head_length=7.0,head_width=4.0", color=e_clr, linewidth=2.0 if is_top1 else 1.5, zorder=4,
            )
            ax.add_patch(arrow)
            ax.text(
                lx, ly, lbl, ha="center", va="center", fontsize=7.9, color=e_clr, fontweight="bold",
                bbox=dict(boxstyle="round,pad=0.20", facecolor="white", edgecolor=CLR_LIGHT_GREY, lw=0.8), zorder=5,
            )

        ax.set_title(
            f"Workflow {wf}\nShown: {len(top5)} | Omitted usable: {omit_usable} | Excluded-only: {excl_n} (total: {len(wf_all)})",
            fontsize=9.6, fontweight="bold", color=CLR_TEXT, pad=8,
        )

    fig.suptitle(
        "Most Common Observed Adjacent Activity Pairs per Eligible Workflow (Top 5 by Distinct Contributing Items)",
        fontsize=13.0, fontweight="bold", color=CLR_TEXT, y=0.96,
    )
    fig.subplots_adjust(left=0.02, right=0.98, top=0.86, bottom=0.17)
    fig.text(
        0.025, 0.025,
        "Labels: CPO = Create Purchase Order Item | CAP = Change Approval for Purchase Order | VCI = Vendor creates invoice | RGR = Record Goods Receipt | RIR = Record Invoice Receipt | CI = Clear Invoice.\n"
        "Notes: Selection uses top 5 usable pairs by contributing_item_n descending (ties by pair name) and leaves bottleneck waiting-share rankings unchanged; Vendor creates invoice stays distinct from Record Invoice Receipt.\n"
        "Shown pairs do not belong to a single purchase path and no connecting arrows are invented. Exact timestamp ties stay outside usable transitions. Complete transition data: bottleneck_summary.csv.",
        fontsize=8.0, color=CLR_MUTED, linespacing=1.36,
    )
    _save_figure(fig, out_path)


def _make_bxp_stats(rows_df):
    """Build Matplotlib Axes.bxp dictionaries preserving actual min/max whiskers."""
    stats = []
    for _, r in rows_df.iterrows():
        stats.append({
            "med": float(r["median_days"]), "q1": float(r["q1_days"]), "q3": float(r["q3_days"]),
            "whislo": float(r["min_days"]), "whishi": float(r["max_days"]), "fliers": [],
        })
    return stats


def plot_processing_time_distribution(proc_time_df, out_path):
    """Figure 4: Linear Milestone Duration Distributions (Actual Min–Max Whiskers and P90)."""
    panels = (
        ("window_days", ("A", "B", "C"), "A. Creation to last recorded clearing (D & unresolved inapplicable)"),
        ("receipt_days", ("A", "B", "D"), "B. Creation to first recorded goods receipt (C & unresolved inapplicable)"),
        ("invoice_days", ("A", "B", "C"), "C. First recorded invoice receipt to first clearing (D & unresolved inapplicable)"),
    )
    wf_sub = proc_time_df[proc_time_df["scope"] == "workflow"].copy()
    tot_sub = proc_time_df[proc_time_df["scope"] == "total"].set_index("metric")

    fig, axes = plt.subplots(3, 1, figsize=(13.5, 9.4), sharex=True, gridspec_kw={"hspace": 0.34})
    fig.patch.set_facecolor("white")

    max_x = float(wf_sub["max_days"].dropna().max())
    for idx, (metric, wfs, title) in enumerate(panels):
        ax = axes[idx]
        sub = wf_sub[(wf_sub["metric"] == metric) & (wf_sub["workflow"].isin(wfs))].set_index("workflow").loc[list(wfs)]
        stats = _make_bxp_stats(sub)
        positions = np.arange(len(wfs))[::-1]

        bp = ax.bxp(
            stats, positions=positions, orientation="horizontal", widths=0.45, showfliers=False,
            patch_artist=True, medianprops={"color": CLR_TEXT, "linewidth": 2.0},
            whiskerprops={"color": CLR_BLUE, "linewidth": 1.3}, capprops={"color": CLR_BLUE, "linewidth": 1.3},
            boxprops={"facecolor": "#D6E4F0", "edgecolor": CLR_BLUE, "linewidth": 1.3},
        )
        _ = bp
        p90s = sub["p90_days"].astype(float).to_numpy()
        ax.scatter(p90s, positions, marker="D", s=46, color=CLR_AMBER, zorder=5)
        _style_axis(ax, grid_axis="x")
        ax.set_xlim(-8, max_x * 1.04)
        ax.set_ylim(-0.6, len(wfs) - 0.35)
        ax.set_yticks(positions)
        ax.set_yticklabels([f"Workflow {w}" for w in wfs], fontweight="bold", fontsize=9.2)
        ax.set_title(title, loc="left", fontsize=10.0, fontweight="bold", color=CLR_TEXT, pad=6)

        for y_pos, wf_code in zip(positions, wfs):
            r = sub.loc[wf_code]
            ax.text(
                1.015, y_pos,
                f"Med {float(r['median_days']):.1f}d | P90 {float(r['p90_days']):.1f}d | n = {int(r['valid_n']):,}",
                transform=ax.get_yaxis_transform(), va="center", ha="left", fontsize=8.4, color=CLR_TEXT,
            )

    axes[-1].set_xlabel("Elapsed calendar days (linear scale; zero-day valid durations retained; no observations clipped)", fontsize=9.5, fontweight="bold", color=CLR_TEXT)
    fig.suptitle("Milestone Duration Distributions by Applicable Workflow", fontsize=13.0, fontweight="bold", color=CLR_TEXT, y=0.97)
    fig.subplots_adjust(left=0.11, right=0.72, top=0.90, bottom=0.13)
    w_n = int(tot_sub.loc["window_days", "valid_n"])
    r_n = int(tot_sub.loc["receipt_days", "valid_n"])
    i_n = int(tot_sub.loc["invoice_days", "valid_n"])
    fig.text(
        0.11, 0.025,
        f"Valid population totals: Window = {w_n:,} | Receipt = {r_n:,} | Invoice = {i_n:,}. Boxes show IQR (median bar); whiskers show actual minimum to maximum; diamonds mark P90.\n"
        "Note: Panels reflect different applicable populations and potentially overlapping elapsed intervals and must never be added together.",
        fontsize=8.1, color=CLR_MUTED, linespacing=1.36,
    )
    _save_figure(fig, out_path)


def plot_bottleneck_analysis(bottleneck_df, out_path):
    """Figure 5: Top Five Activity Pairs Ranked by Share of Workflow Usable Waiting Seconds."""
    wf_panels = []
    max_bar_pct = 0.0
    for wf in ELIGIBLE_WORKFLOWS:
        wf_all = bottleneck_df[bottleneck_df["workflow"] == wf].copy()
        usable = wf_all[wf_all["usable_transition_n"] > 0].copy()
        top5 = usable.sort_values("waiting_rank", kind="mergesort").head(5)
        shares_pct = (top5["waiting_share"].astype(float) * 100.0).tolist()
        rem_pct = 100.0 - sum(shares_pct)
        plot_vals = shares_pct + [rem_pct]
        max_bar_pct = max(max_bar_pct, max(plot_vals))
        wf_panels.append((wf, usable, top5, plot_vals, shares_pct, rem_pct))

    common_xlim = float(np.ceil(max_bar_pct * 1.55 / 5.0) * 5.0)
    common_ticks = list(range(0, int(common_xlim) + 1, 10))
    label_pad = max_bar_pct * 0.015

    fig, axes = plt.subplots(3, 1, figsize=(14.5, 10.6), sharex=True, gridspec_kw={"hspace": 0.44})
    fig.patch.set_facecolor("white")

    rank1_summary = []
    for idx, (wf, usable, top5, plot_vals, shares_pct, rem_pct) in enumerate(wf_panels):
        ax = axes[idx]
        rem_cnt = len(usable) - len(top5)
        y_labels = top5["pair"].tolist() + [f"All remaining {rem_cnt} usable pairs (outside top 5)"]
        colors = [CLR_TEAL if i == 0 else CLR_BLUE for i in range(len(top5))] + [CLR_GREY]

        y = np.arange(len(plot_vals))[::-1]
        ax.barh(y, plot_vals, height=0.60, color=colors, alpha=0.90)
        _style_axis(ax, grid_axis="x")
        ax.set_xlim(0.0, common_xlim)
        ax.set_xticks(common_ticks)
        ax.xaxis.set_major_formatter(mticker.PercentFormatter(decimals=0))
        ax.tick_params(axis="x", labelbottom=True)
        ax.set_yticks(y)
        ax.set_yticklabels(y_labels, fontsize=8.4, color=CLR_TEXT)
        ax.set_title(
            f"Workflow {wf} ({len(usable)} usable pairs; rank-1 pair share = {shares_pct[0]:.2f}%)",
            loc="left", fontsize=10.0, fontweight="bold", color=CLR_TEXT, pad=6,
        )
        rank1_summary.append(f"{wf}: {shares_pct[0]:.2f}%")

        for y_pos, row_idx in zip(y[:-1], range(len(top5))):
            r = top5.iloc[row_idx]
            ax.text(
                plot_vals[row_idx] + label_pad, y_pos,
                f"{plot_vals[row_idx]:.2f}%  |  {int(r['contributing_item_n']):,} items  |  Med {float(r['median_gap_days']):.1f}d, P90 {float(r['p90_gap_days']):.1f}d",
                va="center", ha="left", fontsize=8.2, color=CLR_TEXT,
            )
        ax.text(
            rem_pct + label_pad, y[-1],
            f"{rem_pct:.2f}% remaining across {rem_cnt} omitted usable pairs",
            va="center", ha="left", fontsize=8.2, color=CLR_MUTED, style="italic",
        )

    top_pair_name = wf_panels[0][2].iloc[0]["pair"]
    axes[-1].set_xlabel("Share of total workflow usable waiting seconds (%)", fontsize=9.5, fontweight="bold", color=CLR_TEXT)
    fig.suptitle("Waiting-Time Concentration by Adjacent Activity Pair (Top 5 Waiting Ranks per Workflow)", fontsize=13.0, fontweight="bold", color=CLR_TEXT, y=0.97)
    fig.subplots_adjust(left=0.33, right=0.97, top=0.90, bottom=0.11)
    fig.text(
        0.04, 0.02,
        f"Observation: {top_pair_name} captures the largest waiting share in all three workflows ({', '.join(rank1_summary)}). Denominator = total workflow usable seconds.\n"
        "Limitation & Follow-up: Waiting shares measure observed elapsed calendar time, which may include contractual payment terms and scheduled payment runs rather than avoidable delays. Review terms alongside long gaps.",
        fontsize=8.0, color=CLR_MUTED, linespacing=1.35,
    )
    _save_figure(fig, out_path)


def plot_rework_duration_comparison(proc_time_df, out_path):
    """Figure 6: Window Duration Distributions by Exclusive Correction Group (Log10 Scale)."""
    sub = proc_time_df[(proc_time_df["scope"] == "correction_group") & (proc_time_df["metric"] == "window_days")].copy()
    grp_labels = {
        "none": "None (0 corrections)",
        "one_event": "One event",
        "repeated_single_type": "Repeated single type",
        "multiple_types": "Multiple types",
    }

    fig, axes = plt.subplots(3, 1, figsize=(13.5, 9.4), sharex=True, gridspec_kw={"hspace": 0.32})
    fig.patch.set_facecolor("white")
    y_pos = np.arange(len(CORRECTION_GROUPS))[::-1]

    for idx, wf in enumerate(ELIGIBLE_WORKFLOWS):
        ax = axes[idx]
        wf_rows = sub[sub["workflow"] == wf].set_index("correction_group")
        box_stats, box_y, p90_vals, p90_y = [], [], [], []
        for pos, grp in zip(y_pos, CORRECTION_GROUPS):
            r = wf_rows.loc[grp]
            n_val = int(r["valid_n"])
            if n_val >= 2:
                box_stats.extend(_make_bxp_stats(pd.DataFrame([r])))
                box_y.append(pos)
                p90_vals.append(float(r["p90_days"]))
                p90_y.append(pos)
            elif n_val == 1:
                med_v = float(r["median_days"])
                ax.scatter([med_v], [pos], marker="o", s=58, color=CLR_TEAL, zorder=5)
                ax.text(med_v * 1.15, pos, f"Single observation: {med_v:.1f}d (n = 1; not a distribution)", va="center", ha="left", fontsize=8.3, color=CLR_TEAL, fontweight="bold")
            else:
                ax.text(0.32, pos, "No eligible items (n = 0; unavailable)", va="center", ha="left", fontsize=8.3, color=CLR_MUTED, style="italic")

        if box_stats:
            ax.bxp(
                box_stats, positions=box_y, orientation="horizontal", widths=0.46, showfliers=False,
                patch_artist=True, medianprops={"color": CLR_TEXT, "linewidth": 2.0},
                whiskerprops={"color": CLR_BLUE, "linewidth": 1.3}, capprops={"color": CLR_BLUE, "linewidth": 1.3},
                boxprops={"facecolor": "#D6E4F0", "edgecolor": CLR_BLUE, "linewidth": 1.3},
            )
            ax.scatter(p90_vals, p90_y, marker="D", s=44, color=CLR_AMBER, zorder=5, label="P90")

        _style_axis(ax, grid_axis="x")
        ax.set_xscale("log")
        ax.set_xlim(0.2, 650.0)
        ticks = [0.5, 1, 2, 5, 10, 20, 50, 100, 200, 400]
        ax.set_xticks(ticks)
        ax.set_xticklabels([str(t) for t in ticks])
        ax.set_ylim(-0.6, len(CORRECTION_GROUPS) - 0.35)
        ax.set_yticks(y_pos)
        ax.set_yticklabels([grp_labels[g] for g in CORRECTION_GROUPS], fontsize=8.8, fontweight="bold")
        ax.set_title(f"Workflow {wf} (window_eligible n = {int(wf_rows['valid_n'].sum()):,})", loc="left", fontsize=10.0, fontweight="bold", color=CLR_TEXT, pad=6)

        for pos, grp in zip(y_pos, CORRECTION_GROUPS):
            r = wf_rows.loc[grp]
            n_val = int(r["valid_n"])
            if n_val == 0:
                txt = "Unavailable | n = 0"
            elif n_val == 1:
                txt = f"Single item {float(r['median_days']):.1f}d | n = 1"
            else:
                small_note = f" (small n)" if (wf == "C" and n_val < 20) else ""
                txt = f"Med {float(r['median_days']):.1f}d | P90 {float(r['p90_days']):.1f}d | n = {n_val:,}{small_note}"
            ax.text(1.015, pos, txt, transform=ax.get_yaxis_transform(), va="center", ha="left", fontsize=8.3, color=CLR_TEXT)
        if idx == 0:
            ax.legend(loc="lower left", frameon=True, facecolor="white", edgecolor=CLR_LIGHT_GREY, fontsize=8.5)

    axes[-1].set_xlabel("Creation to last clearing elapsed days (log10 scale; whiskers show actual min–max)", fontsize=9.5, fontweight="bold", color=CLR_TEXT)
    fig.suptitle("Processing Window Duration by Exclusive Correction Group (Log10 Duration Scale)", fontsize=13.0, fontweight="bold", color=CLR_TEXT, y=0.97)
    fig.subplots_adjust(left=0.17, right=0.71, top=0.90, bottom=0.13)
    fig.text(
        0.04, 0.025,
        "Observation: Median durations step up cleanly from none to multiple-type corrections in Workflows A (77.9d to 154.2d) and B (73.7d to 113.2d); Workflow C is small overall (n = 253).\n"
        "Limitation & Follow-up: Longer processing windows provide more elapsed opportunity for corrections to arise; group differences reflect historical associations, not causal proof.",
        fontsize=8.1, color=CLR_MUTED, linespacing=1.35,
    )
    _save_figure(fig, out_path)


def plot_group_comparison(stat_df, sens_df, out_path):
    """Figure 7: Main Bootstrap Comparisons, Sensitivity Summary, and Supporting Descriptive Checks."""
    fig, (ax_a, ax_b) = plt.subplots(
        2, 1, figsize=(14.5, 10.6), gridspec_kw={"height_ratios": [1.0, 2.35], "hspace": 0.36},
    )
    fig.patch.set_facecolor("white")

    # Section A: Affected vs Correction-Free with 95% Document-Bootstrap CI + Sensitivity Check
    main = stat_df[(stat_df["comparison"] == "affected_vs_none") & (stat_df["scope"] == "full_window")].set_index("workflow").loc[list(ELIGIBLE_WORKFLOWS)]
    y_a = np.arange(len(ELIGIBLE_WORKFLOWS))[::-1]
    gaps_a = main["gap_days"].astype(float).to_numpy()
    low_err = gaps_a - main["bootstrap_lower_days"].astype(float).to_numpy()
    high_err = main["bootstrap_upper_days"].astype(float).to_numpy() - gaps_a

    ax_a.axvline(0.0, color=CLR_GREY, linestyle="--", linewidth=1.2)
    ax_a.errorbar(
        gaps_a, y_a, xerr=[low_err, high_err], fmt="o", color=CLR_TEAL, ecolor=CLR_BLUE,
        elinewidth=2.2, capsize=4.5, markersize=7.5, zorder=4, label="Median gap with 95% document-bootstrap CI",
    )
    _style_axis(ax_a, grid_axis="x")
    ax_a.set_xlim(-3.0, 31.0)
    ax_a.set_ylim(-1.15, len(ELIGIBLE_WORKFLOWS) - 0.35)
    ax_a.set_yticks(y_a)
    ax_a.set_yticklabels([f"Workflow {w}" for w in ELIGIBLE_WORKFLOWS], fontsize=9.2, fontweight="bold")
    ax_a.set_xlabel("Median duration difference: affected minus correction-free (calendar days)", fontsize=9.0, color=CLR_TEXT, fontweight="bold")
    ax_a.set_title("A. Primary Comparison: Affected vs. Correction-Free (full_window) with 95% Document-Bootstrap Intervals", loc="left", fontsize=10.2, fontweight="bold", color=CLR_TEXT, pad=7)

    for pos, wf in zip(y_a, ELIGIBLE_WORKFLOWS):
        r = main.loc[wf]
        small_note = " (small affected n)" if wf == "C" else ""
        ax_a.text(
            1.015, pos,
            f"{float(r['gap_days']):+.1f}d  [95% CI {float(r['bootstrap_lower_days']):.1f} to {float(r['bootstrap_upper_days']):.1f}]  |  "
            f"n = {int(r['group_1_item_n']):,} vs {int(r['group_2_item_n']):,}{small_note}",
            transform=ax_a.get_yaxis_transform(), va="center", ha="left", fontsize=8.4, color=CLR_TEXT,
        )

    sens_fc = sens_df.set_index(["workflow", "scenario"])
    a_main = float(sens_fc.loc[("A", "main_window"), "gap_days"])
    a_fc = float(sens_fc.loc[("A", "first_clear_window"), "gap_days"])
    b_main = float(sens_fc.loc[("B", "main_window"), "gap_days"])
    b_fc = float(sens_fc.loc[("B", "first_clear_window"), "gap_days"])
    ax_a.text(
        0.015, 0.06,
        f"Sensitivity (endpoint timing): A main {a_main:+.1f}d vs first-clearing {a_fc:+.1f}d  |  B main {b_main:+.1f}d vs first-clearing {b_fc:+.1f}d  (positive direction holds; magnitude shifts)",
        transform=ax_a.transAxes, fontsize=8.0, color=CLR_TEXT,
        bbox=dict(boxstyle="round,pad=0.28", facecolor="#F8FAFC", edgecolor=CLR_LIGHT_GREY),
    )

    # Section B: Supporting descriptive comparisons across workflows
    supp_specs = (
        ("strict_fail_vs_pass", "Strict FTR fail vs. pass"),
        ("one_event_vs_none", "One correction vs. none"),
        ("repeated_single_type_vs_one_event", "Repeated single type vs. one event"),
        ("price_only_vs_quantity_only", "Price-only vs. quantity-only"),
    )
    wf_colors = {"A": CLR_BLUE, "B": CLR_TEAL, "C": CLR_AMBER}
    wf_markers = {"A": "o", "B": "s", "C": "D"}
    supp_rows = stat_df[(stat_df["scope"] == "full_window") & (stat_df["comparison"].isin([s[0] for s in supp_specs]))].set_index(["comparison", "workflow"])

    n_rows_b = len(supp_specs) * len(ELIGIBLE_WORKFLOWS)
    y_positions = np.arange(n_rows_b)[::-1]
    ax_b.axvline(0.0, color=CLR_GREY, linestyle="--", linewidth=1.2)
    y_labels_b = []

    row_i = 0
    for grp_i, (comp_key, comp_title) in enumerate(supp_specs):
        if grp_i > 0:
            ax_b.axhline(y_positions[row_i] + 0.5, color=CLR_LIGHT_GREY, linewidth=0.9)
        for wf in ELIGIBLE_WORKFLOWS:
            pos = y_positions[row_i]
            y_labels_b.append(f"{comp_title} — WF {wf}" if wf == "A" else f"WF {wf}")
            r = supp_rows.loc[(comp_key, wf)]
            if r["status"] == "available" and pd.notna(r["gap_days"]):
                g_val = float(r["gap_days"])
                color = CLR_RUST if g_val < 0 else wf_colors[wf]
                ax_b.scatter([g_val], [pos], marker=wf_markers[wf], s=58, color=color, zorder=4)
                txt = f"{g_val:+.1f}d  (n = {int(r['group_1_item_n']):,} vs {int(r['group_2_item_n']):,})"
            else:
                txt = f"Unavailable (n = {int(r['group_1_item_n']):,} vs {int(r['group_2_item_n']):,})"
            ax_b.text(1.015, pos, txt, transform=ax_b.get_yaxis_transform(), va="center", ha="left", fontsize=8.3, color=CLR_TEXT if r["status"] == "available" else CLR_MUTED)
            row_i += 1

    _style_axis(ax_b, grid_axis="x")
    ax_b.set_xlim(-32.0, 28.0)
    ax_b.set_ylim(-0.6, n_rows_b - 0.4)
    ax_b.set_yticks(y_positions)
    ax_b.set_yticklabels(y_labels_b, fontsize=8.4, color=CLR_TEXT)
    ax_b.set_xlabel("Descriptive median duration difference (calendar days; negative values indicate shorter median for group 1)", fontsize=9.0, fontweight="bold", color=CLR_TEXT)
    ax_b.set_title("B. Supporting Descriptive Median Comparisons (full_window; no bootstrap intervals attached)", loc="left", fontsize=10.2, fontweight="bold", color=CLR_TEXT, pad=7)

    fig.suptitle("Signed Duration Comparisons Across Workflows with Uncertainty and Sensitivity Checks", fontsize=13.0, fontweight="bold", color=CLR_TEXT, y=0.97)
    fig.subplots_adjust(left=0.25, right=0.69, top=0.90, bottom=0.115)
    fig.text(
        0.04, 0.02,
        "Observation: Affected purchases take longer to clear in Workflows A (+18.8d), B (+23.2d), and C (+10.7d, small affected n = 14); price-only items clear faster than quantity-only in A (-25.4d) and B (-12.8d).\n"
        "Limitation & Follow-up: Bootstrap intervals measure document-resampling uncertainty only and do not establish causal effect. Inspect spend-area mix and invoice timing drivers before process changes.",
        fontsize=8.0, color=CLR_MUTED, linespacing=1.35,
    )
    _save_figure(fig, out_path)


def plot_payment_block_comparison(pay_df, out_path):
    """Figure 8: Payment-Block Removal Median Gaps and Receipt-Order Removal Rates."""
    fig = plt.figure(figsize=(14.8, 10.6), facecolor="white")
    gs_top = fig.add_gridspec(1, 2, left=0.27, right=0.96, top=0.89, bottom=0.59, wspace=0.14)
    gs_bot = fig.add_gridspec(1, 1, left=0.27, right=0.73, top=0.46, bottom=0.165)
    ax_a = fig.add_subplot(gs_top[0, 0])
    ax_b = fig.add_subplot(gs_top[0, 1])
    ax_rec = fig.add_subplot(gs_bot[0, 0])

    analyses = (
        ("full_window", "All eligible items"),
        ("comparable_known_areas", "Comparable known areas"),
        ("weighted_within_area", "Removal-weighted within-area gap"),
        ("reference_500_weighted", "Reference subset (>=500 each side in area)"),
    )
    y_pos = np.arange(len(analyses))[::-1]
    a_keys = [k for k, _ in analyses]

    b_vals = {}
    for ax_w, wf in ((ax_a, "A"), (ax_b, "B")):
        sub = pay_df[(pay_df["workflow"] == wf) & (pay_df["analysis"].isin(a_keys))].set_index("analysis").loc[a_keys]
        gaps = sub["gap_days"].astype(float).to_numpy()
        ax_w.axvline(0.0, color=CLR_GREY, linestyle="--", linewidth=1.2)
        ax_w.scatter(gaps, y_pos, marker="o", s=68, color=CLR_TEAL if wf == "B" else CLR_BLUE, zorder=4)
        _style_axis(ax_w, grid_axis="x")
        ax_w.set_xlim(-2.0, 44.0)
        ax_w.set_ylim(-0.6, len(analyses) - 0.35)
        ax_w.set_yticks(y_pos)
        if wf == "A":
            ax_w.set_yticklabels([lbl for _, lbl in analyses], fontsize=8.6, fontweight="bold")
        else:
            ax_w.tick_params(axis="y", labelleft=False)
            b_vals = {k: float(sub.loc[k, "gap_days"]) for k in a_keys}
        ax_w.set_xlabel("Median / weighted gap (days)", fontsize=8.8, fontweight="bold", color=CLR_TEXT)
        ax_w.set_title(f"Section A — Workflow {wf}: Recorded Removal vs. None", loc="left", fontsize=9.8, fontweight="bold", color=CLR_TEXT, pad=7)

        for pos, (a_key, _) in zip(y_pos, analyses):
            r = sub.loc[a_key]
            ax_w.text(
                float(r["gap_days"]) + 1.0, pos,
                f"{float(r['gap_days']):+.1f}d  (n_rem={int(r['removal_item_n']):,} vs {int(r['no_removal_item_n']):,})",
                va="center", ha="left", fontsize=8.0, color=CLR_TEXT,
            )

    c_full = pay_df[(pay_df["workflow"] == "C") & (pay_df["analysis"] == "full_window")].iloc[0]
    fig.text(
        0.27, 0.515,
        f"Workflow C comparison: Unavailable — {int(c_full['removal_item_n']):,} recorded block removals among {int(c_full['scope_item_n']):,} window-eligible items.",
        fontsize=8.6, color=CLR_MUTED, style="italic", fontweight="bold",
    )

    rec_specs = (
        ("invoice_before_goods_receipt", "Invoice before goods receipt"),
        ("missing_evidence", "Missing evidence"),
        ("goods_receipt_before_invoice", "Goods receipt before invoice"),
        ("same_timestamp", "Same timestamp (small n = 11)"),
    )
    rec_sub = pay_df[(pay_df["workflow"] == "B") & (pay_df["analysis"] == "receipt_order")].set_index("receipt_order").loc[[k for k, _ in rec_specs]]
    y_rec = np.arange(len(rec_specs))[::-1]
    rates_pct = (rec_sub["removal_rate"].astype(float) * 100.0).to_numpy()
    bar_clrs = [CLR_AMBER, CLR_BLUE, CLR_TEAL, CLR_GREY]

    ax_rec.barh(y_rec, rates_pct, height=0.56, color=bar_clrs, alpha=0.90)
    _style_axis(ax_rec, grid_axis="x")
    ax_rec.set_xlim(0.0, 100.0)
    ax_rec.set_xticks([0, 20, 40, 60, 80, 100])
    ax_rec.xaxis.set_major_formatter(mticker.PercentFormatter(decimals=0))
    ax_rec.set_yticks(y_rec)
    ax_rec.set_yticklabels([lbl for _, lbl in rec_specs], fontsize=9.0, fontweight="bold")
    ax_rec.set_xlabel("Share of items with recorded in-window block removal (%, 0–100% scale)", fontsize=9.0, fontweight="bold", color=CLR_TEXT)
    ax_rec.set_title("Section B — Workflow B Recorded Block-Removal Rate by Invoice vs. Goods-Receipt Order", loc="left", fontsize=10.0, fontweight="bold", color=CLR_TEXT, pad=7)

    for pos, (key, _) in zip(y_rec, rec_specs):
        r = rec_sub.loc[key]
        rate_v = float(r["removal_rate"]) * 100.0
        note = " [small sample]" if key == "same_timestamp" else ""
        ax_rec.text(
            1.02, pos,
            f"{rate_v:.2f}%  ({int(r['removal_item_n']):,} / {int(r['scope_item_n']):,} items){note}",
            transform=ax_rec.get_yaxis_transform(), va="center", ha="left", fontsize=8.5, color=CLR_TEXT, clip_on=False,
        )

    inv_r = rec_sub.loc["invoice_before_goods_receipt"]
    fig.suptitle("Recorded Payment-Block Removals: Duration Comparisons and Workflow B Receipt Order", fontsize=13.0, fontweight="bold", color=CLR_TEXT, y=0.97)
    fig.text(
        0.04, 0.02,
        f"Observation: In Workflow B, the overall median gap ({b_vals['full_window']:+.1f}d all eligible; {b_vals['comparable_known_areas']:+.1f}d comparable areas) falls to a {b_vals['weighted_within_area']:+.1f}d weighted within-area difference "
        f"({b_vals['reference_500_weighted']:+.1f}d for >=500/side areas), and {float(inv_r['removal_rate']) * 100:.2f}% ({int(inv_r['removal_item_n']):,} / {int(inv_r['scope_item_n']):,}) of early-invoice items record a removal.\n"
        "Limitations: Recorded removal does not measure block duration; absence of recorded removal does not prove absence of a block; observed differences do not establish a causal effect. Inspect block reasons and matching evidence.",
        fontsize=7.9, color=CLR_MUTED, linespacing=1.35,
    )
    _save_figure(fig, out_path)


def generate_all_figures(output_dir, figures_dir):
    """Render all eight public analytical PNG figures from verified aggregate CSV outputs."""
    out_dir = Path(output_dir)
    fig_dir = Path(figures_dir)
    tables = _read_figure_tables(out_dir)
    fig_dir.mkdir(parents=True, exist_ok=True)

    builders = (
        ("ftr_trend.png", plot_ftr_trend, (tables["ftr_comparison"], tables["ftr_summary"])),
        ("rework_pareto.png", plot_rework_pareto, (tables["rework_summary"],)),
        ("process_map.png", plot_process_map, (tables["bottleneck_summary"],)),
        ("processing_time_distribution.png", plot_processing_time_distribution, (tables["processing_time_summary"],)),
        ("bottleneck_analysis.png", plot_bottleneck_analysis, (tables["bottleneck_summary"],)),
        ("rework_duration_comparison.png", plot_rework_duration_comparison, (tables["processing_time_summary"],)),
        ("group_comparison.png", plot_group_comparison, (tables["statistical_comparisons"], tables["sensitivity_analysis"])),
        ("payment_block_comparison.png", plot_payment_block_comparison, (tables["payment_block_analysis"],)),
    )
    paths = []
    for fname, fn, fn_args in builders:
        out_p = fig_dir / fname
        fn(*fn_args, out_p)
        paths.append(out_p)
    return tuple(paths)


def parse_args():
    """Parse runtime input files, public output directory, evidence CSV path, and optional figures directory."""
    parser = argparse.ArgumentParser(description="Generate public result tables, review evidence, and optional figures.")
    parser.add_argument("item_metrics_csv", type=Path, help="Input item_metrics.csv path")
    parser.add_argument("output_dir", type=Path, help="Existing directory for public result CSV files")
    parser.add_argument("evidence_csv", type=Path, help="Output path for private evidence register CSV")
    parser.add_argument("--quality-csv", required=True, type=Path, help="Input extraction data_quality_summary.csv path")
    parser.add_argument("--pair-gaps-csv", required=True, type=Path, help="Input item_pair_gaps.csv path")
    parser.add_argument("--figures-dir", type=Path, default=None, help="Optional directory for public PNG figures")
    return parser.parse_args()


def main():
    """Validate paths, load data, compute all tables in memory, and write CSV and optional PNG outputs."""
    start = time.perf_counter()
    args = parse_args()
    validate_io_paths(
        args.item_metrics_csv, args.quality_csv, args.pair_gaps_csv,
        args.output_dir, args.evidence_csv, figures_dir=args.figures_dir,
    )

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

    fig_paths = generate_all_figures(args.output_dir, args.figures_dir) if args.figures_dir is not None else ()

    elapsed = time.perf_counter() - start
    for name, table_df, _ in outputs:
        print(f"{name}: {len(table_df)} rows, {table_df.shape[1]} columns")
    print(f"evidence_register: {len(evidence_df)} rows, {evidence_df.shape[1]} columns")
    if fig_paths:
        print(f"figures_generated: {len(fig_paths)} PNG files")
    print(f"Completed in {elapsed:.2f}s")


if __name__ == "__main__":
    main()
