"""Payment-block removal analysis across workflows, spend areas, sequences, and corrections."""

import argparse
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
        write_aggregate_csv,
    )
except ModuleNotFoundError:
    from src.statistical_analysis import (
        ELIGIBLE_WORKFLOWS,
        KNOWN_EXCLUDED_SPEND_AREAS,
        compare_duration_groups,
        load_and_validate_metrics,
        write_aggregate_csv,
    )

RECEIPT_ORDERS = (
    "invoice_before_goods_receipt",
    "goods_receipt_before_invoice",
    "same_timestamp",
    "missing_evidence",
)
CORRECTION_OVERLAP_STATUSES = ("affected", "correction_free")
CORRECTION_GROUPS = ("none", "one_event", "repeated_single_type", "multiple_types")
REFERENCE_MIN_PER_GROUP = 500
DURATION_STATS = ("q1", "median", "q3", "iqr", "p90")

OUTPUT_COLUMNS = [
    "workflow",
    "analysis",
    "spend_area",
    "receipt_order",
    "correction_status",
    "correction_group",
    "status",
    "gap_method",
    "reference_500_status",
    "workflow_window_n",
    "scope_item_n",
    "outside_scope_n",
    "removal_item_n",
    "removal_document_n",
    "removal_event_n",
    "removal_q1_days",
    "removal_median_days",
    "removal_q3_days",
    "removal_iqr_days",
    "removal_p90_days",
    "no_removal_item_n",
    "no_removal_document_n",
    "no_removal_q1_days",
    "no_removal_median_days",
    "no_removal_q3_days",
    "no_removal_iqr_days",
    "no_removal_p90_days",
    "removal_rate",
    "removal_share_of_workflow",
    "gap_days",
    "relative_gap_pct",
]


def parse_utc_timestamp_series(series, col_name="timestamp"):
    """Parse non-missing ISO timestamps as UTC instants while preserving nulls."""
    out = pd.Series(pd.NaT, index=series.index, dtype="datetime64[ns, UTC]")
    nonnull = series.notna()
    if not nonnull.any():
        return out
    parsed = pd.to_datetime(series.loc[nonnull], format="ISO8601", utc=True)
    if parsed.isna().any():
        raise ValueError(f"Invalid timestamp encountered in {col_name}.")
    out.loc[nonnull] = parsed
    return out


def merge_first_gr(df, gr_df):
    """Validate case-ID uniqueness and exact coverage before merging first_gr one-to-one."""
    if "case_id" not in df.columns or not {"case_id", "first_gr"}.issubset(gr_df.columns):
        raise ValueError("Both inputs must contain case_id and gr_df must contain first_gr.")
    if df["case_id"].isna().any() or not df["case_id"].is_unique:
        raise ValueError("Base metrics table contains missing or duplicate case_id values.")
    if gr_df["case_id"].isna().any() or not gr_df["case_id"].is_unique:
        raise ValueError("first_gr table contains missing or duplicate case_id values.")

    if len(df) != len(gr_df) or set(df["case_id"]) != set(gr_df["case_id"]):
        raise ValueError("Case ID coverage mismatch when merging first_gr.")

    clean_gr = gr_df[["case_id", "first_gr"]].copy()
    if not isinstance(clean_gr["first_gr"].dtype, pd.DatetimeTZDtype):
        clean_gr["first_gr"] = parse_utc_timestamp_series(clean_gr["first_gr"], col_name="first_gr")

    merged = df.merge(clean_gr, on="case_id", how="inner", validate="one_to_one")
    if len(merged) != len(df):
        raise ValueError("Population count changed after merging first_gr.")
    return merged


def _validate_payment_block_population(df, check_expected_counts=True):
    """Validate window-eligible payment-block flags, events, and established totals."""
    win_df = df[df["window_eligible"]]
    if not win_df["workflow"].isin(ELIGIBLE_WORKFLOWS).all():
        raise ValueError("Only workflows A, B, and C may enter window-eligible comparisons.")
    if (win_df["block_removed"] != win_df["block_removal_n"].gt(0)).fillna(True).any():
        raise ValueError("block_removed contradicts block_removal_n inside eligible window.")

    if check_expected_counts:
        if int(win_df["correction_free"].sum()) != 159133 or int((~win_df["correction_free"]).sum()) != 24310:
            raise ValueError("Unexpected correction-free or correction-affected totals.")
        if int(win_df["block_removed"].sum()) != 50427 or int(win_df["block_removal_n"].sum()) != 51629:
            raise ValueError("Unexpected in-window payment-block removal totals.")

        expected_wf = {
            "A": (9674, 1988, 7686),
            "B": (173516, 48439, 125077),
            "C": (253, 0, 253),
        }
        for wf, exp in expected_wf.items():
            sub = win_df[win_df["workflow"] == wf]
            got = (len(sub), int(sub["block_removed"].sum()), int((~sub["block_removed"]).sum()))
            if got != exp:
                raise ValueError(f"Workflow {wf} payment-block population mismatch: {got} != {exp}")


