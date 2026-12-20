"""Statistical and sensitivity comparisons for procurement processing performance."""

import argparse
import time
from pathlib import Path

import numpy as np
import pandas as pd

WORKFLOWS = ("A", "B", "C", "D", "unresolved")
ELIGIBLE_WORKFLOWS = ("A", "B", "C")
KNOWN_EXCLUDED_SPEND_AREAS = ("unknown", "Spend Area Unidentified")
CORRECTION_COUNTS = (
    "change_price_n",
    "change_quantity_n",
    "cancel_goods_receipt_n",
    "cancel_invoice_receipt_n",
)
FIRST_CLEAR_COUNTS = (
    "first_clear_change_price_n",
    "first_clear_change_quantity_n",
    "first_clear_cancel_goods_receipt_n",
    "first_clear_cancel_invoice_receipt_n",
    "first_clear_block_removal_n",
)
DURATION_STATS = ("q1", "median", "q3", "iqr", "p90")
BOOTSTRAP_DRAWS = 2000
BOOTSTRAP_SEED = 42

STRING_COLUMNS = ("case_id", "document_id", "workflow", "spend_area", "correction_group")
INT_COLUMNS = (
    "correction_n", "type_n", "invoice_count", "clearing_count", "block_removal_n",
    *CORRECTION_COUNTS, *FIRST_CLEAR_COUNTS,
)
BOOL_COLUMNS = (
    "strict_eligible", "window_eligible", "boundary_tie", "strict_pass", "correction_free",
    "has_repeat", "block_removed", "first_clear_boundary_tie", "first_clear_window_eligible",
)
FLOAT_COLUMNS = ("window_days", "first_clear_window_days")
TIMESTAMP_COLUMNS = ("first_invoice", "first_clear", "created_at", "last_clear")
REQUIRED_DTYPES = {
    **{c: "string" for c in (*STRING_COLUMNS, *TIMESTAMP_COLUMNS)},
    **{c: "Int64" for c in INT_COLUMNS},
    **{c: "boolean" for c in BOOL_COLUMNS},
    **{c: "float64" for c in FLOAT_COLUMNS},
}

STATISTICAL_COLUMNS = [
    "workflow", "comparison", "scope", "spend_area", "status", "gap_method",
    "group_1", "group_2", "workflow_window_n", "scope_item_n", "outside_scope_n",
    "other_scope_item_n", "group_1_item_n", "group_1_document_n",
    "group_1_q1_days", "group_1_median_days", "group_1_q3_days",
    "group_1_iqr_days", "group_1_p90_days", "group_2_item_n", "group_2_document_n",
    "group_2_q1_days", "group_2_median_days", "group_2_q3_days",
    "group_2_iqr_days", "group_2_p90_days", "gap_days", "relative_gap_pct",
    "affected_share_of_workflow", "excluded_no_correction_n",
    "excluded_other_single_type_n", "excluded_mixed_type_n",
    "bootstrap_document_n", "bootstrap_seed", "bootstrap_attempted",
    "bootstrap_valid", "bootstrap_invalid", "bootstrap_lower_days",
    "bootstrap_upper_days", "bootstrap_status",
]
SENSITIVITY_COLUMNS = [
    "workflow", "scenario", "status", "reference_scenario",
    "main_window_item_n", "scenario_item_n", "retained_from_main_n",
    "lost_from_main_n", "newly_eligible_n", "reclassified_affected_to_free_n",
    "reclassified_free_to_affected_n", "affected_item_n", "affected_document_n",
    "affected_q1_days", "affected_median_days", "affected_q3_days",
    "affected_iqr_days", "affected_p90_days", "correction_free_item_n",
    "correction_free_document_n", "correction_free_q1_days",
    "correction_free_median_days", "correction_free_q3_days",
    "correction_free_iqr_days", "correction_free_p90_days", "gap_days",
    "relative_gap_pct", "gap_direction", "direction_changed",
]


def _derive_correction_group(corr_n, type_n):
    """Assign mutually exclusive correction groups from total and distinct-type counts."""
    group = pd.Series("repeated_single_type", index=corr_n.index, dtype="string")
    group[type_n.gt(1).fillna(False)] = "multiple_types"
    group[corr_n.eq(0).fillna(False)] = "none"
    group[corr_n.eq(1).fillna(False)] = "one_event"
    group[corr_n.isna()] = pd.NA
    return group


