"""Forecast accuracy and quantile calibration metrics (RMSSE, WAPE, MAE, RMSE, Pinball)."""

from __future__ import annotations

import numpy as np
import pandas as pd


def compute_wape(y_true: np.ndarray | pd.Series, y_pred: np.ndarray | pd.Series) -> float:
    """Weighted Absolute Percentage Error as a ratio (e.g. 0.25 = 25%).

    Returns NaN if total actual demand is 0.
    """
    yt = np.asarray(y_true, dtype=float)
    yp = np.asarray(y_pred, dtype=float)
    denom = np.abs(yt).sum()
    if denom == 0:
        return float("nan")
    return float(np.abs(yt - yp).sum() / denom)


def compute_mae(y_true: np.ndarray | pd.Series, y_pred: np.ndarray | pd.Series) -> float:
    yt = np.asarray(y_true, dtype=float)
    yp = np.asarray(y_pred, dtype=float)
    return float(np.abs(yt - yp).mean())


def compute_rmse(y_true: np.ndarray | pd.Series, y_pred: np.ndarray | pd.Series) -> float:
    yt = np.asarray(y_true, dtype=float)
    yp = np.asarray(y_pred, dtype=float)
    return float(np.sqrt(np.mean((yt - yp) ** 2)))


def compute_pinball_loss(
    y_true: np.ndarray | pd.Series, y_pred: np.ndarray | pd.Series, quantile: float
) -> float:
    """Quantile (pinball) loss; lower is better."""
    yt = np.asarray(y_true, dtype=float)
    yp = np.asarray(y_pred, dtype=float)
    err = yt - yp
    return float(np.mean(np.maximum(quantile * err, (quantile - 1.0) * err)))


def compute_interval_coverage(
    y_true: np.ndarray | pd.Series,
    q_low: np.ndarray | pd.Series,
    q_high: np.ndarray | pd.Series,
) -> float:
    """Fraction of actuals falling inside [q_low, q_high]."""
    yt = np.asarray(y_true, dtype=float)
    ql = np.asarray(q_low, dtype=float)
    qh = np.asarray(q_high, dtype=float)
    return float(np.mean((yt >= ql) & (yt <= qh)))


def compute_rmsse(
    train_df: pd.DataFrame,
    eval_df: pd.DataFrame,
    sku_col: str = "sku",
    date_col: str = "date",
    target_col: str = "sales",
    pred_col: str = "p50",
) -> float:
    """Compute M5-style mean RMSSE across SKUs.

    For each SKU:
      scale = mean((y_t - y_{t-1})^2) over its active training history
              (starting at the first non-zero sale, matching M5 definition).
      rmsse_i = sqrt(mean((y_eval - y_pred)^2) / scale).
    Series with fewer than 2 active training points or zero scale are excluded.
    """
    train_sorted = train_df[[sku_col, date_col, target_col]].sort_values([sku_col, date_col])
    scales: dict[str, float] = {}
    for sku, grp in train_sorted.groupby(sku_col, observed=True):
        vals = grp[target_col].to_numpy(dtype=float)
        nonzero_idx = np.flatnonzero(vals > 0)
        if len(nonzero_idx) == 0:
            continue
        active = vals[nonzero_idx[0] :]
        if len(active) < 2:
            continue
        denom = float(np.mean(np.diff(active) ** 2))
        if denom > 0:
            scales[str(sku)] = denom

    if not scales:
        return float("nan")

    scores: list[float] = []
    for sku, grp in eval_df.groupby(sku_col, observed=True):
        key = str(sku)
        if key not in scales:
            continue
        mse = float(np.mean((grp[target_col].to_numpy(dtype=float) - grp[pred_col].to_numpy(dtype=float)) ** 2))
        scores.append(float(np.sqrt(mse / scales[key])))

    return float(np.mean(scores)) if scores else float("nan")


def evaluate_predictions(
    train_df: pd.DataFrame,
    eval_df: pd.DataFrame,
    pred_col: str = "p50",
    target_col: str = "sales",
    sku_col: str = "sku",
    date_col: str = "date",
) -> dict[str, float | None]:
    """Compute full evaluation dictionary for a forecast DataFrame."""
    y_true = eval_df[target_col].to_numpy(dtype=float)
    y_pred = eval_df[pred_col].to_numpy(dtype=float)

    def _clean(v: float) -> float | None:
        return None if np.isnan(v) or np.isinf(v) else round(float(v), 5)

    wape = compute_wape(y_true, y_pred)
    result: dict[str, float | None] = {
        "rmsse": _clean(compute_rmsse(train_df, eval_df, sku_col=sku_col, date_col=date_col, target_col=target_col, pred_col=pred_col)),
        "wape": _clean(wape),
        "wape_pct": _clean(wape * 100.0) if not np.isnan(wape) else None,
        "mae": _clean(compute_mae(y_true, y_pred)),
        "rmse": _clean(compute_rmse(y_true, y_pred)),
    }
    if {"p10", "p50", "p90"}.issubset(eval_df.columns):
        result["pinball_p10"] = _clean(compute_pinball_loss(y_true, eval_df["p10"], 0.10))
        result["pinball_p50"] = _clean(compute_pinball_loss(y_true, eval_df["p50"], 0.50))
        result["pinball_p90"] = _clean(compute_pinball_loss(y_true, eval_df["p90"], 0.90))
        result["coverage_80_pct"] = _clean(
            compute_interval_coverage(y_true, eval_df["p10"], eval_df["p90"]) * 100.0
        )
    return result