def load_payment_block_data(csv_path, check_expected_counts=True):
    """Load validated item metrics and merge first_gr if omitted by statistical loader."""
    df = load_and_validate_metrics(csv_path, check_expected_counts=check_expected_counts)
    if "first_gr" not in df.columns:
        gr_df = pd.read_csv(
            csv_path,
            usecols=["case_id", "first_gr"],
            dtype={"case_id": "string", "first_gr": "string"},
            keep_default_na=False,
            na_values=[""],
        )
        df = merge_first_gr(df, gr_df)
    _validate_payment_block_population(df, check_expected_counts=check_expected_counts)
    return df


def classify_receipt_order(df):
    """Classify first_invoice vs first_gr order in UTC, prioritizing missing evidence."""
    order = pd.Series("same_timestamp", index=df.index, dtype="string")
    missing = df["first_invoice"].isna() | df["first_gr"].isna()
    order[missing] = "missing_evidence"
    both_present = ~missing
    order[both_present & (df["first_invoice"] < df["first_gr"])] = "invoice_before_goods_receipt"
    order[both_present & (df["first_gr"] < df["first_invoice"])] = "goods_receipt_before_invoice"
    return order


def _non_area_status(rem_n, no_rem_n):
    """Return comparison availability status for non-spend-area rows."""
    if rem_n > 0 and no_rem_n > 0:
        return "available"
    if rem_n == 0 and no_rem_n > 0:
        return "unavailable_no_removal"
    return "unavailable_empty_group"


def _make_block_row(
    workflow,
    analysis,
    wf_window_n,
    wf_removal_n,
    scope_df,
    status,
    gap_method="median_difference",
    spend_area=np.nan,
    receipt_order=np.nan,
    correction_status=np.nan,
    correction_group=np.nan,
    reference_500_status=np.nan,
    comp_res=None,
    omit_group_medians=False,
):
    """Assemble one standardized row for payment_block_analysis.csv."""
    rem_df = scope_df[scope_df["block_removed"]]
    no_rem_df = scope_df[~scope_df["block_removed"]]
    if comp_res is None:
        comp_res = compare_duration_groups(rem_df, no_rem_df, duration_col="window_days")

    g1, g2 = comp_res["group_1"], comp_res["group_2"]
    scope_n = len(scope_df)
    rem_n = int(g1["item_n"])
    event_n = int(rem_df["block_removal_n"].sum()) if rem_n > 0 else 0

    row = {col: np.nan for col in OUTPUT_COLUMNS}
    row.update({
        "workflow": workflow,
        "analysis": analysis,
        "spend_area": spend_area,
        "receipt_order": receipt_order,
        "correction_status": correction_status,
        "correction_group": correction_group,
        "status": status,
        "gap_method": gap_method,
        "reference_500_status": reference_500_status,
        "workflow_window_n": int(wf_window_n),
        "scope_item_n": int(scope_n),
        "outside_scope_n": int(wf_window_n - scope_n),
        "removal_item_n": rem_n,
        "removal_document_n": int(g1["document_n"]),
        "removal_event_n": int(event_n),
        "no_removal_item_n": int(g2["item_n"]),
        "no_removal_document_n": int(g2["document_n"]),
        "removal_rate": (rem_n / scope_n) if scope_n > 0 else np.nan,
        "removal_share_of_workflow": (rem_n / wf_removal_n) if wf_removal_n > 0 else np.nan,
        "gap_days": comp_res["gap_days"],
        "relative_gap_pct": np.nan if omit_group_medians else comp_res["relative_gap_pct"],
    })
    if not omit_group_medians:
        for prefix, grp in (("removal", g1), ("no_removal", g2)):
            for stat in DURATION_STATS:
                row[f"{prefix}_{stat}_days"] = grp[stat]
    return row