def recompute_first_clearing_metrics(df):
    """Derive alternative first-clearing correction metrics from first_clear counts."""
    counts = [df[c] for c in FIRST_CLEAR_COUNTS[:4]]
    corr_n = sum(counts).astype("Int64")
    type_n = sum(c.gt(0).astype("Int64") for c in counts)
    max_single = pd.concat(counts, axis=1).max(axis=1, skipna=False)
    return pd.DataFrame({
        "alt_correction_n": corr_n,
        "alt_type_n": type_n,
        "alt_correction_free": corr_n.eq(0),
        "alt_has_repeat": max_single.gt(1),
        "alt_block_removed": df["first_clear_block_removal_n"].gt(0),
        "alt_correction_group": _derive_correction_group(corr_n, type_n),
    }, index=df.index)


def reconcile_alternative_window(df, check_expected_counts=True):
    """Verify alternative-window invariants and established Task 9 coverage counts."""
    win = df["window_eligible"].to_numpy(dtype=bool)
    alt = df["first_clear_window_eligible"].to_numpy(dtype=bool)
    both = win & alt

    if (df.loc[both, "first_clear_window_days"] > df.loc[both, "window_days"] + 1e-12).any():
        raise ValueError("First-clearing duration exceeds main-window duration.")

    count_pairs = list(zip([*CORRECTION_COUNTS, "block_removal_n"], FIRST_CLEAR_COUNTS))
    for main_c, alt_c in count_pairs:
        if (df.loc[both, alt_c] > df.loc[both, main_c]).any():
            raise ValueError(f"First-clearing count {alt_c} exceeds {main_c}.")

    both_df = df.loc[both]
    alt_metrics = recompute_first_clearing_metrics(both_df)
    if (both_df["correction_free"] & ~alt_metrics["alt_correction_free"]).fillna(True).any():
        raise ValueError("Main-window correction-free item became affected under first clearing.")

    same_clear = both_df["first_clear"] == both_df["last_clear"]
    if not np.allclose(
        both_df.loc[same_clear, "first_clear_window_days"],
        both_df.loc[same_clear, "window_days"],
        rtol=0.0,
        atol=1e-12,
    ):
        raise ValueError("Identical clearing timestamps produced different durations.")

    flag_pairs = [
        (m, both_df[a]) for m, a in count_pairs
    ] + [
        (m, alt_metrics[a]) for m, a in (
            ("correction_n", "alt_correction_n"),
            ("type_n", "alt_type_n"),
            ("correction_free", "alt_correction_free"),
            ("has_repeat", "alt_has_repeat"),
            ("block_removed", "alt_block_removed"),
            ("correction_group", "alt_correction_group"),
        )
    ]
    for main_col, alt_series in flag_pairs:
        if not (both_df.loc[same_clear, main_col] == alt_series.loc[same_clear]).fillna(False).all():
            raise ValueError(f"Identical clearing timestamps produced mismatched {main_col}.")

    if check_expected_counts:
        expected_cov = {
            "A": (9674, 9642, 9641, 33, 1),
            "B": (173516, 173128, 173111, 405, 17),
            "C": (253, 253, 253, 0, 0),
            "D": (0, 0, 0, 0, 0),
            "unresolved": (0, 0, 0, 0, 0),
        }
        for wf, exp in expected_cov.items():
            wf_mask = (df["workflow"] == wf).to_numpy(dtype=bool)
            got = (
                int((wf_mask & win).sum()),
                int((wf_mask & alt).sum()),
                int((wf_mask & both).sum()),
                int((wf_mask & win & ~alt).sum()),
                int((wf_mask & ~win & alt).sum()),
            )
            if got != exp:
                raise ValueError(f"Alternative-window coverage mismatch for {wf}: {got} != {exp}")


