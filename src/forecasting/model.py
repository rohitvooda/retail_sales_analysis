"""Global multi-quantile forecasting model (LightGBM with sklearn fallback)."""

from __future__ import annotations

import importlib.util
import os
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from src.forecasting.features import FEATURE_COLUMNS

QUANTILES = (0.10, 0.50, 0.90)

# Pre-import LightGBM on the main thread so Windows does not call LoadLibrary
# inside an AnyIO/FastAPI worker thread (which can trigger 0xc0000008 on Win32).
_LGBM_MODULE = None
if importlib.util.find_spec("lightgbm") is not None:
    try:
        import lightgbm as _LGBM_MODULE  # type: ignore[no-redef]
    except Exception:
        _LGBM_MODULE = None


def has_lightgbm() -> bool:
    return _LGBM_MODULE is not None


@dataclass
class QuantileForecastModel:
    """Trains three quantile regressors (p10, p50, p90) with non-crossing enforcement."""

    quantiles: tuple[float, ...] = QUANTILES
    engine: str = "auto"
    params: dict[str, Any] = field(default_factory=dict)
    random_state: int = 42
    feature_columns: list[str] = field(default_factory=lambda: list(FEATURE_COLUMNS))
    models: dict[float, Any] = field(default_factory=dict)
    sku_encoder: dict[str, int] = field(default_factory=dict)
    category_encoder: dict[str, int] = field(default_factory=dict)
    resolved_engine: str = ""

    def _resolve_engine(self) -> str:
        if self.engine == "auto":
            return "lightgbm" if has_lightgbm() else "sklearn_hgb"
        if self.engine == "lightgbm" and not has_lightgbm():
            raise RuntimeError("LightGBM requested but not installed. Run `pip install lightgbm`.")
        return self.engine

    def fit(self, train_df: pd.DataFrame, target_col: str = "sales") -> "QuantileForecastModel":
        engine = self._resolve_engine()
        self.resolved_engine = engine
        X = train_df[self.feature_columns].astype("float32")
        y = train_df[target_col].to_numpy(dtype="float32")

        self.models = {}
        for q in self.quantiles:
            if engine == "lightgbm":
                lgb = _LGBM_MODULE
                if lgb is None:
                    raise RuntimeError("LightGBM failed to import.")

                cfg = {
                    "objective": "quantile",
                    "alpha": q,
                    "n_estimators": 250,
                    "learning_rate": 0.05,
                    "num_leaves": 31,
                    "min_child_samples": max(5, min(30, len(train_df) // 20)),
                    "subsample": 0.8,
                    "colsample_bytree": 0.8,
                    "random_state": self.random_state,
                    "n_jobs": 1 if os.name == "nt" else -1,
                    "verbose": -1,
                }
                for k, v in self.params.items():
                    if k == "max_iter":
                        cfg["n_estimators"] = v
                    else:
                        cfg[k] = v
                model = lgb.LGBMRegressor(**cfg)
                model.fit(X, y)
            elif engine == "sklearn_hgb":
                from sklearn.ensemble import HistGradientBoostingRegressor

                cfg = {
                    "loss": "quantile",
                    "quantile": q,
                    "max_iter": 200,
                    "learning_rate": 0.05,
                    "max_leaf_nodes": 31,
                    "min_samples_leaf": max(5, min(20, len(train_df) // 20)),
                    "random_state": self.random_state,
                }
                for k, v in self.params.items():
                    if k == "n_estimators":
                        cfg["max_iter"] = v
                    else:
                        cfg[k] = v
                model = HistGradientBoostingRegressor(**cfg)
                model.fit(X, y)
            else:
                raise ValueError(f"Unsupported engine '{engine}'.")
            self.models[q] = model
        return self

    def predict(self, feat_df: pd.DataFrame) -> pd.DataFrame:
        if not self.models:
            raise RuntimeError("Model is not fitted yet.")
        X = feat_df[self.feature_columns].astype("float32")
        out = feat_df[["sku", "origin_date", "target_date", "horizon"]].copy()
        if "sales" in feat_df.columns:
            out["sales"] = feat_df["sales"].to_numpy(dtype=float)

        raw_preds = []
        for q in sorted(self.quantiles):
            preds = np.clip(self.models[q].predict(X), 0.0, None)
            raw_preds.append(preds)

        # Enforce non-crossing quantiles: p10 <= p50 <= p90
        sorted_preds = np.sort(np.vstack(raw_preds), axis=0)
        for idx, q in enumerate(sorted(self.quantiles)):
            col = f"p{int(round(q * 100))}"
            out[col] = np.round(sorted_preds[idx], 4)
        return out
