"""SQLAlchemy ORM models — every business entity is strictly scoped by `shop_id`."""

from datetime import date, datetime, timezone
from typing import Optional

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.backend.database import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Shop(Base):
    __tablename__ = "shops"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    currency: Mapped[str] = mapped_column(String(8), default="INR", nullable=False)
    default_lead_time_days: Mapped[int] = mapped_column(Integer, default=7, nullable=False)
    default_service_level: Mapped[float] = mapped_column(Float, default=0.90, nullable=False)
    weekly_budget_inr: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    weather_condition: Mapped[str] = mapped_column(String(24), default="normal", nullable=False)
    pos_token_hash: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    users: Mapped[list["User"]] = relationship(back_populates="shop", cascade="all, delete-orphan")
    subscription: Mapped[Optional["Subscription"]] = relationship(
        back_populates="shop", uselist=False, cascade="all, delete-orphan"
    )


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    shop_id: Mapped[int] = mapped_column(ForeignKey("shops.id", ondelete="CASCADE"), index=True, nullable=False)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    full_name: Mapped[str] = mapped_column(String(160), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(32), default="owner", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    shop: Mapped[Shop] = relationship(back_populates="users")


class Subscription(Base):
    __tablename__ = "subscriptions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    shop_id: Mapped[int] = mapped_column(
        ForeignKey("shops.id", ondelete="CASCADE"), unique=True, index=True, nullable=False
    )
    plan_code: Mapped[str] = mapped_column(String(32), default="starter", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="trialing", nullable=False)
    store_count: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    billing_mode: Mapped[str] = mapped_column(String(16), default="test", nullable=False)
    trial_ends_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    current_period_end: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)

    shop: Mapped[Shop] = relationship(back_populates="subscription")