def validate_item_metrics(df, check_expected_counts=True):
    """Validate identifiers, eligibility rules, correction flags, durations, and windows."""
    missing_cols = [c for c in REQUIRED_DTYPES if c not in df.columns]
    if missing_cols:
        raise ValueError(f"Missing required columns: {missing_cols}")

    if df["case_id"].isna().any() or not df["case_id"].is_unique:
        raise ValueError("case_id must be non-missing and unique.")
    if df[["document_id", "workflow", "spend_area", "strict_eligible", "window_eligible", "first_clear_window_eligible"]].isna().any().any():
        raise ValueError("Required identifiers, categories, and eligibility flags must be non-missing.")
    if df[["invoice_count", "clearing_count"]].isna().any().any() or (df[["invoice_count", "clearing_count"]] < 0).any().any():
        raise ValueError("invoice_count and clearing_count must be non-missing and non-negative.")

    strict = df["strict_eligible"].to_numpy(dtype=bool)
    win = df["window_eligible"].to_numpy(dtype=bool)
    alt = df["first_clear_window_eligible"].to_numpy(dtype=bool)

    strict_req = ["strict_pass", "boundary_tie", "first_clear_boundary_tie", "created_at", "first_clear", "last_clear"]
    if df.loc[strict, strict_req].isna().any().any():
        raise ValueError("Missing required strict-population timestamps or flags.")
    if (df.loc[strict, "created_at"] > df.loc[strict, "first_clear"]).any() or (df.loc[strict, "first_clear"] > df.loc[strict, "last_clear"]).any():
        raise ValueError("Strict-eligible clearing timestamps violate created_at <= first_clear <= last_clear.")

    for w_col, tie_col, end_col, d_col in (
        ("window_eligible", "boundary_tie", "last_clear", "window_days"),
        ("first_clear_window_eligible", "first_clear_boundary_tie", "first_clear", "first_clear_window_days"),
    ):
        mask = df[w_col].to_numpy(dtype=bool)
        exp_mask = strict & (df[end_col] > df["created_at"]).fillna(False).to_numpy(dtype=bool) & (~df[tie_col]).fillna(False).to_numpy(dtype=bool)
        if (mask != exp_mask).any():
            raise ValueError(f"{w_col} contradicts timestamp and boundary-tie rules.")
        durs = df.loc[mask, d_col]
        if durs.isna().any() or not (np.isfinite(durs).all() and (durs > 0).all()):
            raise ValueError(f"Eligible durations in {d_col} must be present, finite, and strictly positive.")
        if df.loc[~mask, d_col].notna().any():
            raise ValueError(f"Ineligible rows must keep {d_col} missing.")
        expected_days = (df.loc[mask, end_col] - df.loc[mask, "created_at"]).dt.total_seconds() / 86400.0
        if not np.allclose(durs, expected_days, rtol=0.0, atol=1e-9):
            raise ValueError(f"{d_col} disagrees with UTC timestamp difference.")

    win_req = ["correction_free", "correction_group", "correction_n", "type_n", "has_repeat", "block_removal_n", "block_removed", *CORRECTION_COUNTS]
    if df.loc[win, win_req].isna().any().any() or df.loc[alt, list(FIRST_CLEAR_COUNTS)].isna().any().any():
        raise ValueError("Missing required eligible-window measurements.")
    if (df.loc[win, [*CORRECTION_COUNTS, "correction_n", "type_n", "block_removal_n"]] < 0).any().any() or (df.loc[alt, list(FIRST_CLEAR_COUNTS)] < 0).any().any():
        raise ValueError("Correction and block-removal counts must be non-negative.")

    w_df = df.loc[win]
    c_sum = w_df[list(CORRECTION_COUNTS)].sum(axis=1)
    pos_types = sum(w_df[c].gt(0).astype("Int64") for c in CORRECTION_COUNTS)
    flag_checks = (
        ("Four correction counts do not sum to correction_n.", c_sum == w_df["correction_n"]),
        ("Positive correction types do not match type_n.", pos_types == w_df["type_n"]),
        ("correction_free does not match correction_n == 0.", w_df["correction_free"] == w_df["correction_n"].eq(0)),
        ("has_repeat does not match single-type count > 1.", w_df["has_repeat"] == w_df[list(CORRECTION_COUNTS)].gt(1).any(axis=1)),
        ("block_removed does not match block_removal_n > 0.", w_df["block_removed"] == w_df["block_removal_n"].gt(0)),
        ("correction_group does not match individual counts.", w_df["correction_group"] == _derive_correction_group(w_df["correction_n"], w_df["type_n"])),
    )
    for message, cond in flag_checks:
        if not cond.fillna(False).all():
            raise ValueError(message)

    if check_expected_counts:
        if len(df) != 251734 or df["document_id"].nunique() != 76349:
            raise ValueError("Unexpected item or document count in item_metrics.csv.")
        if int(strict.sum()) != 183627 or int(win.sum()) != 183443 or int(alt.sum()) != 183023:
            raise ValueError("Unexpected strict or window eligibility totals.")

    reconcile_alternative_window(df, check_expected_counts=check_expected_counts)


