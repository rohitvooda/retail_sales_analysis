"""Shop-scoped business services. Every function enforces `shop_id` isolation."""

from __future__ import annotations

import json
import logging
from datetime import date, timedelta
from typing import Any

import numpy as np
import pandas as pd
from fastapi import HTTPException, status
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from src.backend.billing import (
    enforce_forecast_limits,
    enforce_upload_limits,
    record_forecast_usage,
    record_upload_usage,
)
from src.backend.models import (
    DriftReport,
    ForecastResult,
    ForecastRun,
    InventorySnapshot,
    Product,
    ReorderRecommendation,
    SalesRecord,
    Shop,
    ShopAlert,
    StockBatch,
)
from src.forecasting.pipeline import train_and_evaluate
from src.monitoring.drift import evaluate_sales_drift
from src.reorder.engine import build_reorder_recommendations
from src.reorder.simulator import compare_policies

logger = logging.getLogger(__name__)


def ingest_sales_dataframe(
    db: Session,
    shop_id: int,
    df: pd.DataFrame,
    is_demo: bool = False,
) -> dict[str, Any]:
    """Upsert validated sales rows and product metadata strictly inside `shop_id`."""
    incoming_skus = set(df["sku"].astype(str).unique())
    enforce_upload_limits(db, shop_id, incoming_skus)

    # 1. Upsert products
    existing_products = {
        p.sku: p
        for p in db.scalars(select(Product).where(Product.shop_id == shop_id, Product.sku.in_(incoming_skus))).all()
    }
    sku_meta = df.groupby("sku", as_index=False).last()
    for _, row in sku_meta.iterrows():
        sku = str(row["sku"])
        cat = str(row["category"]) if pd.notna(row.get("category")) else "GENERAL"
        price = float(row["price"]) if pd.notna(row.get("price")) else None
        unit_cost = float(row["unit_cost"]) if "unit_cost" in row and pd.notna(row.get("unit_cost")) else None
        lt = int(row["lead_time_days"]) if "lead_time_days" in row and pd.notna(row.get("lead_time_days")) else None
        name = str(row["name"]) if "name" in row and pd.notna(row.get("name")) else sku

        if sku in existing_products:
            prod = existing_products[sku]
            if cat and cat != "GENERAL":
                prod.category = cat
            if price is not None:
                prod.sell_price = price
            if unit_cost is not None:
                prod.unit_cost = unit_cost
            if lt is not None and lt >= 1:
                prod.lead_time_days = lt
        else:
            db.add(
                Product(
                    shop_id=shop_id,
                    sku=sku,
                    name=name,
                    category=cat,
                    sell_price=price,
                    unit_cost=unit_cost,
                    lead_time_days=max(1, lt) if lt is not None else 7,
                )
            )

    # 2. Upsert daily sales records inside `shop_id`
    min_d = min(df["date"])
    max_d = max(df["date"])
    existing_sales = {
        (r.sku, r.date): r
        for r in db.scalars(
            select(SalesRecord).where(
                SalesRecord.shop_id == shop_id,
                SalesRecord.sku.in_(incoming_skus),
                SalesRecord.date >= min_d,
                SalesRecord.date <= max_d,
            )
        ).all()
    }

    inserted = 0
    updated = 0
    for _, row in df.iterrows():
        key = (str(row["sku"]), row["date"])
        price = float(row["price"]) if pd.notna(row.get("price")) else None
        is_ev = int(row["is_event"]) if pd.notna(row.get("is_event")) else 0
        snap = int(row["snap"]) if pd.notna(row.get("snap")) else 0
        sales_val = float(row["sales"])
        if key in existing_sales:
            rec = existing_sales[key]
            rec.sales = sales_val
            if price is not None:
                rec.price = price
            rec.is_event = is_ev
            rec.snap = snap
            rec.is_demo = is_demo
            updated += 1
        else:
            db.add(
                SalesRecord(
                    shop_id=shop_id,
                    sku=key[0],
                    date=key[1],
                    sales=sales_val,
                    price=price,
                    is_event=is_ev,
                    snap=snap,
                    is_demo=is_demo,
                )
            )
            inserted += 1

    db.flush()
    record_upload_usage(db, shop_id)
    db.commit()
    return {
        "inserted": inserted,
        "updated": updated,
        "unique_skus": len(incoming_skus),
        "is_demo": is_demo,
    }