def _summarize_area_subsets(wf, wf_df, wf_n, wf_rem_n, area_gaps, analysis_pool, analysis_weight, empty_status):
    """Build pooled and removal-weighted summary rows for a filtered spend-area subset."""
    selected = sorted(area_gaps)
    if not selected:
        empty_df = wf_df.iloc[0:0]
        empty_res = compare_duration_groups(empty_df, empty_df, duration_col="window_days")
        return [
            _make_block_row(wf, analysis_pool, wf_n, wf_rem_n, empty_df, empty_status, gap_method="median_difference", comp_res=empty_res),
            _make_block_row(wf, analysis_weight, wf_n, wf_rem_n, empty_df, empty_status, gap_method="removal_weighted_area_gap", comp_res=empty_res, omit_group_medians=True),
        ]

    scope_df = wf_df[wf_df["spend_area"].isin(selected)]
    rem_df = scope_df[scope_df["block_removed"]]
    no_rem_df = scope_df[~scope_df["block_removed"]]
    pool_res = compare_duration_groups(rem_df, no_rem_df, duration_col="window_days")

    weighted_num = sum(area_gaps[a][0] * area_gaps[a][1] for a in selected)
    weighted_den = sum(area_gaps[a][1] for a in selected)
    weighted_res = {**pool_res, "gap_days": weighted_num / weighted_den}

    return [
        _make_block_row(wf, analysis_pool, wf_n, wf_rem_n, scope_df, "available", gap_method="median_difference", comp_res=pool_res),
        _make_block_row(wf, analysis_weight, wf_n, wf_rem_n, scope_df, "available", gap_method="removal_weighted_area_gap", comp_res=weighted_res, omit_group_medians=True),
    ]


def build_payment_block_analysis(df):
    """Compute all primary, spend-area, threshold, sequence, and correction comparisons."""
    win_df = df[df["window_eligible"]].copy()
    _validate_payment_block_population(df, check_expected_counts=False)

    wf_frames = {wf: win_df[win_df["workflow"] == wf] for wf in ELIGIBLE_WORKFLOWS}
    wf_totals = {wf: (len(sub), int(sub["block_removed"].sum())) for wf, sub in wf_frames.items()}

    full_rows = []
    area_rows = []
    comp_area_rows = []
    weight_area_rows = []
    ref_comp_rows = []
    ref_weight_rows = []
    receipt_rows = []
    overlap_rows = []
    group_rows = []

    for wf in ELIGIBLE_WORKFLOWS:
        wf_df = wf_frames[wf]
        wf_n, wf_rem_n = wf_totals[wf]

        # 1. Full-window comparison
        full_status = _non_area_status(wf_rem_n, wf_n - wf_rem_n)
        full_rows.append(_make_block_row(wf, "full_window", wf_n, wf_rem_n, wf_df, full_status))

        # 2. Spend-area breakdown, comparable subsets, weighting, and 500-per-group check
        comparable_gaps = {}
        ref_gaps = {}
        for area in sorted(wf_df["spend_area"].unique()):
            a_df = wf_df[wf_df["spend_area"] == area]
            a_rem = a_df[a_df["block_removed"]]
            a_no_rem = a_df[~a_df["block_removed"]]
            a_res = compare_duration_groups(a_rem, a_no_rem, duration_col="window_days")
            is_known = area not in KNOWN_EXCLUDED_SPEND_AREAS

            if not is_known:
                a_status, ref_status = "unavailable_unknown_spend_area", "unknown_spend_area"
                a_res["gap_days"], a_res["relative_gap_pct"] = np.nan, np.nan
            elif len(a_rem) == 0 or len(a_no_rem) == 0:
                a_status, ref_status = "unavailable_one_sided_area", "one_sided"
                a_res["gap_days"], a_res["relative_gap_pct"] = np.nan, np.nan
            else:
                a_status = "available"
                comparable_gaps[area] = (a_res["gap_days"], len(a_rem))
                if len(a_rem) >= REFERENCE_MIN_PER_GROUP and len(a_no_rem) >= REFERENCE_MIN_PER_GROUP:
                    ref_status = "qualifies"
                    ref_gaps[area] = (a_res["gap_days"], len(a_rem))
                else:
                    ref_status = "below_500_per_group"

            area_rows.append(_make_block_row(
                wf, "within_spend_area", wf_n, wf_rem_n, a_df, a_status,
                spend_area=area, reference_500_status=ref_status, comp_res=a_res,
            ))

        c_pool, c_weight = _summarize_area_subsets(
            wf, wf_df, wf_n, wf_rem_n, comparable_gaps,
            "comparable_known_areas", "weighted_within_area", "unavailable_no_comparable_areas",
        )
        r_pool, r_weight = _summarize_area_subsets(
            wf, wf_df, wf_n, wf_rem_n, ref_gaps,
            "reference_500_comparable_areas", "reference_500_weighted", "unavailable_no_reference_areas",
        )
        comp_area_rows.append(c_pool)
        weight_area_rows.append(c_weight)
        ref_comp_rows.append(r_pool)
        ref_weight_rows.append(r_weight)

        # 3. Workflow B receipt-order classification
        if wf == "B":
            wf_orders = classify_receipt_order(wf_df)
            assigned = 0
            for order_cat in RECEIPT_ORDERS:
                sub = wf_df[wf_orders == order_cat]
                assigned += len(sub)
                rem_n = int(sub["block_removed"].sum())
                receipt_rows.append(_make_block_row(
                    wf, "receipt_order", wf_n, wf_rem_n, sub,
                    _non_area_status(rem_n, len(sub) - rem_n), receipt_order=order_cat,
                ))
            assert assigned == wf_n, f"Workflow B receipt_order mismatch: {assigned} != {wf_n}"

        # 4. Correction overlap (affected vs correction_free)
        overlap_total = 0
        for status_lbl, mask in (
            ("affected", wf_df["correction_n"].gt(0)),
            ("correction_free", wf_df["correction_free"]),
        ):
            sub = wf_df[mask]
            overlap_total += len(sub)
            rem_n = int(sub["block_removed"].sum())
            overlap_rows.append(_make_block_row(
                wf, "correction_overlap", wf_n, wf_rem_n, sub,
                _non_area_status(rem_n, len(sub) - rem_n), correction_status=status_lbl,
            ))
        assert overlap_total == wf_n, f"Correction overlap mismatch in {wf}"

        # 5. Mutually exclusive correction groups
        group_total = 0
        for grp_lbl in CORRECTION_GROUPS:
            sub = wf_df[wf_df["correction_group"] == grp_lbl]
            group_total += len(sub)
            rem_n = int(sub["block_removed"].sum())
            group_rows.append(_make_block_row(
                wf, "correction_group", wf_n, wf_rem_n, sub,
                _non_area_status(rem_n, len(sub) - rem_n), correction_group=grp_lbl,
            ))
        assert group_total == wf_n, f"Correction group mismatch in {wf}"

    all_rows = (
        full_rows
        + area_rows
        + comp_area_rows
        + weight_area_rows
        + ref_comp_rows
        + ref_weight_rows
        + receipt_rows
        + overlap_rows
        + group_rows
    )
    out_df = pd.DataFrame(all_rows, columns=OUTPUT_COLUMNS)
    assert (out_df["scope_item_n"] == out_df["removal_item_n"] + out_df["no_removal_item_n"]).all()
    assert (out_df["workflow_window_n"] == out_df["scope_item_n"] + out_df["outside_scope_n"]).all()
    return out_df