def load_and_validate_metrics(csv_path, check_expected_counts=True):
    """Load required item_metrics columns with explicit dtypes and validate invariants."""
    csv_path = Path(csv_path)
    if not csv_path.is_file():
        raise FileNotFoundError(f"Input file not found: {csv_path}")

    df = pd.read_csv(
        csv_path,
        usecols=list(REQUIRED_DTYPES),
        dtype=REQUIRED_DTYPES,
        keep_default_na=False,
        na_values=[""],
        true_values=["t"],
        false_values=["f"],
    )
    for col in TIMESTAMP_COLUMNS:
        nonnull = df[col].notna()
        parsed = pd.to_datetime(df.loc[nonnull, col], format="ISO8601", utc=True)
        if parsed.isna().any():
            raise ValueError(f"Invalid timestamp encountered in {col}.")
        series = pd.Series(pd.NaT, index=df.index, dtype="datetime64[ns, UTC]")
        series.loc[nonnull] = parsed
        df[col] = series

    validate_item_metrics(df, check_expected_counts=check_expected_counts)
    return df


def summarize_duration_group(group_df, duration_col="window_days"):
    """Compute item count, distinct documents, quartiles, IQR, and P90."""
    item_n = len(group_df)
    if item_n == 0:
        return {"item_n": 0, "document_n": 0, **{s: np.nan for s in DURATION_STATS}}

    vals = group_df[duration_col].to_numpy(dtype=float)
    if np.isnan(vals).any():
        raise ValueError(f"Missing values found inside duration group column {duration_col}.")
    q1, med, q3, p90 = [float(v) for v in np.quantile(vals, [0.25, 0.50, 0.75, 0.90], method="linear")]
    return {
        "item_n": int(item_n),
        "document_n": int(group_df["document_id"].nunique()),
        "q1": q1,
        "median": med,
        "q3": q3,
        "iqr": q3 - q1,
        "p90": p90,
    }


def compare_duration_groups(group_1_df, group_2_df, duration_col="window_days"):
    """Compare two item-level duration groups and compute median and relative gaps."""
    g1 = summarize_duration_group(group_1_df, duration_col=duration_col)
    g2 = summarize_duration_group(group_2_df, duration_col=duration_col)
    if g1["item_n"] > 0 and g2["item_n"] > 0:
        gap_days = g1["median"] - g2["median"]
        rel_gap = (100.0 * gap_days / g2["median"]) if g2["median"] > 0 else np.nan
    else:
        gap_days, rel_gap = np.nan, np.nan
    return {"group_1": g1, "group_2": g2, "gap_days": gap_days, "relative_gap_pct": rel_gap}


def evaluate_bootstrap_draw(doc_codes, is_affected, durations, sampled_doc_indices, n_docs):
    """Evaluate one document-level bootstrap draw using np.bincount and np.repeat."""
    doc_freq = np.bincount(sampled_doc_indices, minlength=n_docs)
    item_freq = doc_freq[doc_codes]
    aff_durs = np.repeat(durations[is_affected], item_freq[is_affected])
    cf_durs = np.repeat(durations[~is_affected], item_freq[~is_affected])
    if len(aff_durs) == 0 or len(cf_durs) == 0:
        return np.nan
    return float(np.median(aff_durs) - np.median(cf_durs))