def ingest_inventory_dataframe(
    db: Session,
    shop_id: int,
    df: pd.DataFrame,
    is_simulated: bool = False,
) -> dict[str, Any]:
    """Upsert current stock snapshot strictly inside `shop_id`."""
    incoming_skus = set(df["sku"].astype(str).unique())
    existing_inv = {
        inv.sku: inv
        for inv in db.scalars(
            select(InventorySnapshot).where(
                InventorySnapshot.shop_id == shop_id,
                InventorySnapshot.sku.in_(incoming_skus),
            )
        ).all()
    }
    existing_prods = {
        p.sku: p
        for p in db.scalars(
            select(Product).where(Product.shop_id == shop_id, Product.sku.in_(incoming_skus))
        ).all()
    }
    today = date.today()
    upserted = 0

    for _, row in df.iterrows():
        sku = str(row["sku"])
        on_hand = float(row["on_hand"])
        on_order = float(row["on_order"]) if pd.notna(row.get("on_order")) else 0.0
        if sku in existing_inv:
            inv = existing_inv[sku]
            inv.on_hand = on_hand
            inv.on_order = on_order
            inv.as_of_date = today
            inv.is_simulated = is_simulated
        else:
            db.add(
                InventorySnapshot(
                    shop_id=shop_id,
                    sku=sku,
                    as_of_date=today,
                    on_hand=on_hand,
                    on_order=on_order,
                    is_simulated=is_simulated,
                )
            )
        if sku not in existing_prods:
            prod = Product(shop_id=shop_id, sku=sku, name=sku)
            db.add(prod)
            existing_prods[sku] = prod
        else:
            prod = existing_prods[sku]
        if pd.notna(row.get("lead_time_days")):
            prod.lead_time_days = max(1, int(row["lead_time_days"]))
        if pd.notna(row.get("moq")):
            prod.moq = max(1, int(row["moq"]))
        if pd.notna(row.get("pack_size")):
            prod.pack_size = max(1, int(row["pack_size"]))
        if pd.notna(row.get("unit_cost")):
            prod.unit_cost = max(0.0, float(row["unit_cost"]))
        upserted += 1

    db.commit()
    return {"upserted": upserted, "is_simulated": is_simulated}


