"""Real-time shop services: live stock adjust, POS sync, alerts, supplier POs, expiry & budget plans."""

from __future__ import annotations

import hashlib
import secrets
import urllib.parse
from datetime import date, timedelta
from typing import Any

from fastapi import HTTPException
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from src.backend.cache import invalidate_shop_cache
from src.backend.models import (
    ForecastRun,
    InventorySnapshot,
    Product,
    ReorderRecommendation,
    SalesRecord,
    Shop,
    ShopAlert,
    StockBatch,
)
from src.backend.realtime import realtime_hub
from src.backend.signals import get_upcoming_festivals, get_weather_guidance
from src.reorder.engine import compute_order_quantity


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_alert(
    db: Session,
    shop_id: int,
    alert_type: str,
    severity: str,
    title: str,
    message: str,
    sku: str | None = None,
) -> ShopAlert:
    alert = ShopAlert(
        shop_id=shop_id,
        sku=sku,
        alert_type=alert_type,
        severity=severity,
        title=title,
        message=message,
        is_read=False,
    )
    db.add(alert)
    db.flush()
    realtime_hub.emit_sync(
        shop_id,
        "alert.created",
        {"id": alert.id, "type": alert_type, "severity": severity, "title": title, "sku": sku},
    )
    return alert


def _recalc_latest_reorder_for_sku(
    db: Session,
    shop_id: int,
    sku: str,
    on_hand: float,
    on_order: float,
) -> ReorderRecommendation | None:
    latest_run = db.scalar(
        select(ForecastRun)
        .where(ForecastRun.shop_id == shop_id)
        .order_by(ForecastRun.created_at.desc(), ForecastRun.id.desc())
        .limit(1)
    )
    if latest_run is None:
        return None
    rec = db.scalar(
        select(ReorderRecommendation).where(
            ReorderRecommendation.shop_id == shop_id,
            ReorderRecommendation.run_id == latest_run.id,
            ReorderRecommendation.sku == sku,
        )
    )
    if rec is None:
        return None

    prev_urgency = rec.urgency
    prod = db.scalar(select(Product).where(Product.shop_id == shop_id, Product.sku == sku))
    moq = prod.moq if prod else 1
    pack_size = prod.pack_size if prod else 1
    unit_cost = prod.unit_cost if prod else None

    raw_order, order_qty = compute_order_quantity(
        demand_over_lead_time=rec.demand_over_lead_time,
        safety_stock=rec.safety_stock,
        on_hand=on_hand,
        on_order=on_order,
        moq=moq,
        pack_size=pack_size,
    )
    avg_daily = max(rec.demand_over_lead_time / max(1, rec.lead_time_days), 1e-6)
    days_of_cover = round(on_hand / avg_daily, 1) if rec.demand_over_lead_time > 0 else 999.0

    if on_hand <= 0 and rec.demand_over_lead_time > 0:
        urgency = "CRITICAL"
    elif days_of_cover < rec.lead_time_days and order_qty > 0:
        urgency = "CRITICAL"
    elif order_qty > 0:
        urgency = "LOW"
    else:
        urgency = "OK"

    rec.on_hand = round(on_hand, 2)
    rec.on_order = round(on_order, 2)
    rec.inventory_position = round(on_hand + on_order, 2)
    rec.raw_order_qty = raw_order
    rec.order_qty = order_qty
    rec.days_of_cover = days_of_cover
    rec.stockout_in_days = max(0, int(round(days_of_cover))) if days_of_cover < 28 else None
    rec.urgency = urgency
    rec.stock_source = "ACTUAL"
    if unit_cost is not None:
        rec.estimated_order_cost = round(order_qty * float(unit_cost), 2)

    if urgency == "CRITICAL" and prev_urgency != "CRITICAL":
        name = prod.name if prod and prod.name else sku
        create_alert(
            db,
            shop_id=shop_id,
            alert_type="low_stock",
            severity="high",
            title=f"Low stock: {name}",
            message=f"Only {on_hand:.0f} left in shop (~{days_of_cover} days). Suggested order: {order_qty} units.",
            sku=sku,
        )
    return rec