def run_document_bootstrap(
    wf_df,
    affected_col="correction_n",
    duration_col="window_days",
    n_draws=BOOTSTRAP_DRAWS,
    seed=BOOTSTRAP_SEED,
    forced_draws=None,
):
    """Compute a document-clustered percentile bootstrap interval for one workflow."""
    ordered = wf_df.sort_values(["document_id", "case_id"], kind="mergesort")
    doc_codes, unique_docs = pd.factorize(ordered["document_id"], sort=True)
    n_docs = len(unique_docs)
    is_affected = (ordered[affected_col] > 0).to_numpy(dtype=bool)
    durations = ordered[duration_col].to_numpy(dtype=float)

    rng = np.random.default_rng(seed)
    attempted = len(forced_draws) if forced_draws is not None else n_draws
    draws = np.array([
        evaluate_bootstrap_draw(
            doc_codes,
            is_affected,
            durations,
            np.asarray(forced_draws[i], dtype=np.int64) if forced_draws is not None else rng.integers(0, n_docs, size=n_docs),
            n_docs,
        )
        for i in range(attempted)
    ], dtype=float)

    valid_n = int(np.isfinite(draws).sum())
    invalid_n = attempted - valid_n
    out = {
        "bootstrap_document_n": int(n_docs),
        "bootstrap_seed": int(seed),
        "bootstrap_attempted": int(attempted),
        "bootstrap_valid": valid_n,
        "bootstrap_invalid": int(invalid_n),
        "bootstrap_lower_days": np.nan,
        "bootstrap_upper_days": np.nan,
        "bootstrap_status": "unavailable_invalid_draws",
    }
    if invalid_n == 0 and valid_n > 0:
        lower, upper = [float(v) for v in np.quantile(draws, [0.025, 0.975], method="linear")]
        out["bootstrap_lower_days"] = lower
        out["bootstrap_upper_days"] = upper
        out["bootstrap_status"] = "uncertain_includes_zero" if lower <= 0.0 <= upper else "available"
    return out


def _assign_group_stats(row, prefix, grp, include_medians=True):
    """Populate item count, document count, and quantile duration fields for one group."""
    row[f"{prefix}_item_n"] = int(grp["item_n"])
    row[f"{prefix}_document_n"] = int(grp["document_n"])
    if include_medians:
        for stat in DURATION_STATS:
            row[f"{prefix}_{stat}_days"] = grp[stat]


def _make_comparison_row(
    workflow, comparison, scope, group_1_label, group_2_label,
    wf_window_n, comp_res, status, gap_method="median_difference",
    spend_area=np.nan, other_scope_n=0, affected_share=np.nan,
    excluded_counts=None, bootstrap_res=None, omit_group_medians=False,
):
    """Assemble one standardized row matching statistical_comparisons.csv."""
    g1, g2 = comp_res["group_1"], comp_res["group_2"]
    scope_item_n = g1["item_n"] + g2["item_n"] + other_scope_n
    row = {col: np.nan for col in STATISTICAL_COLUMNS}
    row.update({
        "workflow": workflow,
        "comparison": comparison,
        "scope": scope,
        "spend_area": spend_area,
        "status": status,
        "gap_method": gap_method,
        "group_1": group_1_label,
        "group_2": group_2_label,
        "workflow_window_n": int(wf_window_n),
        "scope_item_n": int(scope_item_n),
        "outside_scope_n": int(wf_window_n - scope_item_n),
        "other_scope_item_n": int(other_scope_n),
        "gap_days": comp_res["gap_days"],
        "relative_gap_pct": np.nan if omit_group_medians else comp_res["relative_gap_pct"],
        "affected_share_of_workflow": affected_share,
    })
    _assign_group_stats(row, "group_1", g1, include_medians=not omit_group_medians)
    _assign_group_stats(row, "group_2", g2, include_medians=not omit_group_medians)
    if excluded_counts is not None:
        row.update(excluded_counts)
    if bootstrap_res is not None:
        row.update(bootstrap_res)
    return row


