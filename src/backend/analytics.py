"""Shop-scoped SQL analytics & business dashboard queries (PostgreSQL + SQLite compatible).

All queries are strictly parameterized and filtered by `shop_id` — zero arbitrary raw SQL
execution from clients, zero cross-tenant data leakage.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from src.backend.models import ForecastRun, Product, ReorderRecommendation, SalesRecord


def _dialect_name(db: Session) -> str:
    bind = db.get_bind()
    return bind.dialect.name if bind is not None else "unknown"


def _dow_expr(dialect: str) -> str:
    # 0 = Sunday .. 6 = Saturday on both PostgreSQL EXTRACT(DOW) and SQLite strftime('%w')
    if dialect == "postgresql":
        return "CAST(EXTRACT(DOW FROM s.date) AS INTEGER)"
    return "CAST(strftime('%w', s.date) AS INTEGER)"


def _month_expr(dialect: str) -> str:
    if dialect == "postgresql":
        return "TO_CHAR(s.date, 'YYYY-MM')"
    return "strftime('%Y-%m', s.date)"


@dataclass(frozen=True)
class SqlReportSpec:
    key: str
    title: str
    description: str
    category: str

    def sql_for(self, dialect: str) -> str:
        month_e = _month_expr(dialect)
        dow_e = _dow_expr(dialect)

        if self.key == "monthly_sales_trend":
            return f"""SELECT
    {month_e} AS month,
    COUNT(DISTINCT s.sku) AS active_skus,
    ROUND(CAST(SUM(s.sales) AS NUMERIC), 2) AS total_units,
    ROUND(CAST(SUM(s.sales * COALESCE(s.price, p.sell_price, 0)) AS NUMERIC), 2) AS estimated_revenue
FROM sales_records s
LEFT JOIN products p
    ON p.shop_id = s.shop_id AND p.sku = s.sku
WHERE s.shop_id = :shop_id
GROUP BY {month_e}
ORDER BY month;"""

        if self.key == "category_performance":
            return """SELECT
    COALESCE(p.category, 'GENERAL') AS category,
    COUNT(DISTINCT s.sku) AS sku_count,
    ROUND(CAST(SUM(s.sales) AS NUMERIC), 2) AS total_units,
    ROUND(CAST(SUM(s.sales * COALESCE(s.price, p.sell_price, 0)) AS NUMERIC), 2) AS estimated_revenue,
    ROUND(CAST(AVG(s.sales) AS NUMERIC), 2) AS avg_daily_units_per_sku
FROM sales_records s
LEFT JOIN products p
    ON p.shop_id = s.shop_id AND p.sku = s.sku
WHERE s.shop_id = :shop_id
GROUP BY COALESCE(p.category, 'GENERAL')
ORDER BY estimated_revenue DESC, total_units DESC;"""

        if self.key == "top_and_slow_skus":
            return """SELECT
    s.sku,
    COALESCE(p.name, s.sku) AS product_name,
    COALESCE(p.category, 'GENERAL') AS category,
    ROUND(CAST(SUM(s.sales) AS NUMERIC), 2) AS total_units,
    ROUND(CAST(AVG(s.sales) AS NUMERIC), 2) AS avg_daily_units,
    ROUND(CAST(SUM(s.sales * COALESCE(s.price, p.sell_price, 0)) AS NUMERIC), 2) AS estimated_revenue,
    SUM(CASE WHEN s.sales = 0 THEN 1 ELSE 0 END) AS zero_sales_days,
    COUNT(*) AS observed_days
FROM sales_records s
LEFT JOIN products p
    ON p.shop_id = s.shop_id AND p.sku = s.sku