def adjust_inventory_live(
    db: Session,
    shop_id: int,
    sku: str,
    delta: float | None = None,
    on_hand: float | None = None,
    on_order: float | None = None,
) -> dict[str, Any]:
    inv = db.scalar(
        select(InventorySnapshot).where(InventorySnapshot.shop_id == shop_id, InventorySnapshot.sku == sku)
    )
    if inv is None:
        inv = InventorySnapshot(
            shop_id=shop_id,
            sku=sku,
            as_of_date=date.today(),
            on_hand=0.0,
            on_order=0.0,
            is_simulated=False,
        )
        db.add(inv)
        db.flush()

    if on_hand is not None:
        inv.on_hand = max(0.0, float(on_hand))
    elif delta is not None:
        inv.on_hand = max(0.0, float(inv.on_hand) + float(delta))
    if on_order is not None:
        inv.on_order = max(0.0, float(on_order))
    inv.as_of_date = date.today()
    inv.is_simulated = False

    rec = _recalc_latest_reorder_for_sku(db, shop_id, sku, inv.on_hand, inv.on_order)
    db.commit()
    invalidate_shop_cache(shop_id)

    payload = {
        "sku": sku,
        "on_hand": round(inv.on_hand, 2),
        "on_order": round(inv.on_order, 2),
        "order_qty": rec.order_qty if rec else None,
        "urgency": rec.urgency if rec else None,
        "days_of_cover": rec.days_of_cover if rec else None,
        "estimated_order_cost": rec.estimated_order_cost if rec else None,
    }
    realtime_hub.emit_sync(shop_id, "inventory.updated", payload)
    return payload


def rotate_pos_webhook_token(db: Session, shop_id: int) -> str:
    shop = db.get(Shop, shop_id)
    if shop is None:
        raise HTTPException(status_code=404, detail="Shop not found.")
    token = f"ss_sync_{secrets.token_urlsafe(24)}"
    shop.pos_token_hash = _hash_token(token)
    db.commit()
    return token


def find_shop_by_pos_token(db: Session, token: str) -> Shop | None:
    if not token:
        return None
    digest = _hash_token(token.strip())
    return db.scalar(select(Shop).where(Shop.pos_token_hash == digest))


def record_pos_sale_event(
    db: Session,
    shop_id: int,
    sku: str,
    qty: float,
    price: float | None = None,
    sale_date: date | None = None,
) -> dict[str, Any]:
    if qty <= 0:
        raise HTTPException(status_code=400, detail="Sale quantity must be greater than zero.")
    d = sale_date or date.today()
    sku_clean = sku.strip()

    prod = db.scalar(select(Product).where(Product.shop_id == shop_id, Product.sku == sku_clean))
    if prod is None:
        prod = Product(shop_id=shop_id, sku=sku_clean, name=sku_clean, sell_price=price)
        db.add(prod)
        db.flush()
    elif price is not None:
        prod.sell_price = price

    rec = db.scalar(
        select(SalesRecord).where(
            SalesRecord.shop_id == shop_id,
            SalesRecord.sku == sku_clean,
            SalesRecord.date == d,
        )
    )
    if rec is None:
        db.add(
            SalesRecord(
                shop_id=shop_id,
                sku=sku_clean,
                date=d,
                sales=float(qty),
                price=price if price is not None else prod.sell_price,
                is_event=0,
                snap=0,
                is_demo=False,
            )
        )
    else:
        rec.sales = float(rec.sales) + float(qty)
        if price is not None:
            rec.price = float(price)

    inv = db.scalar(
        select(InventorySnapshot).where(InventorySnapshot.shop_id == shop_id, InventorySnapshot.sku == sku_clean)
    )
    if inv is not None:
        inv.on_hand = max(0.0, float(inv.on_hand) - float(qty))
        inv.as_of_date = d
        inv.is_simulated = False
        updated_ro = _recalc_latest_reorder_for_sku(db, shop_id, sku_clean, inv.on_hand, inv.on_order)
        new_on_hand = round(inv.on_hand, 2)
    else:
        updated_ro = None
        new_on_hand = None

    db.commit()
    invalidate_shop_cache(shop_id)
    payload = {
        "sku": sku_clean,
        "date": str(d),
        "qty_added": float(qty),
        "on_hand": new_on_hand,
        "order_qty": updated_ro.order_qty if updated_ro else None,
        "urgency": updated_ro.urgency if updated_ro else None,
    }
    realtime_hub.emit_sync(shop_id, "pos.sale", payload)
    return payload