def build_statistical_comparisons(df):
    """Build primary, supporting, within-area, and summary comparison tables."""
    rows = []
    win_all = df[df["window_eligible"]].copy()

    for wf in WORKFLOWS:
        wf_df = win_all[win_all["workflow"] == wf]
        wf_n = len(wf_df)

        if wf not in ELIGIBLE_WORKFLOWS or wf_n == 0:
            rows.append(_make_comparison_row(
                wf, "affected_vs_none", "full_window", "affected", "correction_free",
                wf_n, compare_duration_groups(wf_df, wf_df), "unavailable_no_eligible_window",
            ))
            continue

        aff_df = wf_df[wf_df["correction_n"] > 0]
        cf_df = wf_df[wf_df["correction_n"] == 0]
        wf_affected_n = len(aff_df)
        rows.append(_make_comparison_row(
            wf, "affected_vs_none", "full_window", "affected", "correction_free",
            wf_n, compare_duration_groups(aff_df, cf_df), "available",
            affected_share=1.0, bootstrap_res=run_document_bootstrap(wf_df),
        ))

        price_only = wf_df[
            wf_df["type_n"].eq(1) & wf_df["change_price_n"].gt(0)
        ]
        qty_only = wf_df[
            wf_df["type_n"].eq(1) & wf_df["change_quantity_n"].gt(0)
        ]
        excl_counts = {
            "excluded_no_correction_n": int(wf_df["correction_n"].eq(0).sum()),
            "excluded_other_single_type_n": int((
                wf_df["type_n"].eq(1)
                & (wf_df["cancel_goods_receipt_n"].gt(0) | wf_df["cancel_invoice_receipt_n"].gt(0))
            ).sum()),
            "excluded_mixed_type_n": int(wf_df["type_n"].gt(1).sum()),
        }
        supporting_specs = [
            ("strict_fail_vs_pass", "strict_fail", "strict_pass", wf_df[~wf_df["strict_pass"]], wf_df[wf_df["strict_pass"]], None),
            ("one_event_vs_none", "one_event", "none", wf_df[wf_df["correction_group"] == "one_event"], wf_df[wf_df["correction_group"] == "none"], None),
            ("repeated_single_type_vs_one_event", "repeated_single_type", "one_event", wf_df[wf_df["correction_group"] == "repeated_single_type"], wf_df[wf_df["correction_group"] == "one_event"], None),
            ("price_only_vs_quantity_only", "price_only", "quantity_only", price_only, qty_only, excl_counts),
        ]
        for comp_name, g1_lbl, g2_lbl, g1_df, g2_df, excl in supporting_specs:
            comp_res = compare_duration_groups(g1_df, g2_df)
            status = "available" if len(g1_df) > 0 and len(g2_df) > 0 else "unavailable_empty_group"
            rows.append(_make_comparison_row(
                wf, comp_name, "full_window", g1_lbl, g2_lbl, wf_n, comp_res, status,
                other_scope_n=wf_n - len(g1_df) - len(g2_df), excluded_counts=excl,
            ))

        comparable_areas = []
        area_weighted_num, area_weighted_den = 0.0, 0
        for area in sorted(wf_df["spend_area"].unique()):
            a_df = wf_df[wf_df["spend_area"] == area]
            a_g1 = a_df[a_df["correction_n"] > 0]
            a_g2 = a_df[a_df["correction_n"] == 0]
            a_res = compare_duration_groups(a_g1, a_g2)
            is_known = area not in KNOWN_EXCLUDED_SPEND_AREAS
            if is_known and len(a_g1) > 0 and len(a_g2) > 0:
                a_status = "comparable"
                comparable_areas.append(area)
                area_weighted_num += a_res["gap_days"] * len(a_g1)
                area_weighted_den += len(a_g1)
            else:
                a_status = "unavailable_unknown_spend_area" if not is_known else "unavailable_one_sided_area"
                a_res["gap_days"] = np.nan
                a_res["relative_gap_pct"] = np.nan
            a_share = len(a_g1) / wf_affected_n if wf_affected_n > 0 else np.nan
            rows.append(_make_comparison_row(
                wf, "affected_vs_none", "within_spend_area", "affected", "correction_free",
                wf_n, a_res, a_status, spend_area=area, affected_share=a_share,
            ))

        c_g1 = aff_df[aff_df["spend_area"].isin(comparable_areas)]
        c_g2 = cf_df[cf_df["spend_area"].isin(comparable_areas)]
        comp_res = compare_duration_groups(c_g1, c_g2)
        rep_share = len(c_g1) / wf_affected_n if wf_affected_n > 0 else np.nan
        sum_status = "available" if comparable_areas else "unavailable_no_comparable_areas"
        rows.append(_make_comparison_row(
            wf, "affected_vs_none", "comparable_known_areas", "affected", "correction_free",
            wf_n, comp_res, sum_status, affected_share=rep_share,
        ))
        weighted_res = {**comp_res, "gap_days": area_weighted_num / area_weighted_den if area_weighted_den > 0 else np.nan}
        rows.append(_make_comparison_row(
            wf, "affected_vs_none", "weighted_within_area", "affected", "correction_free",
            wf_n, weighted_res, sum_status, gap_method="affected_weighted_area_gap",
            affected_share=rep_share, omit_group_medians=True,
        ))

    out_df = pd.DataFrame(rows, columns=STATISTICAL_COLUMNS)
    assert (out_df["scope_item_n"] == out_df["group_1_item_n"] + out_df["group_2_item_n"] + out_df["other_scope_item_n"]).all()
    assert (out_df["workflow_window_n"] == out_df["scope_item_n"] + out_df["outside_scope_n"]).all()
    full_rows = out_df[out_df["scope"] == "full_window"]
    assert (full_rows["scope_item_n"] == full_rows["workflow_window_n"]).all() and (full_rows["outside_scope_n"] == 0).all()
    pq_rows = out_df[out_df["comparison"] == "price_only_vs_quantity_only"]
    excl_sum = pq_rows[["excluded_no_correction_n", "excluded_other_single_type_n", "excluded_mixed_type_n"]].sum(axis=1)
    assert (excl_sum == pq_rows["other_scope_item_n"]).all()
    return out_df