WHERE s.shop_id = :shop_id
GROUP BY s.sku, COALESCE(p.name, s.sku), COALESCE(p.category, 'GENERAL')
ORDER BY total_units DESC;"""

        if self.key == "weekday_vs_weekend":
            return f"""SELECT
    CASE WHEN {dow_e} IN (0, 6) THEN 'Weekend' ELSE 'Weekday' END AS day_type,
    COUNT(*) AS sku_day_rows,
    ROUND(CAST(AVG(s.sales) AS NUMERIC), 2) AS avg_daily_units,
    ROUND(CAST(SUM(s.sales) AS NUMERIC), 2) AS total_units,
    ROUND(CAST(SUM(s.sales * COALESCE(s.price, p.sell_price, 0)) AS NUMERIC), 2) AS estimated_revenue
FROM sales_records s
LEFT JOIN products p
    ON p.shop_id = s.shop_id AND p.sku = s.sku
WHERE s.shop_id = :shop_id
GROUP BY CASE WHEN {dow_e} IN (0, 6) THEN 'Weekend' ELSE 'Weekday' END
ORDER BY avg_daily_units DESC;"""

        if self.key == "event_festival_lift":
            return """SELECT
    CASE WHEN s.is_event = 1 THEN 'Event / Festival Day' ELSE 'Regular Day' END AS day_flag,
    COUNT(*) AS sku_day_rows,
    ROUND(CAST(AVG(s.sales) AS NUMERIC), 2) AS avg_daily_units,
    ROUND(CAST(SUM(s.sales) AS NUMERIC), 2) AS total_units
FROM sales_records s
WHERE s.shop_id = :shop_id
GROUP BY CASE WHEN s.is_event = 1 THEN 'Event / Festival Day' ELSE 'Regular Day' END
ORDER BY avg_daily_units DESC;"""

        if self.key == "reorder_budget_summary":
            return """SELECT
    r.urgency,
    COUNT(*) AS sku_count,
    SUM(r.order_qty) AS total_order_units,
    ROUND(CAST(SUM(COALESCE(r.estimated_order_cost, 0)) AS NUMERIC), 2) AS total_estimated_cost,
    ROUND(CAST(AVG(r.days_of_cover) AS NUMERIC), 1) AS avg_days_of_cover
FROM reorder_recommendations r
WHERE r.shop_id = :shop_id
  AND r.run_id = (
      SELECT fr.id
      FROM forecast_runs fr
      WHERE fr.shop_id = :shop_id
      ORDER BY fr.created_at DESC, fr.id DESC
      LIMIT 1
  )
GROUP BY r.urgency
ORDER BY total_order_units DESC;"""

        if self.key == "stockout_risk_items":
            return """SELECT
    r.sku,
    r.urgency,
    r.on_hand,
    r.on_order,
    r.lead_time_days,
    r.demand_over_lead_time,
    r.safety_stock,
    r.order_qty,
    r.days_of_cover,
    r.stockout_in_days,
    r.stock_source
FROM reorder_recommendations r
WHERE r.shop_id = :shop_id
  AND r.run_id = (
      SELECT fr.id
      FROM forecast_runs fr
      WHERE fr.shop_id = :shop_id
      ORDER BY fr.created_at DESC, fr.id DESC
      LIMIT 1
  )
  AND (r.order_qty > 0 OR r.urgency = 'CRITICAL')
