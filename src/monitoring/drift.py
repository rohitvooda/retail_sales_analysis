"""Data drift detection using Population Stability Index (PSI) and distribution shifts.

Compares a shop's recent sales window against its earlier reference window (training window).
Thresholds follow standard industry rules of thumb:
  - PSI < 0.10  -> OK (no significant drift)
  - 0.10 <= PSI < 0.25 -> WARN (moderate shift; review/monitor)
  - PSI >= 0.25 -> DRIFT (significant shift; retrain recommended)
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd


def compute_psi(reference: np.ndarray, current: np.ndarray, bins: int = 8) -> float:
    """Compute Population Stability Index between two 1D numeric arrays."""
    ref = np.asarray(reference, dtype=float)
    cur = np.asarray(current, dtype=float)
    ref = ref[np.isfinite(ref)]
    cur = cur[np.isfinite(cur)]
    if len(ref) == 0 or len(cur) == 0:
        return 0.0

    # Quantile bin edges from reference; deduplicate for zero-inflated retail sales
    quantiles = np.linspace(0.0, 1.0, bins + 1)
    edges = np.unique(np.quantile(ref, quantiles))
    if len(edges) < 2:
        return 0.0

    # Expand outer edges so extreme values in current fall in end bins
    edges[0] = min(edges[0], float(cur.min())) - 1e-6
    edges[-1] = max(edges[-1], float(cur.max())) + 1e-6

    ref_counts, _ = np.histogram(ref, bins=edges)
    cur_counts, _ = np.histogram(cur, bins=edges)

    eps = 1e-4
    ref_pct = np.clip(ref_counts / ref_counts.sum(), eps, 1.0)
    cur_pct = np.clip(cur_counts / cur_counts.sum(), eps, 1.0)
    ref_pct /= ref_pct.sum()
    cur_pct /= cur_pct.sum()

    psi = float(np.sum((cur_pct - ref_pct) * np.log(cur_pct / ref_pct)))
    return round(max(0.0, psi), 5)


def evaluate_sales_drift(
    sales_df: pd.DataFrame,
    recent_days: int = 28,
    min_reference_days: int = 28,
) -> dict[str, Any]:
    """Compare recent `recent_days` sales distribution against prior history."""
    if sales_df.empty or not {"sku", "date", "sales"}.issubset(sales_df.columns):
        return {
            "status": "INSUFFICIENT_DATA",
            "psi_score": 0.0,
            "mean_shift_pct": 0.0,
            "zero_rate_shift_pct": 0.0,
            "reference_window": None,
            "current_window": None,
            "details": {"reason": "Need non-empty sales data with sku, date, sales."},
        }

    df = sales_df.copy()
    df["date"] = pd.to_datetime(df["date"]).dt.normalize()
    df["sales"] = pd.to_numeric(df["sales"], errors="coerce").fillna(0.0)

    max_date = df["date"].max()
    min_date = df["date"].min()
    total_days = int((max_date - min_date).days) + 1
    if total_days < recent_days + min_reference_days:
        return {
            "status": "INSUFFICIENT_DATA",
            "psi_score": 0.0,
            "mean_shift_pct": 0.0,
            "zero_rate_shift_pct": 0.0,
            "reference_window": None,
            "current_window": None,
            "details": {
                "reason": f"Need at least {recent_days + min_reference_days} days; found {total_days}."
            },
        }

    cutoff = max_date - pd.Timedelta(days=recent_days)
    ref = df.loc[df["date"] <= cutoff]
    cur = df.loc[df["date"] > cutoff]

    ref_vals = ref["sales"].to_numpy(dtype=float)
    cur_vals = cur["sales"].to_numpy(dtype=float)

    psi = compute_psi(ref_vals, cur_vals)
    ref_mean = float(ref_vals.mean())
    cur_mean = float(cur_vals.mean())
    mean_shift_pct = ((cur_mean - ref_mean) / ref_mean * 100.0) if ref_mean > 0 else 0.0

    ref_zero_pct = float((ref_vals == 0).mean() * 100.0)
    cur_zero_pct = float((cur_vals == 0).mean() * 100.0)
    zero_shift_pct = cur_zero_pct - ref_zero_pct

    # Identify top 5 SKUs with largest absolute mean shift
    ref_sku = ref.groupby("sku", observed=True)["sales"].mean()
    cur_sku = cur.groupby("sku", observed=True)["sales"].mean()
    sku_comp = pd.DataFrame({"ref_mean": ref_sku, "cur_mean": cur_sku}).fillna(0.0)
    sku_comp["abs_diff"] = (sku_comp["cur_mean"] - sku_comp["ref_mean"]).abs()
    sku_comp["pct_change"] = np.where(
        sku_comp["ref_mean"] > 0,
        (sku_comp["cur_mean"] - sku_comp["ref_mean"]) / sku_comp["ref_mean"] * 100.0,
        0.0,
    )
    top_shifted = [
        {
            "sku": str(sku),
            "ref_mean": round(float(r["ref_mean"]), 2),
            "cur_mean": round(float(r["cur_mean"]), 2),
            "pct_change": round(float(r["pct_change"]), 1),
        }
        for sku, r in sku_comp.sort_values("abs_diff", ascending=False).head(5).iterrows()
    ]

    if psi >= 0.25 or abs(mean_shift_pct) >= 35.0:
        status = "DRIFT"
    elif psi >= 0.10 or abs(mean_shift_pct) >= 20.0:
        status = "WARN"
    else:
        status = "OK"

    return {
        "status": status,
        "psi_score": psi,
        "mean_shift_pct": round(mean_shift_pct, 2),
        "zero_rate_shift_pct": round(zero_shift_pct, 2),
        "reference_window": f"{ref['date'].min().date()} to {ref['date'].max().date()}",
        "current_window": f"{cur['date'].min().date()} to {cur['date'].max().date()}",
        "details": {
            "reference_mean": round(ref_mean, 3),
            "current_mean": round(cur_mean, 3),
            "reference_zero_pct": round(ref_zero_pct, 2),
            "current_zero_pct": round(cur_zero_pct, 2),
            "reference_rows": int(len(ref)),
            "current_rows": int(len(cur)),
            "top_shifted_skus": top_shifted,
        },
    }