def _gap_direction(val):
    """Map numeric gap_days into a directional label."""
    if pd.isna(val):
        return "unavailable"
    return "positive" if val > 0 else ("negative" if val < 0 else "zero")


def build_sensitivity_analysis(df):
    """Evaluate five endpoint and population sensitivity scenarios per workflow."""
    work = df.join(recompute_first_clearing_metrics(df))
    main_mask = work["window_eligible"].to_numpy(dtype=bool)
    alt_mask = work["first_clear_window_eligible"].to_numpy(dtype=bool)
    single_ordered = (
        main_mask
        & work["invoice_count"].eq(1).to_numpy()
        & work["clearing_count"].eq(1).to_numpy()
        & work["first_invoice"].notna().to_numpy()
        & work["first_clear"].notna().to_numpy()
        & (work["first_invoice"] < work["first_clear"]).fillna(False).to_numpy()
    )
    common_mask = main_mask & alt_mask

    scenario_specs = (
        ("main_window", "main_window", main_mask, "window_days", "correction_n"),
        ("single_ordered_invoice_and_clearing", "main_window", single_ordered, "window_days", "correction_n"),
        ("first_clear_window", "main_window", alt_mask, "first_clear_window_days", "alt_correction_n"),
        ("main_window_on_common_items", "main_window", common_mask, "window_days", "correction_n"),
        ("first_clear_on_common_items", "main_window_on_common_items", common_mask, "first_clear_window_days", "alt_correction_n"),
    )

    rows = []
    dir_lookup = {}
    for wf in ELIGIBLE_WORKFLOWS:
        wf_mask = (work["workflow"] == wf).to_numpy(dtype=bool)
        wf_main_df = work.loc[wf_mask & main_mask]
        wf_main_cases = set(wf_main_df["case_id"])
        main_aff_cases = set(wf_main_df.loc[wf_main_df["correction_n"] > 0, "case_id"])
        main_cf_cases = set(wf_main_df.loc[wf_main_df["correction_n"] == 0, "case_id"])

        for scen_name, ref_name, scen_mask, dur_col, corr_col in scenario_specs:
            sel = work.loc[wf_mask & scen_mask]
            scen_cases = set(sel["case_id"])
            g1_df, g2_df = sel[sel[corr_col] > 0], sel[sel[corr_col] == 0]
            assert len(g1_df) + len(g2_df) == len(sel)

            comp_res = compare_duration_groups(g1_df, g2_df, duration_col=dur_col)
            g1, g2 = comp_res["group_1"], comp_res["group_2"]
            gap = comp_res["gap_days"]
            direction = _gap_direction(gap)
            dir_lookup[(wf, scen_name)] = direction
            ref_dir = dir_lookup[(wf, ref_name)]
            dir_changed = (
                False if scen_name == ref_name
                else (pd.NA if "unavailable" in (direction, ref_dir) else direction != ref_dir)
            )

            row = {
                "workflow": wf,
                "scenario": scen_name,
                "status": "available" if g1["item_n"] > 0 and g2["item_n"] > 0 else "unavailable_empty_group",
                "reference_scenario": ref_name,
                "main_window_item_n": len(wf_main_cases),
                "scenario_item_n": len(sel),
                "retained_from_main_n": len(scen_cases & wf_main_cases),
                "lost_from_main_n": len(wf_main_cases - scen_cases),
                "newly_eligible_n": len(scen_cases - wf_main_cases),
                "reclassified_affected_to_free_n": len(main_aff_cases & set(g2_df["case_id"])),
                "reclassified_free_to_affected_n": len(main_cf_cases & set(g1_df["case_id"])),
                "gap_days": gap,
                "relative_gap_pct": comp_res["relative_gap_pct"],
                "gap_direction": direction,
                "direction_changed": dir_changed,
            }
            _assign_group_stats(row, "affected", g1)
            _assign_group_stats(row, "correction_free", g2)
            rows.append(row)

    out_df = pd.DataFrame(rows, columns=SENSITIVITY_COLUMNS)
    out_df["direction_changed"] = out_df["direction_changed"].astype("boolean")
    return out_df


