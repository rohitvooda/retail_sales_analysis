"""FastAPI application entrypoint with auth, CSV uploads, forecasting, reorder export, drift & billing."""

from __future__ import annotations

import csv
import io
import json
import logging
import time
import uuid
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from typing import Any

from fastapi import (
    Depends,
    FastAPI,
    File,
    Header,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
    status,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from src.backend.analytics import (
    execute_sql_report,
    get_daily_trend,
    get_executive_summary,
    get_weekday_pattern,
    list_sql_reports,
)
from src.backend.cache import (
    cache_get_json,
    cache_set_json,
    check_login_rate_limit,
    invalidate_shop_cache,
    redis_health,
    reset_login_rate_limit,
)
from src.backend.storage import (
    delete_shop_uploads,
    list_shop_uploads,
    save_shop_upload,
    storage_health,
)

from src.backend.billing import (
    TestModePaymentProvider,
    get_or_create_subscription,
    get_or_create_usage,
    get_plan_for_shop,
    list_plans,
)
from src.backend.config import get_settings
from src.backend.csv_validation import (
    parse_and_validate_inventory_csv,
    parse_and_validate_sales_csv,
)
from src.backend.database import get_db, init_db
from src.backend.models import (
    DriftReport,
    ForecastResult,
    ForecastRun,
    PaymentEvent,
    Product,
    ReorderRecommendation,
    SalesRecord,
    Shop,
    ShopAlert,
    User,
)
from src.backend.realtime import realtime_hub
from src.backend.realtime_services import (
    add_stock_batch,
    adjust_inventory_live,
    build_budget_order_plan,
    build_supplier_purchase_orders,
    delete_stock_batch,
    find_shop_by_pos_token,
    generate_morning_digest,
    get_live_store_pulse,
    list_alerts,
    list_stock_batches,
    record_pos_sale_event,
    rotate_pos_webhook_token,
)
from src.backend.scheduler import start_scheduler, stop_scheduler
from src.backend.security import create_access_token, get_current_user, hash_password, verify_password
from src.backend.services import (
    delete_shop_data,
    get_shop_overview,
    ingest_inventory_dataframe,
    ingest_sales_dataframe,
    load_synthetic_demo_data,
    run_shop_forecast_pipeline,
)
from src.common.logging_config import configure_logging

configure_logging()
logger = logging.getLogger(__name__)
payment_provider = TestModePaymentProvider()


# ---------------------------------------------------------------------------
# Pydantic schemas
# ---------------------------------------------------------------------------
class SignupRequest(BaseModel):
    shop_name: str = Field(min_length=2, max_length=160)
    full_name: str = Field(min_length=2, max_length=160)
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    default_lead_time_days: int = Field(default=7, ge=1, le=90)
    default_service_level: float = Field(default=0.90, ge=0.50, le=0.995)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class ShopSettingsUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=160)
    default_lead_time_days: int | None = Field(default=None, ge=1, le=90)
    default_service_level: float | None = Field(default=None, ge=0.50, le=0.995)
    weekly_budget_inr: float | None = Field(default=None, ge=0.0)
    weather_condition: str | None = Field(default=None, pattern="^(normal|rainy|hot)$")


class InventoryAdjustRequest(BaseModel):
    delta: float | None = None
    on_hand: float | None = Field(default=None, ge=0.0)
    on_order: float | None = Field(default=None, ge=0.0)


class BatchCreateRequest(BaseModel):
    sku: str = Field(min_length=1, max_length=120)
    batch_code: str = Field(default="BATCH-1", max_length=80)
    quantity: float = Field(gt=0.0)
    expiry_date: date
    notes: str | None = Field(default=None, max_length=255)


class PosSaleEventRequest(BaseModel):
    sku: str = Field(min_length=1, max_length=120)
    qty: float = Field(gt=0.0)
    price: float | None = Field(default=None, ge=0.0)
    sale_date: date | None = None