def parse_args():
    """Parse runtime CSV input and output directory arguments."""
    parser = argparse.ArgumentParser(description="Analyse payment-block removals and processing durations.")
    parser.add_argument("item_metrics_csv", type=Path, help="Input item_metrics.csv path")
    parser.add_argument("output_dir", type=Path, help="Directory for payment_block_analysis.csv")
    return parser.parse_args()


def main():
    """Load data, run payment-block comparisons, and write aggregate CSV output."""
    start = time.perf_counter()
    args = parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)

    df = load_payment_block_data(args.item_metrics_csv, check_expected_counts=True)
    result_df = build_payment_block_analysis(df)
    out_path = args.output_dir / "payment_block_analysis.csv"
    write_aggregate_csv(result_df, out_path)

    elapsed = time.perf_counter() - start
    print(f"payment_block_analysis.csv: {len(result_df)} rows, {result_df.shape[1]} columns")
    full_rows = result_df[result_df["analysis"] == "full_window"]
    for _, r in full_rows.iterrows():
        rem_n, no_rem_n = int(r["removal_item_n"]), int(r["no_removal_item_n"])
        gap_str = f"{r['gap_days']:.1f}d ({r['relative_gap_pct']:.2f}%)" if pd.notna(r["gap_days"]) else "unavailable"
        print(
            f"  Workflow {r['workflow']}: eligible={int(r['scope_item_n']):,}, "
            f"removal={rem_n:,}, no_removal={no_rem_n:,}, "
            f"rate={r['removal_rate'] * 100:.2f}%, gap={gap_str}"
        )
    print(f"Completed in {elapsed:.2f}s")


if __name__ == "__main__":
    main()
