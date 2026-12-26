"""Reproducible ML benchmark: rolling-origin backtest, feature importance & model card.

If processed Kaggle M5 data exists at `artifacts/data/m5_ca_1.parquet` (or `.csv.gz`),
runs on REAL M5 store CA_1. Otherwise runs on a clearly labeled, deterministic synthetic
retail benchmark dataset (12 SKUs x 240 days) so all reported metrics are real executions
and NEVER fabricated M5 numbers.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from src.forecasting.baselines import forecast_baselines
from src.forecasting.features import FEATURE_COLUMNS, build_direct_dataset, standardize_sales_panel
from src.forecasting.metrics import evaluate_predictions
from src.forecasting.model import QuantileForecastModel
from src.forecasting.pipeline import select_training_origins
from src.reorder.simulator import compare_policies


def generate_benchmark_retail_panel(n_skus: int = 12, n_days: int = 240, seed: int = 2026) -> pd.DataFrame:
    """Deterministic multi-category retail benchmark (SYNTHETIC — NOT Kaggle M5)."""
    rng = np.random.default_rng(seed)
    dates = pd.date_range("2026-04-01", periods=n_days, freq="D")
    categories = ["GROCERY", "DAIRY", "BAKERY", "BEVERAGES", "PHARMACY", "PERSONAL_CARE"]
    rows: list[dict[str, Any]] = []
    for i in range(n_skus):
        cat = categories[i % len(categories)]
        base = rng.uniform(5.0, 26.0)
        weekend_mult = rng.uniform(1.18, 1.48)
        price_base = round(float(rng.uniform(25.0, 420.0)), 2)
        trend_slope = rng.uniform(-0.015, 0.03)
        phase = rng.uniform(0, 2 * np.pi)

        for d_idx, d in enumerate(dates):
            is_weekend = d.dayofweek >= 5
            is_event = 1 if (d_idx % 30 in (26, 27, 28)) else 0
            # Occasional price promo discount drives higher demand (realistic elasticity)
            promo_discount = 0.85 if (d_idx % 42 in (10, 11, 12, 13)) else 1.0
            price = round(price_base * promo_discount, 2)
            season = 1.0 + 0.16 * np.sin(2.0 * np.pi * d_idx / 28.0 + phase)
            lam = max(
                0.3,
                (base + trend_slope * d_idx)
                * (weekend_mult if is_weekend else 1.0)
                * (1.40 if is_event else 1.0)
                * (1.28 if promo_discount < 1.0 else 1.0)
                * season,
            )
            sales = float(rng.poisson(lam))
            rows.append(
                {
                    "sku": f"{cat[:4]}_{i + 1:03d}",
                    "date": d,
                    "sales": sales,
                    "price": price,
                    "category": cat,
                    "is_event": is_event,
                    "snap": 0,
                }
            )
    return pd.DataFrame(rows)


def _compute_feature_importance(model: QuantileForecastModel) -> list[dict[str, Any]]:
    p50_model = model.models.get(0.50)
    if p50_model is None or not hasattr(p50_model, "feature_importances_"):
        return []
    imps = np.asarray(p50_model.feature_importances_, dtype=float)
    total = imps.sum() or 1.0
    pairs = [
        {"feature": col, "importance_pct": round(float(val / total * 100.0), 2)}
        for col, val in zip(FEATURE_COLUMNS, imps)
    ]
    return sorted(pairs, key=lambda x: x["importance_pct"], reverse=True)[:10]


def run_rolling_origin_benchmark(
    output_dir: Path = Path("artifacts/benchmark"),
    m5_path: Path = Path("artifacts/data/m5_ca_1.parquet"),
    horizon_days: int = 28,
    n_folds: int = 3,
    engine: str = "auto",
) -> dict[str, Any]:
    if m5_path.exists():
        panel = standardize_sales_panel(pd.read_parquet(m5_path))
        dataset_label = f"Kaggle M5 Store CA_1 ({m5_path})"
        is_m5 = True
    elif m5_path.with_suffix(".csv.gz").exists():
        alt = m5_path.with_suffix(".csv.gz")
        panel = standardize_sales_panel(pd.read_csv(alt))
        dataset_label = f"Kaggle M5 Store CA_1 ({alt})"
        is_m5 = True
    else:
        panel = standardize_sales_panel(generate_benchmark_retail_panel())
        dataset_label = "SYNTHETIC RETAIL BENCHMARK (12 SKUs x 240 days — NOT Kaggle M5)"
        is_m5 = False

    all_dates = [pd.Timestamp(d).normalize() for d in sorted(panel["date"].unique())]
    max_date = all_dates[-1]

    # Rolling-origin cutoffs spaced by horizon_days (strictly non-overlapping validation windows)
    fold_origins = [
        max_date - pd.Timedelta(days=horizon_days * k) for k in range(n_folds, 0, -1)
    ]

    fold_metrics: list[dict[str, Any]] = []
    agg_by_model: dict[str, list[dict[str, float]]] = {}
    last_ml_val = None
    last_base_val = None
    last_model = None
    resolved_engine = ""

    for fold_idx, val_origin in enumerate(fold_origins, start=1):
        val_end = val_origin + pd.Timedelta(days=horizon_days)
        train_hist = panel.loc[panel["date"] <= val_origin].copy()
        val_actuals = panel.loc[
            (panel["date"] > val_origin) & (panel["date"] <= val_end),
            ["sku", "date", "sales"],
        ].rename(columns={"date": "target_date"})

        train_origins = select_training_origins(
            all_dates=[d for d in all_dates if d <= val_origin],
            val_origin=val_origin,
            horizon_days=horizon_days,
            max_origins=16,
            origin_step_days=7,
        )
        train_ds, sku_enc, cat_enc = build_direct_dataset(
            panel=train_hist,
            origin_dates=train_origins,
            horizon_days=horizon_days,
            include_target=True,
        )
        assert pd.to_datetime(train_ds["target_date"]).max() <= val_origin

        model = QuantileForecastModel(engine=engine, params={"n_estimators": 140})
        model.sku_encoder = sku_enc
        model.category_encoder = cat_enc
        model.fit(train_ds, target_col="sales")
        resolved_engine = model.resolved_engine

        val_cal = panel.loc[
            (panel["date"] > val_origin) & (panel["date"] <= val_end),
            ["date", "is_event", "snap"],
        ].drop_duplicates(subset=["date"])
        val_feat, _, _ = build_direct_dataset(
            panel=train_hist,
            origin_dates=[val_origin],
            horizon_days=horizon_days,
            sku_encoder=sku_enc,
            category_encoder=cat_enc,
            future_calendar=val_cal,
            include_target=False,
        )
        ml_val = model.predict(val_feat).merge(val_actuals, on=["sku", "target_date"], how="inner")
        baselines = forecast_baselines(train_hist, origin_date=val_origin, horizon_days=horizon_days)

        per_model: dict[str, dict[str, Any]] = {}
        for name, bdf in baselines.items():
            merged = bdf.merge(val_actuals, on=["sku", "target_date"], how="inner")
            per_model[name] = evaluate_predictions(train_hist, merged, pred_col="p50")
            agg_by_model.setdefault(name, []).append(per_model[name])

        ml_name = f"global_{resolved_engine}_quantile"
        per_model[ml_name] = evaluate_predictions(train_hist, ml_val, pred_col="p50")
        agg_by_model.setdefault(ml_name, []).append(per_model[ml_name])

        fold_metrics.append(
            {
                "fold": fold_idx,
                "train_cutoff": val_origin.strftime("%Y-%m-%d"),
                "val_start": (val_origin + pd.Timedelta(days=1)).strftime("%Y-%m-%d"),
                "val_end": val_end.strftime("%Y-%m-%d"),
                "metrics": per_model,
            }
        )
        last_ml_val = ml_val
        last_base_val = baselines["seasonal_naive_7"].merge(val_actuals, on=["sku", "target_date"], how="inner")
        last_model = model

    # Mean metrics across all rolling-origin folds
    summary_table: dict[str, dict[str, float | None]] = {}
    for m_name, rows in agg_by_model.items():
        keys = rows[0].keys()
        summary_table[m_name] = {}
        for k in keys:
            vals = [r[k] for r in rows if r.get(k) is not None]
            summary_table[m_name][k] = round(float(np.mean(vals)), 4) if vals else None

    # Simulated stockout vs leftover comparison on final fold
    sim = compare_policies(
        ml_val_df=last_ml_val,
        baseline_val_df=last_base_val,
        lead_time_days=5,
        initial_stock_days=7.0,
        service_level=0.90,
    )
    sim_clean = {k: v for k, v in sim.items() if k not in ("ml_trajectory", "baseline_trajectory")}
    feat_imp = _compute_feature_importance(last_model) if last_model is not None else []

    report = {
        "dataset": dataset_label,
        "is_real_m5": is_m5,
        "engine": resolved_engine,
        "horizon_days": horizon_days,
        "n_folds": n_folds,
        "sku_count": int(panel["sku"].nunique()),
        "total_rows": int(len(panel)),
        "mean_metrics_across_folds": summary_table,
        "fold_metrics": fold_metrics,
        "top_features_p50": feat_imp,
        "simulated_reorder_comparison": sim_clean,
    }

    output_dir.mkdir(parents=True, exist_ok=True)
    json_path = output_dir / "model_card.json"
    md_path = output_dir / "MODEL_CARD.md"
    json_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    # Generate concise Markdown Model Card
    lines = [
        "# ShelfSense — Forecasting Model Card & Benchmark",
        "",
        f"- **Dataset:** {dataset_label}",
        f"- **Engine:** `{resolved_engine}` (direct multi-horizon quantile regressors: `p10`, `p50`, `p90`)",
        f"- **Validation:** {n_folds}-fold rolling-origin time-based cross-validation (`horizon={horizon_days}` days, zero future leakage)",
        f"- **Scale:** {report['sku_count']} SKUs, {report['total_rows']:,} SKU-day rows",
        "",
        "## Mean Accuracy Across Folds",
        "",
        "| Model | RMSSE | WAPE (%) | MAE | RMSE | Pinball p50 | 80% Coverage (%) |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for name, m in summary_table.items():
        lines.append(
            f"| `{name}` | {m.get('rmsse')} | {m.get('wape_pct')} | {m.get('mae')} | {m.get('rmse')} | {m.get('pinball_p50')} | {m.get('coverage_80_pct')} |"
        )

    lines.extend(
        [
            "",
            "## Simulated Reorder Policy Comparison (Final Fold)",
            "",
            f"> {sim_clean['label']}",
            "",
            "| Policy | Fill Rate (%) | Stockout Units | Stockout SKU-Days | Ending On-Hand |",
            "|---|---:|---:|---:|---:|",
            f"| ML Quantile (`p50` + `p90-p50` safety) | {sim_clean['ml_policy']['fill_rate_pct']} | {sim_clean['ml_policy']['stockout_units']} | {sim_clean['ml_policy']['stockout_sku_days']} | {sim_clean['ml_policy']['ending_on_hand']} |",
            f"| Baseline (`seasonal_naive_7`, no buffer) | {sim_clean['baseline_policy']['fill_rate_pct']} | {sim_clean['baseline_policy']['stockout_units']} | {sim_clean['baseline_policy']['stockout_sku_days']} | {sim_clean['baseline_policy']['ending_on_hand']} |",
            "",
        ]
    )
    if feat_imp:
        lines.extend(["## Top Feature Importances (p50 Model)", "", "| Feature | Importance (%) |", "|---|---:|"])
        for f in feat_imp:
            lines.append(f"| `{f['feature']}` | {f['importance_pct']} |")

    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Run rolling-origin ML benchmark & generate Model Card.")
    parser.add_argument("--horizon", type=int, default=28)
    parser.add_argument("--folds", type=int, default=3)
    parser.add_argument("--engine", choices=["auto", "lightgbm", "sklearn_hgb"], default="auto")
    parser.add_argument("--output-dir", type=Path, default=Path("artifacts/benchmark"))
    args = parser.parse_args()

    rep = run_rolling_origin_benchmark(
        output_dir=args.output_dir,
        horizon_days=args.horizon,
        n_folds=args.folds,
        engine=args.engine,
    )
    print(json.dumps(rep["mean_metrics_across_folds"], indent=2))
    print(json.dumps(rep["simulated_reorder_comparison"], indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