def load_synthetic_demo_data(db: Session, shop_id: int, days: int = 120, n_skus: int = 8) -> dict[str, Any]:
    """Generate a clearly labeled SYNTHETIC demo store dataset for UX testing (NOT M5)."""
    rng = np.random.default_rng(42 + shop_id)
    end_d = date.today() - timedelta(days=1)
    dates = [end_d - timedelta(days=i) for i in range(days - 1, -1, -1)]

    catalog = [
        ("RICE-5KG", "Basmati Rice 5kg", "GROCERY", 420.0, 340.0, 5, 10.0),
        ("OIL-1L", "Sunflower Oil 1L", "GROCERY", 165.0, 132.0, 4, 14.0),
        ("MILK-1L", "Toned Milk 1L", "DAIRY", 58.0, 48.0, 2, 22.0),
        ("BREAD-400G", "Whole Wheat Bread", "BAKERY", 45.0, 34.0, 2, 16.0),
        ("TEA-250G", "Assam Tea 250g", "BEVERAGES", 140.0, 105.0, 6, 8.0),
        ("SOAP-100G", "Bath Soap Pack", "PERSONAL_CARE", 42.0, 30.0, 7, 12.0),
        ("PARA-500", "Paracetamol 500mg Strip", "PHARMACY", 22.0, 14.0, 3, 18.0),
        ("SUGAR-1KG", "White Sugar 1kg", "GROCERY", 48.0, 40.0, 5, 15.0),
    ][: max(1, min(n_skus, 8))]

    sales_rows: list[dict] = []
    inv_rows: list[dict] = []
    for idx, (sku, name, cat, price, cost, lt, base_demand) in enumerate(catalog):
        for d_idx, d in enumerate(dates):
            dow = d.weekday()
            weekend_boost = 1.25 if dow >= 5 else 1.0
            # Occasional local festival/promo spike
            is_event = 1 if (d_idx % 30 in (27, 28)) else 0
            event_boost = 1.45 if is_event else 1.0
            seasonal = 1.0 + 0.12 * np.sin(2.0 * np.pi * d_idx / 28.0 + idx)
            lam = max(0.5, base_demand * weekend_boost * event_boost * seasonal)
            qty = float(rng.poisson(lam))
            sales_rows.append(
                {
                    "sku": sku,
                    "name": name,
                    "date": d,
                    "sales": qty,
                    "price": price,
                    "unit_cost": cost,
                    "category": cat,
                    "is_event": is_event,
                    "snap": 0,
                    "lead_time_days": lt,
                }
            )
        # Mix of urgent, low, and healthy simulated stock levels so reorder table is illustrative
        stock_factor = [1.5, 3.0, 0.5, 10.0, 2.0, 12.0, 1.0, 4.0][idx % 8]
        inv_rows.append(
            {
                "sku": sku,
                "on_hand": round(base_demand * stock_factor),
                "on_order": round(base_demand * 1.5) if idx % 3 == 0 else 0.0,
                "lead_time_days": lt,
                "moq": 5,
                "pack_size": 1,
                "unit_cost": cost,
            }
        )

    sales_res = ingest_sales_dataframe(db, shop_id, pd.DataFrame(sales_rows), is_demo=True)
    inv_res = ingest_inventory_dataframe(db, shop_id, pd.DataFrame(inv_rows), is_simulated=True)

    # Assign realistic supplier names & sample expiry batches for the demo store
    supplier_map = {
        "RICE-5KG": ("Sri Balaji Grains", "919876543210"),
        "OIL-1L": ("Sri Balaji Grains", "919876543210"),
        "SUGAR-1KG": ("Sri Balaji Grains", "919876543210"),
        "MILK-1L": ("Heritage Dairy Dist.", "919811223344"),
        "BREAD-400G": ("Heritage Dairy Dist.", "919811223344"),
        "TEA-250G": ("Metro FMCG Traders", "919900112233"),
        "SOAP-100G": ("Metro FMCG Traders", "919900112233"),
        "PARA-500": ("MedCare Pharma Supply", "919844556677"),
    }
    for sku, (sname, sphone) in supplier_map.items():
        prod = db.scalar(select(Product).where(Product.shop_id == shop_id, Product.sku == sku))
        if prod is not None:
            prod.supplier_name = sname
            prod.supplier_phone = sphone

    existing_batches = db.scalar(select(func.count(StockBatch.id)).where(StockBatch.shop_id == shop_id)) or 0
    if existing_batches == 0:
        db.add_all(
            [
                StockBatch(
                    shop_id=shop_id,
                    sku="PARA-500",
                    batch_code="MED-26A",
                    quantity=24,
                    expiry_date=date.today() + timedelta(days=18),
                    notes="Front shelf — discount soon",
                ),
                StockBatch(
                    shop_id=shop_id,
                    sku="BREAD-400G",
                    batch_code="BAK-12",
                    quantity=15,
                    expiry_date=date.today() + timedelta(days=3),
                    notes="Clearance today",
                ),
                StockBatch(
                    shop_id=shop_id,
                    sku="MILK-1L",
                    batch_code="DAI-09",
                    quantity=12,
                    expiry_date=date.today() + timedelta(days=2),
                    notes="Priority sale",
                ),
                StockBatch(
                    shop_id=shop_id,
                    sku="RICE-5KG",
                    batch_code="GRN-88",
                    quantity=25,
                    expiry_date=date.today() + timedelta(days=180),
                    notes="Store room",
                ),
            ]
        )
    db.commit()
    return {
        "label": "SYNTHETIC DEMO DATA (not Kaggle M5, not real customer sales)",
        "sales": sales_res,
        "inventory": inv_res,
    }


