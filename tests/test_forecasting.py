"""Phase 2 unit tests: metrics, baselines, zero-leakage proof, and quantile model."""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.forecasting.baselines import forecast_baselines
from src.forecasting.features import build_direct_dataset, standardize_sales_panel
from src.forecasting.metrics import (
    compute_interval_coverage,
    compute_pinball_loss,
    compute_rmsse,
    compute_wape,
)
from src.forecasting.pipeline import train_and_evaluate


def _make_synthetic_panel(n_days: int = 120, n_skus: int = 4) -> pd.DataFrame:
    """Tiny synthetic fixture ONLY for verifying forecasting logic (NOT M5 data)."""
    rng = np.random.default_rng(7)
    dates = pd.date_range("2026-01-01", periods=n_days, freq="D")
    rows = []
    for s in range(n_skus):
        base = 8.0 + 4.0 * s
        for d in dates:
            boost = 1.4 if d.dayofweek >= 5 else 1.0
            rows.append(
                {
                    "sku": f"SKU_{s}",
                    "date": d,
                    "sales": float(rng.poisson(base * boost)),
                    "price": 100.0 + 15.0 * s,
                    "category": "CAT_A" if s % 2 == 0 else "CAT_B",
                    "is_event": 0,
                    "snap": 0,
                }
            )
    return pd.DataFrame(rows)


def test_metrics_known_values() -> None:
    y = np.array([10.0, 20.0, 30.0])
    yhat = np.array([12.0, 18.0, 30.0])
    assert abs(compute_wape(y, yhat) - (4.0 / 60.0)) < 1e-9
    assert compute_pinball_loss(y, y, 0.5) == 0.0
    assert compute_interval_coverage(y, np.array([9, 19, 25]), np.array([11, 21, 35])) == 1.0

    train = pd.DataFrame(
        {
            "sku": ["A"] * 4,
            "date": pd.date_range("2026-01-01", periods=4),
            "sales": [1.0, 3.0, 1.0, 3.0],  # diffs = [2, -2, 2] -> scale = 4.0
        }
    )
    eval_df = pd.DataFrame(
        {
            "sku": ["A"] * 2,
            "date": pd.date_range("2026-01-05", periods=2),
            "sales": [2.0, 4.0],
            "p50": [4.0, 2.0],  # mse = 4.0 -> rmsse = sqrt(4/4) = 1.0
        }
    )
    assert abs(compute_rmsse(train, eval_df) - 1.0) < 1e-9


def test_zero_leakage_future_sales_perturbation() -> None:
    """Modifying sales AFTER origin_date must leave ALL features for target_date > origin identical."""
    panel = _make_synthetic_panel(n_days=90, n_skus=2)
    origin = pd.Timestamp("2026-03-01")

    panel_perturbed = panel.copy()
    panel_perturbed.loc[panel_perturbed["date"] > origin, "sales"] = 99999.0

    f1, sku_enc, cat_enc = build_direct_dataset(
        panel=standardize_sales_panel(panel),
        origin_dates=[origin],
        horizon_days=28,
        include_target=False,
    )
    f2, _, _ = build_direct_dataset(
        panel=standardize_sales_panel(panel_perturbed),
        origin_dates=[origin],
        horizon_days=28,
        sku_encoder=sku_enc,
        category_encoder=cat_enc,
        include_target=False,
    )
    numeric_cols = [c for c in f1.columns if c not in ("sku", "category", "origin_date", "target_date")]
    pd.testing.assert_frame_equal(f1[numeric_cols], f2[numeric_cols])


def test_baselines_produce_non_negative_ordered_quantiles() -> None:
    panel = _make_synthetic_panel(n_days=60, n_skus=2)
    origin = panel["date"].max()
    res = forecast_baselines(panel, origin_date=origin, horizon_days=28)
    assert set(res.keys()) == {"naive_last", "seasonal_naive_7", "moving_avg_7", "moving_avg_28"}
    for df in res.values():
        assert len(df) == 56
        assert (df["p10"] >= 0).all()
        assert (df["p10"] <= df["p50"]).all()
        assert (df["p50"] <= df["p90"]).all()


def test_train_and_evaluate_lightgbm_end_to_end() -> None:
    panel = _make_synthetic_panel(n_days=100, n_skus=3)
    out = train_and_evaluate(
        panel_df=panel,
        horizon_days=14,
        max_origins=6,
        origin_step_days=7,
        engine="auto",
        model_params={"n_estimators": 40},
    )
    report = out["report"]
    assert report["engine"] in {"lightgbm", "sklearn_hgb"}
    ml_key = report["ml_model_name"]
    assert ml_key in report["metrics"]
    assert report["metrics"][ml_key]["rmsse"] is not None
    assert report["metrics"][ml_key]["wape"] is not None

    future = out["future_predictions"]
    assert len(future) == 3 * 14
    assert (future["p10"] >= 0).all()
    assert (future["p10"] <= future["p50"]).all()
    assert (future["p50"] <= future["p90"]).all()