ORDER BY COALESCE(r.stockout_in_days, 999) ASC, r.order_qty DESC;"""

        raise ValueError(f"Unknown report key '{self.key}'.")


REPORT_SPECS: dict[str, SqlReportSpec] = {
    s.key: s
    for s in [
        SqlReportSpec(
            key="monthly_sales_trend",
            title="Monthly Sales & Revenue Trend",
            description="Month-by-month active SKUs, units sold, and estimated revenue.",
            category="Sales",
        ),
        SqlReportSpec(
            key="category_performance",
            title="Category Revenue Breakdown",
            description="Units, estimated revenue, and average daily demand by product category.",
            category="Sales",
        ),
        SqlReportSpec(
            key="top_and_slow_skus",
            title="Top & Slow-Moving SKUs",
            description="Total volume, revenue, daily velocity, and zero-sale days per SKU.",
            category="Products",
        ),
        SqlReportSpec(
            key="weekday_vs_weekend",
            title="Weekday vs Weekend Lift",
            description="Compare average demand velocity on weekends versus weekdays.",
            category="Seasonality",
        ),
        SqlReportSpec(
            key="event_festival_lift",
            title="Festival / Event Demand Lift",
            description="Compare average sales on marked holiday/festival/promo days vs regular days.",
            category="Seasonality",
        ),
        SqlReportSpec(
            key="reorder_budget_summary",
            title="Reorder Budget by Urgency",
            description="Latest forecast run totals grouped by CRITICAL, LOW, and OK urgency tiers.",
            category="Inventory",
        ),
        SqlReportSpec(
            key="stockout_risk_items",
            title="Stockout Risk Watchlist",
            description="SKUs needing replenishment sorted by earliest expected stockout day.",
            category="Inventory",
        ),
    ]
}


def list_sql_reports(db: Session) -> list[dict[str, str]]:
    dialect = _dialect_name(db)
    return [
        {
            "key": spec.key,
            "title": spec.title,
            "description": spec.description,
            "category": spec.category,
            "dialect": dialect,
            "sql": spec.sql_for(dialect),
        }
        for spec in REPORT_SPECS.values()
    ]


def execute_sql_report(db: Session, shop_id: int, report_key: str) -> dict[str, Any]:
    spec = REPORT_SPECS.get(report_key)
    if spec is None:
        raise KeyError(f"Unknown SQL report '{report_key}'.")
    dialect = _dialect_name(db)
    sql_str = spec.sql_for(dialect)
    result = db.execute(text(sql_str), {"shop_id": shop_id})
    columns = list(result.keys())
    rows = [
        {col: (float(val) if isinstance(val, (int, float)) is False and hasattr(val, "__float__") else val) for col, val in zip(columns, r)}
        for r in result.fetchall()
    ]
    return {
        "key": spec.key,
        "title": spec.title,
        "description": spec.description,
        "category": spec.category,
        "dialect": dialect,
        "sql": sql_str,
        "columns": columns,
        "row_count": len(rows),
        "rows": rows,
    }


def get_executive_summary(db: Session, shop_id: int) -> dict[str, Any]:
    dialect = _dialect_name(db)
    sales_row = db.execute(
        text(
            """SELECT
                COUNT(DISTINCT s.sku) AS active_skus,
                COUNT(DISTINCT s.date) AS days_of_history,
                MIN(s.date) AS date_min,
                MAX(s.date) AS date_max,
                COALESCE(SUM(s.sales), 0) AS total_units,
                COALESCE(SUM(s.sales * COALESCE(s.price, p.sell_price, 0)), 0) AS total_revenue,
                COALESCE(AVG(s.sales), 0) AS avg_daily_units
            FROM sales_records s
            LEFT JOIN products p
                ON p.shop_id = s.shop_id AND p.sku = s.sku
            WHERE s.shop_id = :shop_id"""
        ),
        {"shop_id": shop_id},
    ).fetchone()

    inv_row = db.execute(
        text(
            """SELECT
                COUNT(*) AS tracked_skus,
                COALESCE(SUM(on_hand), 0) AS total_on_hand,
                COALESCE(SUM(on_order), 0) AS total_on_order
            FROM inventory_snapshots
            WHERE shop_id = :shop_id"""
        ),
        {"shop_id": shop_id},
    ).fetchone()

    latest_run = db.scalar(
        select(ForecastRun)
        .where(ForecastRun.shop_id == shop_id)
        .order_by(ForecastRun.created_at.desc(), ForecastRun.id.desc())
        .limit(1)
    )
    crit_skus = 0
    order_skus = 0
    total_order_units = 0
    est_reorder_cost = 0.0
    if latest_run is not None:
        ro_row = db.execute(
            text(
                """SELECT
                    SUM(CASE WHEN urgency = 'CRITICAL' THEN 1 ELSE 0 END) AS crit_skus,
                    SUM(CASE WHEN order_qty > 0 THEN 1 ELSE 0 END) AS order_skus,
                    COALESCE(SUM(order_qty), 0) AS total_order_units,
                    COALESCE(SUM(COALESCE(estimated_order_cost, 0)), 0) AS est_reorder_cost
                FROM reorder_recommendations
                WHERE shop_id = :shop_id AND run_id = :run_id"""
            ),
            {"shop_id": shop_id, "run_id": latest_run.id},
        ).fetchone()
        if ro_row is not None:
            crit_skus = int(ro_row.crit_skus or 0)
            order_skus = int(ro_row.order_skus or 0)
            total_order_units = int(ro_row.total_order_units or 0)
            est_reorder_cost = round(float(ro_row.est_reorder_cost or 0.0), 2)

    return {
        "db_dialect": dialect,
        "active_skus": int(sales_row.active_skus or 0) if sales_row else 0,
        "days_of_history": int(sales_row.days_of_history or 0) if sales_row else 0,
        "date_min": str(sales_row.date_min) if sales_row and sales_row.date_min else None,
        "date_max": str(sales_row.date_max) if sales_row and sales_row.date_max else None,
        "total_units": round(float(sales_row.total_units or 0.0), 2) if sales_row else 0.0,
        "total_revenue": round(float(sales_row.total_revenue or 0.0), 2) if sales_row else 0.0,
        "avg_daily_units": round(float(sales_row.avg_daily_units or 0.0), 2) if sales_row else 0.0,
        "tracked_skus": int(inv_row.tracked_skus or 0) if inv_row else 0,
        "total_on_hand": round(float(inv_row.total_on_hand or 0.0), 2) if inv_row else 0.0,
        "total_on_order": round(float(inv_row.total_on_order or 0.0), 2) if inv_row else 0.0,
        "latest_run_id": latest_run.id if latest_run else None,
        "latest_is_demo": bool(latest_run.is_demo) if latest_run else False,
        "critical_skus": crit_skus,
        "order_skus": order_skus,
        "total_order_units": total_order_units,
        "est_reorder_cost": est_reorder_cost,
    }


def get_daily_trend(db: Session, shop_id: int, days: int = 90) -> list[dict[str, Any]]:
    rows = db.execute(
        text(
            """SELECT
                s.date AS date,
                SUM(s.sales) AS total_units,
                SUM(s.sales * COALESCE(s.price, p.sell_price, 0)) AS total_revenue
            FROM sales_records s
            LEFT JOIN products p
                ON p.shop_id = s.shop_id AND p.sku = s.sku
            WHERE s.shop_id = :shop_id
            GROUP BY s.date
            ORDER BY s.date DESC
            LIMIT :days"""
        ),
        {"shop_id": shop_id, "days": max(7, min(days, 730))},
    ).fetchall()
    return [
        {
            "date": str(r.date),
            "total_units": round(float(r.total_units or 0.0), 2),
            "total_revenue": round(float(r.total_revenue or 0.0), 2),
        }
        for r in reversed(rows)
    ]


def get_weekday_pattern(db: Session, shop_id: int) -> list[dict[str, Any]]:
    dialect = _dialect_name(db)
    dow_e = _dow_expr(dialect)
    rows = db.execute(
        text(
            f"""SELECT
                {dow_e} AS dow,
                AVG(s.sales) AS avg_units,
                SUM(s.sales) AS total_units
            FROM sales_records s
            WHERE s.shop_id = :shop_id
            GROUP BY {dow_e}
            ORDER BY dow"""
        ),
        {"shop_id": shop_id},
    ).fetchall()
    names = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]
    return [
        {
            "dow": int(r.dow),
            "weekday": names[int(r.dow) % 7],
            "avg_units": round(float(r.avg_units or 0.0), 2),
            "total_units": round(float(r.total_units or 0.0), 2),
        }
        for r in rows
    ]