def write_aggregate_csv(df, path, int_cols=None):
    """Write aggregate comparison output preserving integer counts and 6-decimal floats."""
    out = df.copy()
    if int_cols is None:
        int_cols = [c for c in out.columns if c.endswith("_n") or c in ("bootstrap_seed", "bootstrap_attempted", "bootstrap_valid", "bootstrap_invalid")]
    for col in int_cols:
        if col in out.columns:
            out[col] = out[col].astype("Int64")
    out.to_csv(path, index=False, float_format="%.6f", na_rep="")


def parse_args():
    """Parse runtime CSV input and output directory arguments."""
    parser = argparse.ArgumentParser(description="Run statistical and sensitivity comparisons.")
    parser.add_argument("item_metrics_csv", type=Path, help="Input item_metrics.csv path")
    parser.add_argument("output_dir", type=Path, help="Directory for aggregate output CSV files")
    return parser.parse_args()


def main():
    """Execute statistical comparisons, bootstrap intervals, and sensitivity scenarios."""
    start = time.perf_counter()
    args = parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)

    df = load_and_validate_metrics(args.item_metrics_csv, check_expected_counts=True)
    stat_df = build_statistical_comparisons(df)
    sens_df = build_sensitivity_analysis(df)

    write_aggregate_csv(stat_df, args.output_dir / "statistical_comparisons.csv")
    write_aggregate_csv(sens_df, args.output_dir / "sensitivity_analysis.csv")

    elapsed = time.perf_counter() - start
    print(f"statistical_comparisons.csv: {len(stat_df)} rows, {stat_df.shape[1]} columns")
    print(f"sensitivity_analysis.csv: {len(sens_df)} rows, {sens_df.shape[1]} columns")
    main_rows = stat_df[
        (stat_df["comparison"] == "affected_vs_none")
        & (stat_df["scope"] == "full_window")
        & (stat_df["workflow"].isin(ELIGIBLE_WORKFLOWS))
    ]
    for _, r in main_rows.iterrows():
        print(
            f"  Workflow {r['workflow']}: affected={int(r['group_1_item_n']):,} ({r['group_1_median_days']:.1f}d), "
            f"ref={int(r['group_2_item_n']):,} ({r['group_2_median_days']:.1f}d), "
            f"gap={r['gap_days']:.1f}d ({r['relative_gap_pct']:.2f}%), "
            f"95% bootstrap=[{r['bootstrap_lower_days']:.1f}, {r['bootstrap_upper_days']:.1f}]"
        )
    print(f"Completed in {elapsed:.2f}s")


if __name__ == "__main__":
    main()
