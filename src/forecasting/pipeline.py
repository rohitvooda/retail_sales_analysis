"""End-to-end Phase 2 training, time-based validation, and 28-day forecasting pipeline."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import joblib
import pandas as pd

from src.forecasting.baselines import forecast_baselines
from src.forecasting.features import build_direct_dataset, standardize_sales_panel
from src.forecasting.metrics import evaluate_predictions
from src.forecasting.model import QuantileForecastModel


def select_training_origins(
    all_dates: list[pd.Timestamp],
    val_origin: pd.Timestamp,
    horizon_days: int,
    max_origins: int = 24,
    origin_step_days: int = 7,
) -> list[pd.Timestamp]:
    """Select strictly historical origins whose entire target window ends <= val_origin.

    Guarantees ZERO leakage into the validation window (target_date <= val_origin).
    """
    max_train_origin = val_origin - pd.Timedelta(days=horizon_days)
    min_train_origin = all_dates[0] + pd.Timedelta(days=min(28, max(0, len(all_dates) // 4)))
    eligible = [d for d in all_dates if min_train_origin <= d <= max_train_origin]
    if not eligible:
        # Compact datasets (e.g., short customer history): use all dates up to max_train_origin
        eligible = [d for d in all_dates if d <= max_train_origin]
    if not eligible:
        raise ValueError(
            f"Not enough history for horizon={horizon_days} days before validation origin {val_origin.date()}."
        )

    sampled = list(reversed(eligible[::-origin_step_days]))
    if len(sampled) > max_origins:
        sampled = sampled[-max_origins:]
    return sampled


def train_and_evaluate(
    panel_df: pd.DataFrame,
    horizon_days: int = 28,
    max_origins: int = 24,
    origin_step_days: int = 7,
    engine: str = "auto",
    model_params: dict[str, Any] | None = None,
    output_dir: Path | None = None,
) -> dict[str, Any]:
    """Run strict time-based holdout validation (last `horizon_days` days) and generate future forecast."""
    panel = standardize_sales_panel(panel_df)
    all_dates = sorted(panel["date"].unique())
    if len(all_dates) < horizon_days + 7:
        raise ValueError(
            f"Need at least {horizon_days + 7} distinct dates for time-based validation; got {len(all_dates)}."
        )

    max_date = pd.Timestamp(all_dates[-1]).normalize()
    val_origin = max_date - pd.Timedelta(days=horizon_days)
    train_history = panel.loc[panel["date"] <= val_origin].copy()
    val_actuals = panel.loc[panel["date"] > val_origin, ["sku", "date", "sales"]].rename(
        columns={"date": "target_date"}
    )

    train_origins = select_training_origins(
        all_dates=[pd.Timestamp(d).normalize() for d in all_dates],
        val_origin=val_origin,
        horizon_days=horizon_days,
        max_origins=max_origins,
        origin_step_days=origin_step_days,
    )

    # 1. Build strictly leak-free training dataset using ONLY history <= val_origin
    train_ds, sku_enc, cat_enc = build_direct_dataset(
        panel=train_history,
        origin_dates=train_origins,
        horizon_days=horizon_days,
        include_target=True,
    )

    # Assert zero leakage: no training target_date ever exceeds val_origin
    assert pd.to_datetime(train_ds["target_date"]).max() <= val_origin

    # 2. Fit global quantile model
    model = QuantileForecastModel(engine=engine, params=model_params or {})
    model.sku_encoder = sku_enc
    model.category_encoder = cat_enc
    model.fit(train_ds, target_col="sales")

    # 3. Evaluate model on held-out validation window using ONLY origin snapshots <= val_origin
    val_calendar = panel.loc[panel["date"] > val_origin, ["date", "is_event", "snap"]].drop_duplicates(
        subset=["date"]
    )
    val_feat, _, _ = build_direct_dataset(
        panel=train_history,
        origin_dates=[val_origin],
        horizon_days=horizon_days,
        sku_encoder=sku_enc,
        category_encoder=cat_enc,
        future_calendar=val_calendar,
        include_target=False,
    )
    ml_val_preds = model.predict(val_feat).merge(val_actuals, on=["sku", "target_date"], how="inner")

    # 4. Evaluate all baselines on exact same validation rows
    baseline_val_preds = forecast_baselines(train_history, origin_date=val_origin, horizon_days=horizon_days)
    metrics_by_model: dict[str, dict[str, Any]] = {}
    for name, bdf in baseline_val_preds.items():
        merged = bdf.merge(val_actuals, on=["sku", "target_date"], how="inner")
        metrics_by_model[name] = evaluate_predictions(train_history, merged, pred_col="p50")

    ml_name = f"global_{model.resolved_engine}_quantile"
    metrics_by_model[ml_name] = evaluate_predictions(train_history, ml_val_preds, pred_col="p50")

    # 5. Refit on full history (including latest validation days) to issue future forecast
    final_origins = select_training_origins(
        all_dates=[pd.Timestamp(d).normalize() for d in all_dates],
        val_origin=max_date,
        horizon_days=horizon_days,
        max_origins=max_origins,
        origin_step_days=origin_step_days,
    )
    full_train_ds, full_sku_enc, full_cat_enc = build_direct_dataset(
        panel=panel,
        origin_dates=final_origins,
        horizon_days=horizon_days,
        include_target=True,
    )
    final_model = QuantileForecastModel(engine=engine, params=model_params or {})
    final_model.sku_encoder = full_sku_enc
    final_model.category_encoder = full_cat_enc
    final_model.fit(full_train_ds, target_col="sales")

    future_feat, _, _ = build_direct_dataset(
        panel=panel,
        origin_dates=[max_date],
        horizon_days=horizon_days,
        sku_encoder=full_sku_enc,
        category_encoder=full_cat_enc,
        future_calendar=None,
        include_target=False,
    )
    future_preds = final_model.predict(future_feat)

    # Also store validation baseline forecast for Phase 3 stock simulation comparison
    baseline_compare_df = baseline_val_preds["seasonal_naive_7"].merge(
        val_actuals, on=["sku", "target_date"], how="inner"
    )

    report: dict[str, Any] = {
        "engine": model.resolved_engine,
        "ml_model_name": ml_name,
        "horizon_days": horizon_days,
        "train_origin_count": len(train_origins),
        "val_origin_date": val_origin.strftime("%Y-%m-%d"),
        "val_start_date": (val_origin + pd.Timedelta(days=1)).strftime("%Y-%m-%d"),
        "val_end_date": max_date.strftime("%Y-%m-%d"),
        "forecast_origin_date": max_date.strftime("%Y-%m-%d"),
        "sku_count": int(panel["sku"].nunique()),
        "val_row_count": int(len(ml_val_preds)),
        "metrics": metrics_by_model,
    }

    if output_dir is not None:
        output_dir.mkdir(parents=True, exist_ok=True)
        model_path = output_dir / "quantile_model.joblib"
        val_preds_path = output_dir / "val_predictions.csv"
        baseline_val_path = output_dir / "val_baseline_seasonal_naive.csv"
        future_path = output_dir / "future_forecast.csv"
        report_path = output_dir / "metrics.json"

        joblib.dump(final_model, model_path)
        ml_val_preds.to_csv(val_preds_path, index=False)
        baseline_compare_df.to_csv(baseline_val_path, index=False)
        future_preds.to_csv(future_path, index=False)
        report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

        report["artifacts"] = {
            "model_path": str(model_path),
            "val_predictions_path": str(val_preds_path),
            "val_baseline_path": str(baseline_val_path),
            "future_forecast_path": str(future_path),
            "metrics_path": str(report_path),
        }

    return {
        "report": report,
        "val_predictions": ml_val_preds,
        "val_baseline_predictions": baseline_compare_df,
        "future_predictions": future_preds,
        "train_history": train_history,
        "model": final_model,
    }


def _load_input(path: Path) -> pd.DataFrame:
    if path.suffix == ".parquet":
        return pd.read_parquet(path)
    return pd.read_csv(path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Train baselines + LightGBM 28-day quantile model.")
    parser.add_argument("--input", type=Path, default=Path("artifacts/data/m5_ca_1.parquet"))
    parser.add_argument("--output-dir", type=Path, default=Path("artifacts/forecast"))
    parser.add_argument("--horizon", type=int, default=28)
    parser.add_argument("--max-origins", type=int, default=24)
    parser.add_argument("--origin-step", type=int, default=7)
    parser.add_argument("--engine", choices=["auto", "lightgbm", "sklearn_hgb"], default="auto")
    args = parser.parse_args(argv)

    input_path = args.input
    if not input_path.exists():
        # Auto-check csv.gz fallback created by prepare.py
        alt = input_path.with_suffix(".csv.gz")
        if alt.exists():
            input_path = alt
        else:
            print(
                f"ERROR: Input dataset not found at '{args.input}'. Run `python prepare.py` with M5 CSVs in ./data first.",
                file=sys.stderr,
            )
            return 1

    df = _load_input(input_path)
    result = train_and_evaluate(
        panel_df=df,
        horizon_days=args.horizon,
        max_origins=args.max_origins,
        origin_step_days=args.origin_step,
        engine=args.engine,
        output_dir=args.output_dir,
    )
    print(json.dumps(result["report"], indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