def build_supplier_purchase_orders(db: Session, shop_id: int) -> dict[str, Any]:
    shop = db.get(Shop, shop_id)
    latest_run = db.scalar(
        select(ForecastRun)
        .where(ForecastRun.shop_id == shop_id)
        .order_by(ForecastRun.created_at.desc(), ForecastRun.id.desc())
        .limit(1)
    )
    if latest_run is None:
        return {"suppliers": [], "total_units": 0, "total_cost": 0.0}

    rows = db.execute(
        select(ReorderRecommendation, Product)
        .outerjoin(
            Product,
            (Product.shop_id == ReorderRecommendation.shop_id)
            & (Product.sku == ReorderRecommendation.sku),
        )
        .where(
            ReorderRecommendation.shop_id == shop_id,
            ReorderRecommendation.run_id == latest_run.id,
            ReorderRecommendation.order_qty > 0,
        )
    ).all()

    grouped: dict[str, dict[str, Any]] = {}
    grand_units = 0
    grand_cost = 0.0
    for ro, prod in rows:
        sup_name = (prod.supplier_name if prod and prod.supplier_name else "General Supplier").strip()
        sup_phone = prod.supplier_phone if prod else None
        item_name = (prod.name if prod and prod.name else ro.sku).strip()
        cost = float(ro.estimated_order_cost or 0.0)
        grand_units += int(ro.order_qty)
        grand_cost += cost

        entry = grouped.setdefault(
            sup_name,
            {
                "supplier_name": sup_name,
                "supplier_phone": sup_phone,
                "items": [],
                "total_units": 0,
                "total_cost": 0.0,
            },
        )
        entry["items"].append(
            {
                "sku": ro.sku,
                "product_name": item_name,
                "order_qty": int(ro.order_qty),
                "estimated_cost": round(cost, 2),
                "urgency": ro.urgency,
            }
        )
        entry["total_units"] += int(ro.order_qty)
        entry["total_cost"] += cost

    shop_title = shop.name if shop else "Our Shop"
    suppliers = []
    for entry in sorted(grouped.values(), key=lambda x: x["total_cost"], reverse=True):
        entry["total_cost"] = round(entry["total_cost"], 2)
        lines = [f"Hello {entry['supplier_name']}, please send the following order for {shop_title}:"]
        for it in entry["items"]:
            lines.append(f"- {it['product_name']}: {it['order_qty']} units")
        lines.append(f"Total: {entry['total_units']} units")
        lines.append("Please confirm delivery date. Thank you!")
        msg = "\n".join(lines)
        entry["whatsapp_message"] = msg
        phone_digits = "".join(ch for ch in (entry["supplier_phone"] or "") if ch.isdigit())
        encoded = urllib.parse.quote(msg)
        entry["whatsapp_url"] = f"https://wa.me/{phone_digits}?text={encoded}" if phone_digits else f"https://wa.me/?text={encoded}"
        suppliers.append(entry)

    return {
        "suppliers": suppliers,
        "total_units": grand_units,
        "total_cost": round(grand_cost, 2),
    }


def build_budget_order_plan(db: Session, shop_id: int, budget_inr: float | None = None) -> dict[str, Any]:
    shop = db.get(Shop, shop_id)
    eff_budget = budget_inr if budget_inr is not None else (shop.weekly_budget_inr if shop else None)
    latest_run = db.scalar(
        select(ForecastRun)
        .where(ForecastRun.shop_id == shop_id)
        .order_by(ForecastRun.created_at.desc(), ForecastRun.id.desc())
        .limit(1)
    )
    if latest_run is None:
        return {"budget_inr": eff_budget, "buy_now": [], "defer": [], "spent_inr": 0.0, "remaining_inr": eff_budget}

    rows = db.execute(
        select(ReorderRecommendation, Product)
        .outerjoin(
            Product,
            (Product.shop_id == ReorderRecommendation.shop_id)
            & (Product.sku == ReorderRecommendation.sku),
        )
        .where(
            ReorderRecommendation.shop_id == shop_id,
            ReorderRecommendation.run_id == latest_run.id,
            ReorderRecommendation.order_qty > 0,
        )
    ).all()

    urgency_rank = {"CRITICAL": 0, "LOW": 1, "OK": 2}
    scored = []
    for ro, prod in rows:
        cost = float(ro.estimated_order_cost or 0.0)
        scored.append((urgency_rank.get(ro.urgency, 3), ro.days_of_cover, -ro.order_qty, ro, prod, cost))
    scored.sort(key=lambda t: (t[0], t[1], t[2]))

    buy_now: list[dict[str, Any]] = []
    defer: list[dict[str, Any]] = []
    spent = 0.0
    for _, _, _, ro, prod, cost in scored:
        item = {
            "sku": ro.sku,
            "product_name": (prod.name if prod and prod.name else ro.sku),
            "urgency": ro.urgency,
            "order_qty": int(ro.order_qty),
            "days_of_cover": ro.days_of_cover,
            "estimated_cost": round(cost, 2),
        }
        if eff_budget is None or spent + cost <= eff_budget:
            buy_now.append(item)
            spent += cost
        else:
            defer.append(item)

    return {
        "budget_inr": round(float(eff_budget), 2) if eff_budget is not None else None,
        "spent_inr": round(spent, 2),
        "remaining_inr": round(max(0.0, float(eff_budget) - spent), 2) if eff_budget is not None else None,
        "buy_now": buy_now,
        "defer": defer,
    }