def _load_shop_sales_df(db: Session, shop_id: int) -> tuple[pd.DataFrame, bool]:
    rows = db.execute(
        select(
            SalesRecord.sku,
            SalesRecord.date,
            SalesRecord.sales,
            SalesRecord.price,
            SalesRecord.is_event,
            SalesRecord.snap,
            SalesRecord.is_demo,
            Product.category,
        )
        .outerjoin(
            Product,
            (Product.shop_id == SalesRecord.shop_id) & (Product.sku == SalesRecord.sku),
        )
        .where(SalesRecord.shop_id == shop_id)
    ).all()
    if not rows:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No sales data found for this shop. Upload a CSV or load synthetic demo data first.",
        )
    df = pd.DataFrame(
        rows,
        columns=["sku", "date", "sales", "price", "is_event", "snap", "is_demo", "category"],
    )
    df["category"] = df["category"].fillna("GENERAL")
    is_demo = bool(df["is_demo"].any())
    return df, is_demo


def _load_shop_inventory_df(db: Session, shop_id: int, default_lead_time: int) -> tuple[pd.DataFrame, bool]:
    rows = db.execute(
        select(
            Product.sku,
            Product.lead_time_days,
            Product.moq,
            Product.pack_size,
            Product.unit_cost,
            InventorySnapshot.on_hand,
            InventorySnapshot.on_order,
            InventorySnapshot.is_simulated,
        )
        .outerjoin(
            InventorySnapshot,
            (InventorySnapshot.shop_id == Product.shop_id) & (InventorySnapshot.sku == Product.sku),
        )
        .where(Product.shop_id == shop_id)
    ).all()
    data = []
    any_sim = False
    for r in rows:
        has_inv = r.on_hand is not None
        if r.is_simulated or not has_inv:
            any_sim = True
        data.append(
            {
                "sku": r.sku,
                "on_hand": float(r.on_hand) if has_inv else 0.0,
                "on_order": float(r.on_order) if r.on_order is not None else 0.0,
                "lead_time_days": int(r.lead_time_days or default_lead_time),
                "moq": int(r.moq or 1),
                "pack_size": int(r.pack_size or 1),
                "unit_cost": float(r.unit_cost) if r.unit_cost is not None else None,
            }
        )
    return pd.DataFrame(data), any_sim