class UsageRecord(Base):
    __tablename__ = "usage_records"
    __table_args__ = (UniqueConstraint("shop_id", "period_ym", name="uq_usage_shop_period"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    shop_id: Mapped[int] = mapped_column(ForeignKey("shops.id", ondelete="CASCADE"), index=True, nullable=False)
    period_ym: Mapped[str] = mapped_column(String(7), nullable=False)  # YYYY-MM
    uploads_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    forecasts_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    unique_skus_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class PaymentEvent(Base):
    __tablename__ = "payment_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    shop_id: Mapped[int] = mapped_column(ForeignKey("shops.id", ondelete="CASCADE"), index=True, nullable=False)
    provider: Mapped[str] = mapped_column(String(32), default="mock_test_provider", nullable=False)
    mode: Mapped[str] = mapped_column(String(16), default="test", nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    plan_code: Mapped[str] = mapped_column(String(32), nullable=False)
    amount_inr: Mapped[int] = mapped_column(Integer, nullable=False)
    currency: Mapped[str] = mapped_column(String(8), default="INR", nullable=False)
    external_ref: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    payload_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class Product(Base):
    __tablename__ = "products"
    __table_args__ = (UniqueConstraint("shop_id", "sku", name="uq_product_shop_sku"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    shop_id: Mapped[int] = mapped_column(ForeignKey("shops.id", ondelete="CASCADE"), index=True, nullable=False)
    sku: Mapped[str] = mapped_column(String(120), nullable=False)
    name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    category: Mapped[str] = mapped_column(String(120), default="GENERAL", nullable=False)
    sell_price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    unit_cost: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    lead_time_days: Mapped[int] = mapped_column(Integer, default=7, nullable=False)
    moq: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    pack_size: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    supplier_name: Mapped[str] = mapped_column(String(160), default="General Supplier", nullable=False)
    supplier_phone: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class SalesRecord(Base):
    __tablename__ = "sales_records"
    __table_args__ = (
        UniqueConstraint("shop_id", "sku", "date", name="uq_sales_shop_sku_date"),
        Index("ix_sales_shop_date", "shop_id", "date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    shop_id: Mapped[int] = mapped_column(ForeignKey("shops.id", ondelete="CASCADE"), index=True, nullable=False)
    sku: Mapped[str] = mapped_column(String(120), nullable=False)
    date: Mapped[date] = mapped_column(Date, nullable=False)
    sales: Mapped[float] = mapped_column(Float, nullable=False)
    price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    is_event: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    snap: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class InventorySnapshot(Base):
    __tablename__ = "inventory_snapshots"
    __table_args__ = (UniqueConstraint("shop_id", "sku", name="uq_inventory_shop_sku"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    shop_id: Mapped[int] = mapped_column(ForeignKey("shops.id", ondelete="CASCADE"), index=True, nullable=False)
    sku: Mapped[str] = mapped_column(String(120), nullable=False)
    as_of_date: Mapped[date] = mapped_column(Date, nullable=False)
    on_hand: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    on_order: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    is_simulated: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class ForecastRun(Base):
    __tablename__ = "forecast_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    shop_id: Mapped[int] = mapped_column(ForeignKey("shops.id", ondelete="CASCADE"), index=True, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="completed", nullable=False)
    engine: Mapped[str] = mapped_column(String(64), nullable=False)
    model_name: Mapped[str] = mapped_column(String(120), nullable=False)
    horizon_days: Mapped[int] = mapped_column(Integer, default=28, nullable=False)
    val_start_date: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    val_end_date: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    forecast_origin_date: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    metrics_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    simulation_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class ForecastResult(Base):
    __tablename__ = "forecast_results"
    __table_args__ = (Index("ix_fc_shop_run_sku", "shop_id", "run_id", "sku"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    shop_id: Mapped[int] = mapped_column(ForeignKey("shops.id", ondelete="CASCADE"), index=True, nullable=False)
    run_id: Mapped[int] = mapped_column(ForeignKey("forecast_runs.id", ondelete="CASCADE"), index=True, nullable=False)
    sku: Mapped[str] = mapped_column(String(120), nullable=False)
    target_date: Mapped[date] = mapped_column(Date, nullable=False)
    horizon: Mapped[int] = mapped_column(Integer, nullable=False)
    p10: Mapped[float] = mapped_column(Float, nullable=False)
    p50: Mapped[float] = mapped_column(Float, nullable=False)
    p90: Mapped[float] = mapped_column(Float, nullable=False)


class ReorderRecommendation(Base):
    __tablename__ = "reorder_recommendations"
    __table_args__ = (Index("ix_reorder_shop_run", "shop_id", "run_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    shop_id: Mapped[int] = mapped_column(ForeignKey("shops.id", ondelete="CASCADE"), index=True, nullable=False)
    run_id: Mapped[int] = mapped_column(ForeignKey("forecast_runs.id", ondelete="CASCADE"), index=True, nullable=False)
    sku: Mapped[str] = mapped_column(String(120), nullable=False)
    urgency: Mapped[str] = mapped_column(String(16), nullable=False)
    order_qty: Mapped[int] = mapped_column(Integer, nullable=False)
    raw_order_qty: Mapped[float] = mapped_column(Float, nullable=False)
    demand_over_lead_time: Mapped[float] = mapped_column(Float, nullable=False)
    safety_stock: Mapped[float] = mapped_column(Float, nullable=False)
    on_hand: Mapped[float] = mapped_column(Float, nullable=False)
    on_order: Mapped[float] = mapped_column(Float, nullable=False)
    inventory_position: Mapped[float] = mapped_column(Float, nullable=False)
    lead_time_days: Mapped[int] = mapped_column(Integer, nullable=False)
    service_level: Mapped[float] = mapped_column(Float, nullable=False)
    days_of_cover: Mapped[float] = mapped_column(Float, nullable=False)
    stockout_in_days: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    estimated_order_cost: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    stock_source: Mapped[str] = mapped_column(String(16), nullable=False)


class DriftReport(Base):
    __tablename__ = "drift_reports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    shop_id: Mapped[int] = mapped_column(ForeignKey("shops.id", ondelete="CASCADE"), index=True, nullable=False)
    run_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("forecast_runs.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    psi_score: Mapped[float] = mapped_column(Float, nullable=False)
    mean_shift_pct: Mapped[float] = mapped_column(Float, nullable=False)
    zero_rate_shift_pct: Mapped[float] = mapped_column(Float, nullable=False)
    reference_window: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    current_window: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    details_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class StockBatch(Base):
    """Batch-level expiry tracking for pharmacies, dairy, bakery, and groceries."""

    __tablename__ = "stock_batches"
    __table_args__ = (Index("ix_batch_shop_expiry", "shop_id", "expiry_date"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    shop_id: Mapped[int] = mapped_column(ForeignKey("shops.id", ondelete="CASCADE"), index=True, nullable=False)
    sku: Mapped[str] = mapped_column(String(120), nullable=False)
    batch_code: Mapped[str] = mapped_column(String(80), default="BATCH-1", nullable=False)
    quantity: Mapped[float] = mapped_column(Float, nullable=False)
    expiry_date: Mapped[date] = mapped_column(Date, nullable=False)
    notes: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class ShopAlert(Base):
    """In-app & message-ready alert feed (low stock, expiry warnings, demand shifts)."""

    __tablename__ = "shop_alerts"
    __table_args__ = (Index("ix_alert_shop_read", "shop_id", "is_read"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    shop_id: Mapped[int] = mapped_column(ForeignKey("shops.id", ondelete="CASCADE"), index=True, nullable=False)
    sku: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    alert_type: Mapped[str] = mapped_column(String(32), nullable=False)  # low_stock | expiry | demand_shift | digest
    severity: Mapped[str] = mapped_column(String(16), default="medium", nullable=False)  # high | medium | info
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    is_read: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