def list_stock_batches(db: Session, shop_id: int) -> list[dict[str, Any]]:
    today = date.today()
    batches = db.scalars(
        select(StockBatch)
        .where(StockBatch.shop_id == shop_id)
        .order_by(StockBatch.expiry_date.asc())
    ).all()
    out = []
    for b in batches:
        days_left = (b.expiry_date - today).days
        status = "expired" if days_left < 0 else ("expiring_soon" if days_left <= 30 else "fresh")
        out.append(
            {
                "id": b.id,
                "sku": b.sku,
                "batch_code": b.batch_code,
                "quantity": b.quantity,
                "expiry_date": str(b.expiry_date),
                "days_to_expiry": days_left,
                "status": status,
                "notes": b.notes,
            }
        )
    return out


def add_stock_batch(
    db: Session,
    shop_id: int,
    sku: str,
    batch_code: str,
    quantity: float,
    expiry_date: date,
    notes: str | None = None,
) -> dict[str, Any]:
    if quantity <= 0:
        raise HTTPException(status_code=400, detail="Batch quantity must be positive.")
    batch = StockBatch(
        shop_id=shop_id,
        sku=sku.strip(),
        batch_code=batch_code.strip() or "BATCH-1",
        quantity=float(quantity),
        expiry_date=expiry_date,
        notes=notes.strip() if notes else None,
    )
    db.add(batch)
    days_left = (expiry_date - date.today()).days
    if days_left <= 30:
        label = "Expired" if days_left < 0 else f"Expiring in {days_left} days"
        create_alert(
            db,
            shop_id=shop_id,
            alert_type="expiry",
            severity="high" if days_left <= 14 else "medium",
            title=f"{label}: {sku.strip()} ({batch.batch_code})",
            message=f"{quantity:.0f} units expire on {expiry_date}. Consider offering a discount before ordering more.",
            sku=sku.strip(),
        )
    db.commit()
    db.refresh(batch)
    return {
        "id": batch.id,
        "sku": batch.sku,
        "batch_code": batch.batch_code,
        "quantity": batch.quantity,
        "expiry_date": str(batch.expiry_date),
        "days_to_expiry": days_left,
    }


def delete_stock_batch(db: Session, shop_id: int, batch_id: int) -> dict[str, int]:
    res = db.execute(
        delete(StockBatch).where(StockBatch.shop_id == shop_id, StockBatch.id == batch_id)
    )
    db.commit()
    if not res.rowcount:
        raise HTTPException(status_code=404, detail="Batch not found.")
    return {"deleted": int(res.rowcount)}


