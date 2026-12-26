"""Phase 3: Reorder recommendation formula and urgency classification.

Core formula:
    order_qty = max(0, demand_over_lead_time + safety_stock - (on_hand + on_order))

Safety stock is derived from the upper quantile uncertainty (q90 - q50) scaled by
the requested service level (default 90%, factor 1.0).
"""

from __future__ import annotations

import math
from statistics import NormalDist

import numpy as np
import pandas as pd

_NORM = NormalDist()
_Z_90 = _NORM.inv_cdf(0.90)  # ~1.28155


def service_level_multiplier(service_level: float) -> float:
    """Scale (p90 - p50) to approximate target one-sided service level."""
    clamped = min(max(float(service_level), 0.50), 0.995)
    if clamped <= 0.50:
        return 0.0
    return max(0.0, _NORM.inv_cdf(clamped) / _Z_90)


def compute_order_quantity(
    demand_over_lead_time: float,
    safety_stock: float,
    on_hand: float,
    on_order: float,
    moq: int = 1,
    pack_size: int = 1,
) -> tuple[float, int]:
    """Return (raw_order_qty, rounded_order_qty), never below zero."""
    raw = max(
        0.0,
        float(demand_over_lead_time) + max(0.0, float(safety_stock)) - (float(on_hand) + float(on_order)),
    )
    if raw <= 0.0:
        return 0.0, 0
    qty = math.ceil(raw)
    if pack_size > 1:
        qty = int(math.ceil(qty / pack_size) * pack_size)
    if moq > 1 and qty < moq:
        qty = moq
    return round(raw, 4), int(qty)


def build_reorder_recommendations(
    forecast_df: pd.DataFrame,
    inventory_df: pd.DataFrame,
    default_lead_time_days: int = 7,
    service_level: float = 0.90,
    is_simulated_stock: bool = False,
) -> pd.DataFrame:
    """Convert per-SKU daily quantile forecasts + current stock into an 'Order Today' table.

    Expected `forecast_df` columns: sku, horizon, p10, p50, p90
    Expected `inventory_df` columns: sku, on_hand, on_order (optional: lead_time_days, moq, pack_size, unit_cost)
    """
    required_fc = {"sku", "horizon", "p10", "p50", "p90"}
    missing_fc = required_fc - set(forecast_df.columns)
    if missing_fc:
        raise ValueError(f"forecast_df missing columns: {sorted(missing_fc)}")

    if "sku" not in inventory_df.columns:
        raise ValueError("inventory_df missing column 'sku'.")

    inv = inventory_df.copy()
    inv["sku"] = inv["sku"].astype(str)
    inv_map = inv.set_index("sku").to_dict(orient="index")

    fc = forecast_df.copy()
    fc["sku"] = fc["sku"].astype(str)
    mult = service_level_multiplier(service_level)
    stock_source = "SIMULATED" if is_simulated_stock else "ACTUAL"

    rows: list[dict] = []
    for sku, grp in fc.groupby("sku", observed=True):
        grp_sorted = grp.sort_values("horizon")
        inv_row = inv_map.get(str(sku), {})
        on_hand = max(0.0, float(inv_row.get("on_hand", 0.0) or 0.0))
        on_order = max(0.0, float(inv_row.get("on_order", 0.0) or 0.0))
        lead_time = max(1, int(inv_row.get("lead_time_days", default_lead_time_days) or default_lead_time_days))
        moq = max(1, int(inv_row.get("moq", 1) or 1))
        pack_size = max(1, int(inv_row.get("pack_size", 1) or 1))
        unit_cost = inv_row.get("unit_cost")

        lt_slice = grp_sorted.loc[grp_sorted["horizon"] <= lead_time]
        if lt_slice.empty:
            lt_slice = grp_sorted.head(lead_time)

        demand_lt = float(lt_slice["p50"].sum())
        # Aggregate independent daily variance approximation for multi-day quantile spread:
        # sqrt(sum((p90_d - p50_d)^2)) avoids over-inflating buffer compared to linear sum.
        daily_spread = np.maximum(0.0, (lt_slice["p90"] - lt_slice["p50"]).to_numpy(dtype=float))
        safety_stock = float(mult * np.sqrt(np.sum(daily_spread**2)))

        raw_order, order_qty = compute_order_quantity(
            demand_over_lead_time=demand_lt,
            safety_stock=safety_stock,
            on_hand=on_hand,
            on_order=on_order,
            moq=moq,
            pack_size=pack_size,
        )

        avg_daily = max(float(grp_sorted["p50"].mean()), 1e-6)
        days_of_cover = round(on_hand / avg_daily, 1) if float(grp_sorted["p50"].mean()) > 0 else 999.0
        inv_position = on_hand + on_order

        if on_hand <= 0 and demand_lt > 0:
            urgency = "CRITICAL"
        elif days_of_cover < lead_time and order_qty > 0:
            urgency = "CRITICAL"
        elif order_qty > 0:
            urgency = "LOW"
        else:
            urgency = "OK"

        # Expected stockout day within horizon if no order arrives
        cum_demand = grp_sorted["p50"].cumsum().to_numpy(dtype=float)
        breach = np.flatnonzero(cum_demand > on_hand)
        stockout_in_days = int(grp_sorted.iloc[breach[0]]["horizon"]) if len(breach) > 0 else None

        rows.append(
            {
                "sku": str(sku),
                "urgency": urgency,
                "order_qty": order_qty,
                "raw_order_qty": raw_order,
                "demand_over_lead_time": round(demand_lt, 2),
                "safety_stock": round(safety_stock, 2),
                "on_hand": round(on_hand, 2),
                "on_order": round(on_order, 2),
                "inventory_position": round(inv_position, 2),
                "lead_time_days": lead_time,
                "service_level": round(service_level, 3),
                "days_of_cover": days_of_cover,
                "stockout_in_days": stockout_in_days,
                "estimated_order_cost": round(order_qty * float(unit_cost), 2) if unit_cost is not None else None,
                "stock_source": stock_source,
            }
        )

    out = pd.DataFrame(rows)
    urgency_rank = {"CRITICAL": 0, "LOW": 1, "OK": 2}
    out["_rank"] = out["urgency"].map(urgency_rank).fillna(3)
    out = out.sort_values(["_rank", "order_qty", "sku"], ascending=[True, False, True]).drop(columns=["_rank"])
    return out.reset_index(drop=True)
