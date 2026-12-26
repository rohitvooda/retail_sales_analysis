"""Phase 3 unit tests: reorder formula, non-negativity, rounding, and stock simulation."""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.reorder.engine import build_reorder_recommendations, compute_order_quantity
from src.reorder.simulator import SIMULATION_LABEL, compare_policies


def test_order_formula_exact_and_never_negative() -> None:
    # Example from project brief: demand=100, safety=20, on_hand=50, on_order=30 -> order=40
    raw, qty = compute_order_quantity(
        demand_over_lead_time=100, safety_stock=20, on_hand=50, on_order=30
    )
    assert raw == 40.0
    assert qty == 40

    # Overstocked -> never below zero
    raw2, qty2 = compute_order_quantity(
        demand_over_lead_time=50, safety_stock=10, on_hand=80, on_order=30
    )
    assert raw2 == 0.0
    assert qty2 == 0

    # MOQ & pack_size respected
    _, qty3 = compute_order_quantity(
        demand_over_lead_time=12, safety_stock=1, on_hand=10, on_order=0, moq=10, pack_size=6
    )
    assert qty3 == 10

    _, qty4 = compute_order_quantity(
        demand_over_lead_time=20, safety_stock=2, on_hand=10, on_order=0, moq=5, pack_size=6
    )
    assert qty4 == 12


def test_build_reorder_recommendations_urgency_and_labels() -> None:
    fc = pd.DataFrame(
        [
            {"sku": "LOW_SKU", "horizon": h, "p10": 8.0, "p50": 10.0, "p90": 14.0}
            for h in range(1, 15)
        ]
        + [
            {"sku": "OK_SKU", "horizon": h, "p10": 4.0, "p50": 5.0, "p90": 7.0}
            for h in range(1, 15)
        ]
    )
    inv = pd.DataFrame(
        [
            {"sku": "LOW_SKU", "on_hand": 10, "on_order": 0, "lead_time_days": 5, "unit_cost": 100},
            {"sku": "OK_SKU", "on_hand": 200, "on_order": 0, "lead_time_days": 5, "unit_cost": 50},
        ]
    )
    rec = build_reorder_recommendations(fc, inv, default_lead_time_days=5, service_level=0.90, is_simulated_stock=True)
    assert list(rec["sku"]) == ["LOW_SKU", "OK_SKU"]
    low = rec.iloc[0]
    ok = rec.iloc[1]
    assert low["urgency"] == "CRITICAL"
    assert low["order_qty"] > 0
    assert low["stock_source"] == "SIMULATED"
    assert ok["urgency"] == "OK"
    assert ok["order_qty"] == 0


def test_stock_simulation_labels_simulated_and_compares_policies() -> None:
    dates = pd.date_range("2026-03-01", periods=28, freq="D")
    rng = np.random.default_rng(1)
    rows = []
    for d in dates:
        sales = float(rng.poisson(12))
        rows.append({"sku": "A", "target_date": d, "sales": sales, "p10": 8.0, "p50": 12.0, "p90": 17.0})
    df = pd.DataFrame(rows)
    res = compare_policies(df, df, lead_time_days=4, initial_stock_days=5.0, service_level=0.90)
    assert res["simulated"] is True
    assert res["label"] == SIMULATION_LABEL
    assert res["ml_policy"]["simulated"] is True
    assert res["baseline_policy"]["simulated"] is True
    # Safety stock policy should generally have <= stockout units than zero-buffer baseline
    assert res["ml_policy"]["stockout_units"] <= res["baseline_policy"]["stockout_units"]