class ForecastTriggerRequest(BaseModel):
    horizon_days: int = Field(default=28, ge=7, le=60)
    lead_time_days: int | None = Field(default=None, ge=1, le=90)
    service_level: float | None = Field(default=None, ge=0.50, le=0.995)
    engine: str = Field(default="auto", pattern="^(auto|lightgbm|sklearn_hgb)$")


class CheckoutRequest(BaseModel):
    plan_code: str
    store_count: int = Field(default=1, ge=1, le=100)


class WebhookConfirmRequest(BaseModel):
    payload: dict[str, Any]
    signature: str


# ---------------------------------------------------------------------------
# App lifecycle & middleware
# ---------------------------------------------------------------------------
@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    settings.validate_payment_mode()
    init_db()
    start_scheduler()
    logger.info("Application started", extra={"event": "startup"})
    try:
        yield
    finally:
        stop_scheduler()
        logger.info("Application stopped", extra={"event": "shutdown"})


def create_app() -> FastAPI:
    settings = get_settings()
    application = FastAPI(
        title=settings.app_name,
        version="1.0.0",
        description="Multi-shop retail demand forecasting, reorder optimization, drift monitoring & test-mode billing API.",
        lifespan=lifespan,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list(),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @application.middleware("http")
    async def request_logging_middleware(request: Request, call_next) -> Response:
        req_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:12]
        start = time.perf_counter()
        response = await call_next(request)
        elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
        response.headers["X-Request-ID"] = req_id
        logger.info(
            f"{request.method} {request.url.path}",
            extra={"request_id": req_id, "status_code": response.status_code, "duration_ms": elapsed_ms},
        )
        return response

    # -----------------------------------------------------------------------
    # Health
    # -----------------------------------------------------------------------
    @application.get("/health", tags=["system"])
    def health(db: Session = Depends(get_db)) -> dict[str, Any]:
        db_ok = True
        dialect = db.get_bind().dialect.name if db.get_bind() is not None else "unknown"
        try:
            db.execute(text("SELECT 1"))
        except Exception:
            db_ok = False
        r_health = redis_health()
        s_health = storage_health()
        overall_ok = db_ok and s_health["status"] == "ok"
        return {
            "status": "ok" if overall_ok else "degraded",
            "app_env": settings.app_env,
            "db_dialect": dialect,
            "db_status": "ok" if db_ok else "error",
            "redis": r_health,
            "object_storage": s_health,
            "payment_mode": settings.payment_mode,
            "scheduler_enabled": settings.enable_scheduler,
        }

    # -----------------------------------------------------------------------
    # Auth (Phase 5 & 6)
    # -----------------------------------------------------------------------
    @application.post("/auth/signup", status_code=status.HTTP_201_CREATED, tags=["auth"])
    def signup(req: SignupRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
        email_norm = req.email.lower().strip()
        existing = db.scalar(select(User).where(User.email == email_norm))
        if existing is not None:
            raise HTTPException(status_code=409, detail="An account with this email already exists.")

        shop = Shop(
            name=req.shop_name.strip(),
            default_lead_time_days=req.default_lead_time_days,
            default_service_level=req.default_service_level,
        )
        db.add(shop)
        db.flush()

        user = User(
            shop_id=shop.id,
            email=email_norm,
            full_name=req.full_name.strip(),
            password_hash=hash_password(req.password),
            role="owner",
        )
        db.add(user)
        get_or_create_subscription(db, shop.id)
        db.commit()
        db.refresh(user)
        db.refresh(shop)

        token = create_access_token(user.id, shop.id, user.email, user.role)
        return {
            "access_token": token,
            "token_type": "bearer",
            "user": {"id": user.id, "email": user.email, "full_name": user.full_name, "role": user.role},
            "shop": {
                "id": shop.id,
                "name": shop.name,
                "currency": shop.currency,
                "default_lead_time_days": shop.default_lead_time_days,
                "default_service_level": shop.default_service_level,
            },
        }

    @application.post("/auth/login", tags=["auth"])
    def login(req: LoginRequest, request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
        email_norm = req.email.lower().strip()
        client_host = request.client.host if request.client else "local"
        rl_key = f"{client_host}:{email_norm}"
        if not check_login_rate_limit(rl_key, max_attempts=12, window_seconds=300):
            raise HTTPException(
                status_code=429,
                detail="Too many sign-in attempts. Please wait a few minutes and try again.",
            )
        user = db.scalar(select(User).where(User.email == email_norm))
        if user is None or not user.is_active or not verify_password(req.password, user.password_hash):
            raise HTTPException(status_code=401, detail="Invalid email or password.")
        reset_login_rate_limit(rl_key)
        shop = db.get(Shop, user.shop_id)
        token = create_access_token(user.id, user.shop_id, user.email, user.role)
        return {
            "access_token": token,
            "token_type": "bearer",
            "user": {"id": user.id, "email": user.email, "full_name": user.full_name, "role": user.role},
            "shop": {
                "id": shop.id,
                "name": shop.name,
                "currency": shop.currency,
                "default_lead_time_days": shop.default_lead_time_days,
                "default_service_level": shop.default_service_level,
            },
        }

    @application.get("/auth/me", tags=["auth"])
    def me(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
        shop = db.get(Shop, user.shop_id)
        return {
            "user": {"id": user.id, "email": user.email, "full_name": user.full_name, "role": user.role},
            "shop": {
                "id": shop.id,
                "name": shop.name,
                "currency": shop.currency,
                "default_lead_time_days": shop.default_lead_time_days,
                "default_service_level": shop.default_service_level,
            },
        }

    # -----------------------------------------------------------------------
    # Shop settings & overview
    # -----------------------------------------------------------------------
    @application.get("/shop/overview", tags=["shop"])
    def shop_overview(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
        shop = db.get(Shop, user.shop_id)
        sub, plan = get_plan_for_shop(db, user.shop_id)
        usage = get_or_create_usage(db, user.shop_id)
        return {
            "shop": {
                "id": shop.id,
                "name": shop.name,
                "default_lead_time_days": shop.default_lead_time_days,
                "default_service_level": shop.default_service_level,
            },
            "stats": get_shop_overview(db, user.shop_id),
            "plan": {
                "code": plan.code,
                "name": plan.name,
                "status": sub.status,
                "billing_mode": sub.billing_mode,
                "uploads_used": usage.uploads_count,
                "uploads_limit": plan.max_uploads_per_month,
                "skus_used": usage.unique_skus_count,
                "skus_limit": plan.max_skus,
                "forecasts_used": usage.forecasts_count,
                "forecasts_limit": plan.max_forecasts_per_month,
            },
        }

    @application.patch("/shop/settings", tags=["shop"])
    def update_shop_settings(
        req: ShopSettingsUpdate,
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> dict[str, Any]:
        shop = db.get(Shop, user.shop_id)
        if req.name is not None:
            shop.name = req.name.strip()
        if req.default_lead_time_days is not None:
            shop.default_lead_time_days = req.default_lead_time_days
        if req.default_service_level is not None:
            shop.default_service_level = req.default_service_level
        if req.weekly_budget_inr is not None:
            shop.weekly_budget_inr = req.weekly_budget_inr
        if req.weather_condition is not None:
            shop.weather_condition = req.weather_condition
        db.commit()
        db.refresh(shop)
        invalidate_shop_cache(user.shop_id)
        return {
            "id": shop.id,
            "name": shop.name,
            "default_lead_time_days": shop.default_lead_time_days,
            "default_service_level": shop.default_service_level,
            "weekly_budget_inr": shop.weekly_budget_inr,
            "weather_condition": shop.weather_condition,
        }

    # -----------------------------------------------------------------------
    # Data upload & templates (Phase 4)
    # -----------------------------------------------------------------------
    @application.post("/data/upload-sales", tags=["data"])
    async def upload_sales_csv(
        file: UploadFile = File(...),
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> dict[str, Any]:
        raw = await file.read()
        try:
            df, val_report = parse_and_validate_sales_csv(raw, max_mb=settings.max_upload_mb)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        ingest = ingest_sales_dataframe(db, user.shop_id, df, is_demo=False)
        stored = save_shop_upload(user.shop_id, "sales", file.filename or "sales.csv", raw)
        invalidate_shop_cache(user.shop_id)
        return {"validation": val_report, "ingest": ingest, "stored": stored}

    @application.post("/data/upload-inventory", tags=["data"])
    async def upload_inventory_csv(
        file: UploadFile = File(...),
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> dict[str, Any]:
        raw = await file.read()
        try:
            df, val_report = parse_and_validate_inventory_csv(raw, max_mb=settings.max_upload_mb)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        ingest = ingest_inventory_dataframe(db, user.shop_id, df, is_simulated=False)
        stored = save_shop_upload(user.shop_id, "inventory", file.filename or "inventory.csv", raw)
        invalidate_shop_cache(user.shop_id)
        return {"validation": val_report, "ingest": ingest, "stored": stored}

    @application.get("/data/uploads", tags=["data"])
    def list_uploads(user: User = Depends(get_current_user)) -> list[dict[str, Any]]:
        return list_shop_uploads(user.shop_id)

    @application.post("/data/load-demo", tags=["data"])
    def load_demo(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
        res = load_synthetic_demo_data(db, user.shop_id)
        invalidate_shop_cache(user.shop_id)
        return res

    @application.get("/data/products", tags=["data"])
    def list_products(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> list[dict[str, Any]]:
        prods = db.scalars(
            select(Product).where(Product.shop_id == user.shop_id).order_by(Product.sku)
        ).all()
        return [
            {
                "sku": p.sku,
                "name": p.name,
                "category": p.category,
                "sell_price": p.sell_price,
                "unit_cost": p.unit_cost,
                "lead_time_days": p.lead_time_days,
                "moq": p.moq,
                "pack_size": p.pack_size,
            }
            for p in prods
        ]

    @application.get("/data/sales-history", tags=["data"])
    def sales_history(
        sku: str = Query(...),
        days: int = Query(default=90, ge=7, le=1000),
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> list[dict[str, Any]]:
        rows = db.scalars(
            select(SalesRecord)
            .where(SalesRecord.shop_id == user.shop_id, SalesRecord.sku == sku)
            .order_by(SalesRecord.date.desc())
            .limit(days)
        ).all()
        return [
            {"date": str(r.date), "sales": r.sales, "price": r.price, "is_demo": r.is_demo}
            for r in reversed(rows)
        ]

    @application.delete("/data/reset", tags=["data"])
    def reset_shop_data(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, int]:
        res = delete_shop_data(db, user.shop_id)
        res["deleted_files"] = delete_shop_uploads(user.shop_id)
        invalidate_shop_cache(user.shop_id)
        return res

    # -----------------------------------------------------------------------
    # Forecasts & Reorder (Phases 2, 3, 4)
    # -----------------------------------------------------------------------
    @application.post("/forecasts/run", tags=["forecasts"])
    def trigger_forecast(
        req: ForecastTriggerRequest,
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> dict[str, Any]:
        res = run_shop_forecast_pipeline(
            db=db,
            shop_id=user.shop_id,
            horizon_days=req.horizon_days,
            service_level=req.service_level,
            lead_time_days=req.lead_time_days,
            engine=req.engine,
        )
        invalidate_shop_cache(user.shop_id)
        return res

    @application.get("/forecasts/runs", tags=["forecasts"])
    def list_forecast_runs(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> list[dict[str, Any]]:
        runs = db.scalars(
            select(ForecastRun)
            .where(ForecastRun.shop_id == user.shop_id)
            .order_by(ForecastRun.created_at.desc(), ForecastRun.id.desc())
            .limit(20)
        ).all()
        return [
            {
                "id": r.id,
                "status": r.status,
                "engine": r.engine,
                "model_name": r.model_name,
                "horizon_days": r.horizon_days,
                "val_start_date": r.val_start_date,
                "val_end_date": r.val_end_date,
                "forecast_origin_date": r.forecast_origin_date,
                "is_demo": r.is_demo,
                "metrics": json.loads(r.metrics_json or "{}"),
                "simulation": json.loads(r.simulation_json or "{}"),
                "created_at": r.created_at.isoformat(),
            }
            for r in runs
        ]

    @application.get("/forecasts/runs/{run_id}/series", tags=["forecasts"])
    def get_forecast_series(
        run_id: int,
        sku: str | None = Query(default=None),
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> list[dict[str, Any]]:
        run = db.scalar(
            select(ForecastRun).where(ForecastRun.id == run_id, ForecastRun.shop_id == user.shop_id)
        )
        if run is None:
            raise HTTPException(status_code=404, detail="Forecast run not found.")

        q = select(ForecastResult).where(
            ForecastResult.shop_id == user.shop_id,
            ForecastResult.run_id == run_id,
        )
        if sku:
            q = q.where(ForecastResult.sku == sku)
        rows = db.scalars(q.order_by(ForecastResult.sku, ForecastResult.horizon)).all()
        return [
            {
                "sku": r.sku,
                "target_date": str(r.target_date),
                "horizon": r.horizon,
                "p10": r.p10,
                "p50": r.p50,
                "p90": r.p90,
            }
            for r in rows
        ]

    def _resolve_run_for_shop(db: Session, shop_id: int, run_id: int | None) -> ForecastRun:
        if run_id is not None:
            run = db.scalar(
                select(ForecastRun).where(ForecastRun.id == run_id, ForecastRun.shop_id == shop_id)
            )
            if run is None:
                raise HTTPException(status_code=404, detail="Forecast run not found.")
            return run
        run = db.scalar(
            select(ForecastRun)
            .where(ForecastRun.shop_id == shop_id)
            .order_by(ForecastRun.created_at.desc(), ForecastRun.id.desc())
            .limit(1)
        )
        if run is None:
            raise HTTPException(status_code=404, detail="No forecast runs found yet for this shop.")
        return run

    @application.get("/reorder/latest", tags=["reorder"])
    def get_reorder_list(
        run_id: int | None = Query(default=None),
        only_order_today: bool = Query(default=False),
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> dict[str, Any]:
        run = _resolve_run_for_shop(db, user.shop_id, run_id)
        q = select(ReorderRecommendation).where(
            ReorderRecommendation.shop_id == user.shop_id,
            ReorderRecommendation.run_id == run.id,
        )
        if only_order_today:
            q = q.where(ReorderRecommendation.order_qty > 0)
        recs = db.scalars(q).all()
        urgency_rank = {"CRITICAL": 0, "LOW": 1, "OK": 2}
        recs.sort(key=lambda r: (urgency_rank.get(r.urgency, 3), -r.order_qty, r.sku))
        return {
            "run_id": run.id,
            "forecast_origin_date": run.forecast_origin_date,
            "is_demo": run.is_demo,
            "items": [
                {
                    "sku": r.sku,
                    "urgency": r.urgency,
                    "order_qty": r.order_qty,
                    "raw_order_qty": r.raw_order_qty,
                    "demand_over_lead_time": r.demand_over_lead_time,
                    "safety_stock": r.safety_stock,
                    "on_hand": r.on_hand,
                    "on_order": r.on_order,
                    "inventory_position": r.inventory_position,
                    "lead_time_days": r.lead_time_days,
                    "service_level": r.service_level,
                    "days_of_cover": r.days_of_cover,
                    "stockout_in_days": r.stockout_in_days,
                    "estimated_order_cost": r.estimated_order_cost,
                    "stock_source": r.stock_source,
                }
                for r in recs
            ],
        }

    @application.get("/reorder/export-csv", tags=["reorder"])
    def export_reorder_csv(
        run_id: int | None = Query(default=None),
        only_order_today: bool = Query(default=False),
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> StreamingResponse:
        data = get_reorder_list(run_id=run_id, only_order_today=only_order_today, user=user, db=db)
        buf = io.StringIO()
        fieldnames = [
            "sku",
            "urgency",
            "order_qty",
            "demand_over_lead_time",
            "safety_stock",
            "on_hand",
            "on_order",
            "inventory_position",
            "lead_time_days",
            "service_level",
            "days_of_cover",
            "stockout_in_days",
            "estimated_order_cost",
            "stock_source",
        ]
        writer = csv.DictWriter(buf, fieldnames=fieldnames)
        writer.writeheader()
        for item in data["items"]:
            writer.writerow({k: item.get(k) for k in fieldnames})
        buf.seek(0)
        filename = f"reorder_list_run_{data['run_id']}.csv"
        return StreamingResponse(
            iter([buf.getvalue()]),
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    # -----------------------------------------------------------------------
    # SQL Analytics & Executive Dashboards (PostgreSQL + SQLite safe)
    # -----------------------------------------------------------------------
    @application.get("/analytics/summary", tags=["analytics"])
    def analytics_summary(
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> dict[str, Any]:
        ck = f"shop:{user.shop_id}:analytics:summary"
        cached = cache_get_json(ck)
        if cached is not None:
            return cached
        data = get_executive_summary(db, user.shop_id)
        cache_set_json(ck, data, ttl_seconds=120)
        return data

    @application.get("/analytics/daily-trend", tags=["analytics"])
    def analytics_daily_trend(
        days: int = Query(default=90, ge=7, le=730),
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> list[dict[str, Any]]:
        ck = f"shop:{user.shop_id}:analytics:trend:{days}"
        cached = cache_get_json(ck)
        if cached is not None:
            return cached
        data = get_daily_trend(db, user.shop_id, days=days)
        cache_set_json(ck, data, ttl_seconds=120)
        return data

    @application.get("/analytics/weekday-pattern", tags=["analytics"])
    def analytics_weekday_pattern(
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> list[dict[str, Any]]:
        ck = f"shop:{user.shop_id}:analytics:weekday"
        cached = cache_get_json(ck)
        if cached is not None:
            return cached
        data = get_weekday_pattern(db, user.shop_id)
        cache_set_json(ck, data, ttl_seconds=120)
        return data

    @application.get("/analytics/sql-reports", tags=["analytics"])
    def analytics_sql_reports(
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> list[dict[str, str]]:
        return list_sql_reports(db)

    @application.get("/analytics/sql-reports/{report_key}", tags=["analytics"])
    def analytics_run_sql_report(
        report_key: str,
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> dict[str, Any]:
        try:
            return execute_sql_report(db, user.shop_id, report_key)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc))

    @application.get("/analytics/sql-reports/{report_key}/export-csv", tags=["analytics"])
    def analytics_export_sql_report_csv(
        report_key: str,
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> StreamingResponse:
        try:
            data = execute_sql_report(db, user.shop_id, report_key)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=data["columns"] or ["message"])
        writer.writeheader()
        for row in data["rows"]:
            writer.writerow(row)
        buf.seek(0)
        return StreamingResponse(
            iter([buf.getvalue()]),
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{report_key}.csv"'},
        )

    @application.get("/", include_in_schema=False)
    def landing_page() -> FileResponse:
        return FileResponse(Path("src/web/index.html"), media_type="text/html")

    @application.get("/app", include_in_schema=False)
    def web_app_page() -> FileResponse:
        return FileResponse(Path("src/web/app.html"), media_type="text/html")

    @application.get("/manifest.json", tags=["system"])
    def pwa_manifest() -> FileResponse:
        manifest_path = Path("src/frontend/static/manifest.json")
        return FileResponse(manifest_path, media_type="application/manifest+json")

    # -----------------------------------------------------------------------
    # Real-Time Operations: Live Stock, POs, Budgets, Alerts, Batches, POS
    # -----------------------------------------------------------------------
    @application.patch("/inventory/{sku}/adjust", tags=["realtime"])
    def adjust_inventory(
        sku: str,
        req: InventoryAdjustRequest,
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> dict[str, Any]:
        return adjust_inventory_live(
            db=db,
            shop_id=user.shop_id,
            sku=sku,
            delta=req.delta,
            on_hand=req.on_hand,
            on_order=req.on_order,
        )

    @application.get("/orders/purchase-orders", tags=["realtime"])
    def get_purchase_orders(
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> dict[str, Any]:
        return build_supplier_purchase_orders(db, user.shop_id)

    @application.get("/orders/budget-plan", tags=["realtime"])
    def get_budget_plan(
        budget_inr: float | None = Query(default=None, ge=0.0),
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> dict[str, Any]:
        return build_budget_order_plan(db, user.shop_id, budget_inr=budget_inr)

    @application.get("/analytics/live-pulse", tags=["realtime"])
    def live_pulse(
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> dict[str, Any]:
        return get_live_store_pulse(db, user.shop_id)

    @application.get("/alerts", tags=["realtime"])
    def get_alerts(
        unread_only: bool = Query(default=False),
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> list[dict[str, Any]]:
        return list_alerts(db, user.shop_id, unread_only=unread_only)

    @application.post("/alerts/mark-all-read", tags=["realtime"])
    def mark_all_alerts_read(
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> dict[str, int]:
        alerts = db.scalars(
            select(ShopAlert).where(ShopAlert.shop_id == user.shop_id, ShopAlert.is_read.is_(False))
        ).all()
        for a in alerts:
            a.is_read = True
        db.commit()
        return {"marked": len(alerts)}

    @application.post("/alerts/generate-digest", tags=["realtime"])
    def create_morning_digest(
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> dict[str, Any]:
        return generate_morning_digest(db, user.shop_id)

    @application.get("/batches", tags=["realtime"])
    def get_batches(
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> list[dict[str, Any]]:
        return list_stock_batches(db, user.shop_id)

    @application.post("/batches", status_code=status.HTTP_201_CREATED, tags=["realtime"])
    def create_batch(
        req: BatchCreateRequest,
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> dict[str, Any]:
        return add_stock_batch(
            db=db,
            shop_id=user.shop_id,
            sku=req.sku,
            batch_code=req.batch_code,
            quantity=req.quantity,
            expiry_date=req.expiry_date,
            notes=req.notes,
        )

    @application.delete("/batches/{batch_id}", tags=["realtime"])
    def remove_batch(
        batch_id: int,
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> dict[str, int]:
        return delete_stock_batch(db, user.shop_id, batch_id)

    @application.post("/integrations/pos-key/rotate", tags=["integrations"])
    def rotate_sync_key(
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> dict[str, str]:
        token = rotate_pos_webhook_token(db, user.shop_id)
        return {
            "sync_key": token,
            "note": "Copy this key now — for security it is not shown again.",
        }

    @application.post("/integrations/pos-sale", tags=["integrations"])
    def pos_sale_webhook(
        req: PosSaleEventRequest,
        x_shop_key: str = Header(..., alias="X-Shop-Key"),
        db: Session = Depends(get_db),
    ) -> dict[str, Any]:
        shop = find_shop_by_pos_token(db, x_shop_key)
        if shop is None:
            raise HTTPException(status_code=401, detail="Invalid store sync key.")
        return record_pos_sale_event(
            db=db,
            shop_id=shop.id,
            sku=req.sku,
            qty=req.qty,
            price=req.price,
            sale_date=req.sale_date,
        )

    @application.websocket("/ws/shop")
    async def shop_websocket(websocket: WebSocket, token: str = Query(...)):
        from src.backend.security import decode_access_token

        try:
            payload = decode_access_token(token)
            shop_id = int(payload["shop_id"])
        except Exception:
            await websocket.close(code=1008)
            return
        await realtime_hub.connect(shop_id, websocket)
        try:
            while True:
                await websocket.receive_text()
        except WebSocketDisconnect:
            realtime_hub.disconnect(shop_id, websocket)

    # -----------------------------------------------------------------------
    # Drift monitoring (Phase 8)
    # -----------------------------------------------------------------------
    @application.get("/drift/latest", tags=["monitoring"])
    def get_latest_drift(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
        rep = db.scalar(
            select(DriftReport)
            .where(DriftReport.shop_id == user.shop_id)
            .order_by(DriftReport.created_at.desc(), DriftReport.id.desc())
            .limit(1)
        )
        if rep is None:
            raise HTTPException(status_code=404, detail="No drift report available yet. Run a forecast first.")
        return {
            "id": rep.id,
            "run_id": rep.run_id,
            "status": rep.status,
            "psi_score": rep.psi_score,
            "mean_shift_pct": rep.mean_shift_pct,
            "zero_rate_shift_pct": rep.zero_rate_shift_pct,
            "reference_window": rep.reference_window,
            "current_window": rep.current_window,
            "details": json.loads(rep.details_json or "{}"),
            "created_at": rep.created_at.isoformat(),
        }

    # -----------------------------------------------------------------------
    # Billing & Plans — TEST MODE ONLY (Phase 7)
    # -----------------------------------------------------------------------
    @application.get("/billing/plans", tags=["billing"])
    def billing_plans() -> dict[str, Any]:
        return {
            "payment_mode": settings.payment_mode,
            "pricing_disclaimer": "Pricing figures (₹999–₹2,999/store/mo) are assumptions to test with customers, not market rates.",
            "plans": list_plans(),
        }

    @application.get("/billing/status", tags=["billing"])
    def billing_status(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
        sub, plan = get_plan_for_shop(db, user.shop_id)
        usage = get_or_create_usage(db, user.shop_id)
        events = db.scalars(
            select(PaymentEvent)
            .where(PaymentEvent.shop_id == user.shop_id)
            .order_by(PaymentEvent.created_at.desc())
            .limit(10)
        ).all()
        return {
            "subscription": {
                "plan_code": sub.plan_code,
                "plan_name": plan.name,
                "status": sub.status,
                "store_count": sub.store_count,
                "billing_mode": sub.billing_mode,
                "trial_ends_at": sub.trial_ends_at.isoformat() if sub.trial_ends_at else None,
                "current_period_end": sub.current_period_end.isoformat() if sub.current_period_end else None,
            },
            "usage": {
                "period_ym": usage.period_ym,
                "uploads_count": usage.uploads_count,
                "uploads_limit": plan.max_uploads_per_month,
                "forecasts_count": usage.forecasts_count,
                "forecasts_limit": plan.max_forecasts_per_month,
                "unique_skus_count": usage.unique_skus_count,
                "skus_limit": plan.max_skus,
            },
            "recent_events": [
                {
                    "event_type": e.event_type,
                    "plan_code": e.plan_code,
                    "amount_inr": e.amount_inr,
                    "status": e.status,
                    "mode": e.mode,
                    "created_at": e.created_at.isoformat(),
                }
                for e in events
            ],
        }

    @application.post("/billing/test-checkout", tags=["billing"])
    def create_test_checkout(
        req: CheckoutRequest,
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> dict[str, Any]:
        return payment_provider.create_test_checkout(
            db=db,
            shop_id=user.shop_id,
            plan_code=req.plan_code,
            store_count=req.store_count,
        )

    @application.post("/billing/test-webhook-confirm", tags=["billing"])
    def confirm_test_webhook(
        req: WebhookConfirmRequest,
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> dict[str, Any]:
        return payment_provider.confirm_test_payment(
            db=db,
            shop_id=user.shop_id,
            payload=req.payload,
            signature=req.signature,
        )

    return application


app = create_app()