def get_live_store_pulse(db: Session, shop_id: int) -> dict[str, Any]:
    shop = db.get(Shop, shop_id)
    latest_date = db.scalar(
        select(func.max(SalesRecord.date)).where(SalesRecord.shop_id == shop_id)
    )
    festivals = get_upcoming_festivals(within_days=30)
    weather = get_weather_guidance(shop.weather_condition if shop else "normal")

    if latest_date is None:
        return {
            "has_data": False,
            "pace_pct": 0.0,
            "pace_label": "Add data to see live pace",
            "latest_date": None,
            "latest_units": 0.0,
            "usual_units": 0.0,
            "upcoming_festivals": festivals,
            "weather": weather,
        }

    latest_units = float(
        db.scalar(
            select(func.sum(SalesRecord.sales)).where(
                SalesRecord.shop_id == shop_id,
                SalesRecord.date == latest_date,
            )
        )
        or 0.0
    )

    same_dow_dates = [latest_date - timedelta(days=7 * k) for k in range(1, 5)]
    hist_totals = []
    for d in same_dow_dates:
        tot = db.scalar(
            select(func.sum(SalesRecord.sales)).where(
                SalesRecord.shop_id == shop_id,
                SalesRecord.date == d,
            )
        )
        if tot is not None:
            hist_totals.append(float(tot))

    usual_units = sum(hist_totals) / len(hist_totals) if hist_totals else latest_units
    pace_pct = ((latest_units - usual_units) / usual_units * 100.0) if usual_units > 0 else 0.0
    is_today = latest_date == date.today()
    day_ref = "Today" if is_today else f"Latest day ({latest_date.strftime('%b %d')})"
    if pace_pct >= 8:
        pace_label = f"{day_ref} is running {pace_pct:.0f}% busier than a typical {latest_date.strftime('%A')}"
    elif pace_pct <= -8:
        pace_label = f"{day_ref} is {abs(pace_pct):.0f}% quieter than a typical {latest_date.strftime('%A')}"
    else:
        pace_label = f"{day_ref} is right on pace with a typical {latest_date.strftime('%A')}"

    return {
        "has_data": True,
        "is_today": is_today,
        "latest_date": str(latest_date),
        "latest_units": round(latest_units, 1),
        "usual_units": round(usual_units, 1),
        "pace_pct": round(pace_pct, 1),
        "pace_label": pace_label,
        "upcoming_festivals": festivals,
        "weather": weather,
    }


def list_alerts(db: Session, shop_id: int, unread_only: bool = False) -> list[dict[str, Any]]:
    q = select(ShopAlert).where(ShopAlert.shop_id == shop_id)
    if unread_only:
        q = q.where(ShopAlert.is_read.is_(False))
    rows = db.scalars(q.order_by(ShopAlert.created_at.desc(), ShopAlert.id.desc()).limit(40)).all()
    return [
        {
            "id": a.id,
            "sku": a.sku,
            "alert_type": a.alert_type,
            "severity": a.severity,
            "title": a.title,
            "message": a.message,
            "is_read": a.is_read,
            "created_at": a.created_at.isoformat(),
        }
        for a in rows
    ]


def generate_morning_digest(db: Session, shop_id: int) -> dict[str, Any]:
    """Create a ready-to-share morning digest message (never sends externally without approval)."""
    shop = db.get(Shop, shop_id)
    shop_name = shop.name if shop else "Your Shop"
    latest_run = db.scalar(
        select(ForecastRun)
        .where(ForecastRun.shop_id == shop_id)
        .order_by(ForecastRun.created_at.desc(), ForecastRun.id.desc())
        .limit(1)
    )
    urgent_lines: list[str] = []
    if latest_run is not None:
        urgent = db.scalars(
            select(ReorderRecommendation)
            .where(
                ReorderRecommendation.shop_id == shop_id,
                ReorderRecommendation.run_id == latest_run.id,
                ReorderRecommendation.urgency == "CRITICAL",
            )
            .order_by(ReorderRecommendation.order_qty.desc())
            .limit(5)
        ).all()
        for r in urgent:
            urgent_lines.append(f"- {r.sku}: buy {r.order_qty} (left: {r.on_hand:.0f})")

    expiring = [b for b in list_stock_batches(db, shop_id) if b["days_to_expiry"] <= 30]
    exp_lines = [f"- {b['sku']} ({b['batch_code']}): {b['quantity']:.0f} units, {b['days_to_expiry']}d left" for b in expiring[:5]]

    parts = [f"Good morning! Daily check for {shop_name}:"]
    if urgent_lines:
        parts.append("\nItems to order now:\n" + "\n".join(urgent_lines))
    else:
        parts.append("\nNo urgent stockouts right now.")
    if exp_lines:
        parts.append("\nExpiring soon (consider a quick discount):\n" + "\n".join(exp_lines))

    digest_text = "\n".join(parts)
    create_alert(
        db,
        shop_id=shop_id,
        alert_type="digest",
        severity="info",
        title="Morning Restock Summary Ready",
        message=digest_text,
    )
    db.commit()
    return {
        "message": digest_text,
        "whatsapp_share_url": f"https://wa.me/?text={urllib.parse.quote(digest_text)}",
        "note": "Preview ready to share manually. No external message was sent automatically.",
    }