def run_shop_forecast_pipeline(
    db: Session,
    shop_id: int,
    horizon_days: int = 28,
    service_level: float | None = None,
    lead_time_days: int | None = None,
    engine: str = "auto",
) -> dict[str, Any]:
    """Run forecast + reorder + simulated backtest + drift report strictly for `shop_id`."""
    enforce_forecast_limits(db, shop_id)
    shop = db.get(Shop, shop_id)
    if shop is None:
        raise HTTPException(status_code=404, detail="Shop not found.")

    eff_lt = max(1, int(lead_time_days or shop.default_lead_time_days))
    eff_sl = float(service_level if service_level is not None else shop.default_service_level)
    sales_df, is_demo = _load_shop_sales_df(db, shop_id)
    inv_df, is_sim_stock = _load_shop_inventory_df(db, shop_id, eff_lt)

    n_dates = sales_df["date"].nunique()
    eff_horizon = min(max(7, horizon_days), max(7, n_dates - 7))
    if n_dates < 14:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Need at least 14 distinct days of sales history to forecast; found {n_dates}.",
        )

    # Compact settings keep API response snappy for typical shops
    ml_out = train_and_evaluate(
        panel_df=sales_df,
        horizon_days=eff_horizon,
        max_origins=min(12, max(2, (n_dates - eff_horizon) // 7)),
        origin_step_days=7,
        engine=engine,
        model_params={"n_estimators": 100} if engine in ("auto", "lightgbm") else {"max_iter": 100},
    )
    report = ml_out["report"]
    future_df = ml_out["future_predictions"]

    # Phase 3: Reorder recommendations
    reorder_df = build_reorder_recommendations(
        forecast_df=future_df,
        inventory_df=inv_df,
        default_lead_time_days=eff_lt,
        service_level=eff_sl,
        is_simulated_stock=is_sim_stock,
    )

    # Phase 3: Simulated stock backtest comparison (ML vs baseline)
    sim_summary = compare_policies(
        ml_val_df=ml_out["val_predictions"],
        baseline_val_df=ml_out["val_baseline_predictions"],
        lead_time_days=min(eff_lt, max(1, eff_horizon - 1)),
        initial_stock_days=7.0,
        service_level=eff_sl,
    )
    sim_json_safe = {
        k: v for k, v in sim_summary.items() if k not in ("ml_trajectory", "baseline_trajectory")
    }

    # Phase 8: Drift report
    drift = evaluate_sales_drift(sales_df, recent_days=min(28, max(7, n_dates // 3)), min_reference_days=min(28, max(7, n_dates // 3)))

    # Persist run + forecasts + reorder + drift scoped to shop_id
    run = ForecastRun(
        shop_id=shop_id,
        status="completed",
        engine=report["engine"],
        model_name=report["ml_model_name"],
        horizon_days=eff_horizon,
        val_start_date=report["val_start_date"],
        val_end_date=report["val_end_date"],
        forecast_origin_date=report["forecast_origin_date"],
        metrics_json=json.dumps(report["metrics"]),
        simulation_json=json.dumps(sim_json_safe),
        is_demo=is_demo,
    )
    db.add(run)
    db.flush()

    fc_objs = [
        ForecastResult(
            shop_id=shop_id,
            run_id=run.id,
            sku=str(r["sku"]),
            target_date=pd.Timestamp(r["target_date"]).date(),
            horizon=int(r["horizon"]),
            p10=float(r["p10"]),
            p50=float(r["p50"]),
            p90=float(r["p90"]),
        )
        for _, r in future_df.iterrows()
    ]
    db.bulk_save_objects(fc_objs)

    reorder_objs = [
        ReorderRecommendation(
            shop_id=shop_id,
            run_id=run.id,
            sku=str(r["sku"]),
            urgency=str(r["urgency"]),
            order_qty=int(r["order_qty"]),
            raw_order_qty=float(r["raw_order_qty"]),
            demand_over_lead_time=float(r["demand_over_lead_time"]),
            safety_stock=float(r["safety_stock"]),
            on_hand=float(r["on_hand"]),
            on_order=float(r["on_order"]),
            inventory_position=float(r["inventory_position"]),
            lead_time_days=int(r["lead_time_days"]),
            service_level=float(r["service_level"]),
            days_of_cover=float(r["days_of_cover"]),
            stockout_in_days=int(r["stockout_in_days"]) if pd.notna(r["stockout_in_days"]) else None,
            estimated_order_cost=(
                float(r["estimated_order_cost"]) if pd.notna(r["estimated_order_cost"]) else None
            ),
            stock_source=str(r["stock_source"]),
        )
        for _, r in reorder_df.iterrows()
    ]
    db.bulk_save_objects(reorder_objs)

    drift_obj = DriftReport(
        shop_id=shop_id,
        run_id=run.id,
        status=drift["status"],
        psi_score=float(drift["psi_score"]),
        mean_shift_pct=float(drift["mean_shift_pct"]),
        zero_rate_shift_pct=float(drift["zero_rate_shift_pct"]),
        reference_window=drift["reference_window"],
        current_window=drift["current_window"],
        details_json=json.dumps(drift["details"]),
    )
    db.add(drift_obj)
    record_forecast_usage(db, shop_id)
    db.commit()
    db.refresh(run)

    return {
        "run_id": run.id,
        "engine": run.engine,
        "model_name": run.model_name,
        "horizon_days": run.horizon_days,
        "val_start_date": run.val_start_date,
        "val_end_date": run.val_end_date,
        "forecast_origin_date": run.forecast_origin_date,
        "is_demo": run.is_demo,
        "metrics": report["metrics"],
        "simulation": sim_json_safe,
        "drift": drift,
        "reorder_count": len(reorder_objs),
        "urgent_count": int((reorder_df["urgency"] == "CRITICAL").sum()),
    }


def get_shop_overview(db: Session, shop_id: int) -> dict[str, Any]:
    sku_count = db.scalar(select(func.count(Product.id)).where(Product.shop_id == shop_id)) or 0
    sales_rows = db.scalar(select(func.count(SalesRecord.id)).where(SalesRecord.shop_id == shop_id)) or 0
    min_d = db.scalar(select(func.min(SalesRecord.date)).where(SalesRecord.shop_id == shop_id))
    max_d = db.scalar(select(func.max(SalesRecord.date)).where(SalesRecord.shop_id == shop_id))
    inv_count = db.scalar(
        select(func.count(InventorySnapshot.id)).where(InventorySnapshot.shop_id == shop_id)
    ) or 0
    latest_run = db.scalar(
        select(ForecastRun)
        .where(ForecastRun.shop_id == shop_id)
        .order_by(ForecastRun.created_at.desc(), ForecastRun.id.desc())
        .limit(1)
    )
    return {
        "sku_count": int(sku_count),
        "sales_rows": int(sales_rows),
        "date_min": str(min_d) if min_d else None,
        "date_max": str(max_d) if max_d else None,
        "inventory_count": int(inv_count),
        "latest_run_id": latest_run.id if latest_run else None,
        "latest_run_at": latest_run.created_at.isoformat() if latest_run else None,
        "latest_is_demo": latest_run.is_demo if latest_run else False,
    }


def delete_shop_data(db: Session, shop_id: int) -> dict[str, int]:
    """Delete all uploaded sales/inventory/forecast data for THIS shop only."""
    r_fc = db.execute(delete(ForecastResult).where(ForecastResult.shop_id == shop_id)).rowcount
    r_ro = db.execute(
        delete(ReorderRecommendation).where(ReorderRecommendation.shop_id == shop_id)
    ).rowcount
    r_dr = db.execute(delete(DriftReport).where(DriftReport.shop_id == shop_id)).rowcount
    r_runs = db.execute(delete(ForecastRun).where(ForecastRun.shop_id == shop_id)).rowcount
    r_sales = db.execute(delete(SalesRecord).where(SalesRecord.shop_id == shop_id)).rowcount
    r_inv = db.execute(delete(InventorySnapshot).where(InventorySnapshot.shop_id == shop_id)).rowcount
    r_prod = db.execute(delete(Product).where(Product.shop_id == shop_id)).rowcount
    db.execute(delete(StockBatch).where(StockBatch.shop_id == shop_id))
    db.execute(delete(ShopAlert).where(ShopAlert.shop_id == shop_id))
    db.commit()
    return {
        "deleted_products": int(r_prod or 0),
        "deleted_sales": int(r_sales or 0),
        "deleted_inventory": int(r_inv or 0),
        "deleted_runs": int(r_runs or 0),
        "deleted_forecasts": int(r_fc or 0),
        "deleted_reorders": int(r_ro or 0),
        "deleted_drift_reports": int(r_dr or 0),
    }
