"""Phase 3: Simulated inventory backtester comparing ML quantile policy vs baseline.

IMPORTANT: M5 contains NO real inventory/stockout records. Every metric produced by
this module is explicitly tagged `SIMULATED = True` and must be presented as simulated.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from src.reorder.engine import compute_order_quantity, service_level_multiplier

SIMULATION_LABEL = "SIMULATED STOCK (M5 and backtests do not contain actual warehouse inventory)"


def simulate_stock_policy(
    actuals_and_forecasts: pd.DataFrame,
    lead_time_days: int = 5,
    initial_stock_days: float = 7.0,
    service_level: float = 0.90,
    review_period_days: int = 1,
    policy_name: str = "ml_quantile",
) -> dict[str, Any]:
    """Run a day-by-day simulated stock loop over `target_date` per SKU.

    Required columns: sku, target_date, sales, p50, p90
    Optional column: p10
    """
    required = {"sku", "target_date", "sales", "p50", "p90"}
    missing = required - set(actuals_and_forecasts.columns)
    if missing:
        raise ValueError(f"Missing columns for simulation: {sorted(missing)}")

    df = actuals_and_forecasts.copy()
    df["target_date"] = pd.to_datetime(df["target_date"]).dt.normalize()
    df = df.sort_values(["sku", "target_date"]).reset_index(drop=True)
    mult = service_level_multiplier(service_level)

    total_demand = 0.0
    total_fulfilled = 0.0
    total_stockout_units = 0.0
    stockout_sku_days = 0
    total_sku_days = 0
    total_ordered = 0.0
    ending_on_hand = 0.0
    ending_on_order = 0.0
    avg_on_hand_accum = 0.0

    trajectory_rows: list[dict] = []

    for sku, grp in df.groupby("sku", observed=True):
        grp = grp.reset_index(drop=True)
        # Initial simulated stock based on average predicted demand (explicitly simulated)
        avg_d = max(float(grp["p50"].mean()), 0.5)
        on_hand = float(round(initial_stock_days * avg_d))
        pipeline: dict[int, float] = {}  # arrival_day_idx -> qty

        for day_idx in range(len(grp)):
            row = grp.iloc[day_idx]
            # 1. Receive scheduled deliveries arriving today
            arriving = pipeline.pop(day_idx, 0.0)
            on_hand += arriving

            # 2. Fulfill today's actual demand
            demand = max(0.0, float(row["sales"]))
            fulfilled = min(on_hand, demand)
            stockout = max(0.0, demand - on_hand)
            on_hand = max(0.0, on_hand - demand)

            total_demand += demand
            total_fulfilled += fulfilled
            total_stockout_units += stockout
            total_sku_days += 1
            if stockout > 0:
                stockout_sku_days += 1
            avg_on_hand_accum += on_hand

            # 3. Review & place order using forecasts over next `lead_time_days`
            order_placed = 0
            on_order = float(sum(pipeline.values()))
            if day_idx % max(1, review_period_days) == 0:
                lt_slice = grp.iloc[day_idx + 1 : day_idx + 1 + lead_time_days]
                if not lt_slice.empty:
                    # Scale if near end of simulation window so demand covers full lead time
                    if len(lt_slice) < lead_time_days:
                        scale_factor = lead_time_days / len(lt_slice)
                    else:
                        scale_factor = 1.0
                    demand_lt = float(lt_slice["p50"].sum()) * scale_factor
                    daily_spread = np.maximum(0.0, (lt_slice["p90"] - lt_slice["p50"]).to_numpy(dtype=float))
                    safety = float(mult * np.sqrt(np.sum(daily_spread**2) * scale_factor))
                    _, order_placed = compute_order_quantity(
                        demand_over_lead_time=demand_lt,
                        safety_stock=safety,
                        on_hand=on_hand,
                        on_order=on_order,
                    )
                    if order_placed > 0:
                        arr_idx = day_idx + lead_time_days
                        pipeline[arr_idx] = pipeline.get(arr_idx, 0.0) + order_placed
                        total_ordered += order_placed
                        on_order += order_placed

            trajectory_rows.append(
                {
                    "sku": str(sku),
                    "target_date": row["target_date"].strftime("%Y-%m-%d"),
                    "policy": policy_name,
                    "demand": round(demand, 2),
                    "fulfilled": round(fulfilled, 2),
                    "stockout_units": round(stockout, 2),
                    "on_hand_end": round(on_hand, 2),
                    "on_order_end": round(on_order, 2),
                    "order_placed": order_placed,
                    "simulated": True,
                }
            )

        ending_on_hand += on_hand
        ending_on_order += float(sum(pipeline.values()))

    fill_rate = (total_fulfilled / total_demand * 100.0) if total_demand > 0 else 100.0
    return {
        "policy": policy_name,
        "simulated": True,
        "label": SIMULATION_LABEL,
        "lead_time_days": lead_time_days,
        "initial_stock_days": initial_stock_days,
        "service_level": service_level,
        "total_demand": round(total_demand, 2),
        "total_fulfilled": round(total_fulfilled, 2),
        "stockout_units": round(total_stockout_units, 2),
        "stockout_sku_days": stockout_sku_days,
        "total_sku_days": total_sku_days,
        "fill_rate_pct": round(fill_rate, 2),
        "ending_on_hand": round(ending_on_hand, 2),
        "ending_on_order": round(ending_on_order, 2),
        "avg_daily_on_hand": round(avg_on_hand_accum / max(1, total_sku_days), 2),
        "total_ordered_units": round(total_ordered, 2),
        "trajectory": pd.DataFrame(trajectory_rows),
    }


def compare_policies(
    ml_val_df: pd.DataFrame,
    baseline_val_df: pd.DataFrame,
    lead_time_days: int = 5,
    initial_stock_days: float = 7.0,
    service_level: float = 0.90,
) -> dict[str, Any]:
    """Compare ML quantile reorder policy against baseline policy on identical simulated stock."""
    ml_res = simulate_stock_policy(
        ml_val_df,
        lead_time_days=lead_time_days,
        initial_stock_days=initial_stock_days,
        service_level=service_level,
        policy_name="ml_quantile",
    )
    # Baseline uses p50 demand with minimal safety buffer (50% service level = 0 safety stock)
    base_res = simulate_stock_policy(
        baseline_val_df,
        lead_time_days=lead_time_days,
        initial_stock_days=initial_stock_days,
        service_level=0.50,
        policy_name="baseline_seasonal_naive_no_safety",
    )
    return {
        "simulated": True,
        "label": SIMULATION_LABEL,
        "ml_policy": {k: v for k, v in ml_res.items() if k != "trajectory"},
        "baseline_policy": {k: v for k, v in base_res.items() if k != "trajectory"},
        "delta_stockout_units": round(ml_res["stockout_units"] - base_res["stockout_units"], 2),
        "delta_ending_on_hand": round(ml_res["ending_on_hand"] - base_res["ending_on_hand"], 2),
        "delta_fill_rate_pct": round(ml_res["fill_rate_pct"] - base_res["fill_rate_pct"], 2),
        "ml_trajectory": ml_res["trajectory"],
        "baseline_trajectory": base_res["trajectory"],
    }
