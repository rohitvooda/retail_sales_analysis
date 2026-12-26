"""Phase 8 unit tests: data drift detection (PSI, mean shift, insufficient data)."""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.monitoring.drift import compute_psi, evaluate_sales_drift


def test_psi_identical_distributions_is_zero() -> None:
    arr = np.array([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], dtype=float)
    assert compute_psi(arr, arr) < 1e-4


def test_evaluate_sales_drift_detects_shift() -> None:
    dates = pd.date_range("2026-01-01", periods=90, freq="D")
    rng = np.random.default_rng(0)
    sales = np.concatenate([rng.poisson(5, 60), rng.poisson(20, 30)]).astype(float)
    df = pd.DataFrame({"sku": "A", "date": dates, "sales": sales})
    rep = evaluate_sales_drift(df, recent_days=28, min_reference_days=28)
    assert rep["status"] == "DRIFT"
    assert rep["psi_score"] >= 0.25
    assert rep["mean_shift_pct"] > 100.0


def test_evaluate_sales_drift_insufficient_data() -> None:
    df = pd.DataFrame(
        {"sku": "A", "date": pd.date_range("2026-01-01", periods=10), "sales": [1.0] * 10}
    )
    rep = evaluate_sales_drift(df, recent_days=28, min_reference_days=28)
    assert rep["status"] == "INSUFFICIENT_DATA"
