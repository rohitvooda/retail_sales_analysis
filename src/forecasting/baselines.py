"""Baseline forecasters (naive, seasonal naive 7d, moving average 7d & 28d).

All baselines operate strictly on sales observed on or before `origin_date`.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.forecasting.features import standardize_sales_panel

Z_10 = -1.28155
Z_90 = 1.28155


def forecast_baselines(
    panel: pd.DataFrame,
    origin_date: pd.Timestamp | str,
    horizon_days: int = 28,
) -> dict[str, pd.DataFrame]:
    """Generate 1..H day forecasts for each baseline method from a single origin date."""
    origin = pd.Timestamp(origin_date).normalize()
    hist = standardize_sales_panel(panel)
    hist = hist.loc[hist["date"] <= origin].copy()
    if hist.empty:
        raise ValueError(f"No sales history available on or before {origin.date()}.")

    skus = sorted(hist["sku"].unique())
    hist_by_sku = {sku: grp.set_index("date")["sales"] for sku, grp in hist.groupby("sku", observed=True)}

    rows_by_method: dict[str, list[dict]] = {
        "naive_last": [],
        "seasonal_naive_7": [],
        "moving_avg_7": [],
        "moving_avg_28": [],
    }

    for sku in skus:
        series = hist_by_sku[sku]
        last_val = float(series.loc[origin]) if origin in series.index else float(series.iloc[-1])

        w7 = series.loc[(series.index > origin - pd.Timedelta(days=7)) & (series.index <= origin)]
        w28 = series.loc[(series.index > origin - pd.Timedelta(days=28)) & (series.index <= origin)]

        ma7 = float(w7.mean()) if not w7.empty else last_val
        ma28 = float(w28.mean()) if not w28.empty else ma7
        std28 = float(w28.std(ddof=1)) if len(w28) >= 2 else max(0.25 * ma28, 0.5)
        std7 = float(w7.std(ddof=1)) if len(w7) >= 2 else std28

        for h in range(1, horizon_days + 1):
            target_date = origin + pd.Timedelta(days=h)

            # Seasonal naive 7: most recent matching weekday <= origin
            weeks_back = (h + 6) // 7
            sn_date = target_date - pd.Timedelta(days=7 * weeks_back)
            sn_val = float(series.loc[sn_date]) if sn_date in series.index else ma28

            def _row(pred: float, spread: float) -> dict:
                p50 = max(0.0, pred)
                p10 = max(0.0, p50 + Z_10 * spread)
                p90 = max(p50, p50 + Z_90 * spread)
                return {
                    "sku": sku,
                    "origin_date": origin,
                    "target_date": target_date,
                    "horizon": h,
                    "p10": round(p10, 4),
                    "p50": round(p50, 4),
                    "p90": round(p90, 4),
                }

            rows_by_method["naive_last"].append(_row(last_val, std28))
            rows_by_method["seasonal_naive_7"].append(_row(sn_val, std28))
            rows_by_method["moving_avg_7"].append(_row(ma7, std7))
            rows_by_method["moving_avg_28"].append(_row(ma28, std28))

    return {name: pd.DataFrame(rows) for name, rows in rows_by_method.items()}
