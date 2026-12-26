"""APScheduler daily automated forecast runner across eligible shops."""

from __future__ import annotations

import logging

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from sqlalchemy import func, select

from src.backend.config import get_settings
from src.backend.database import SessionLocal
from src.backend.models import SalesRecord, Shop
from src.backend.services import run_shop_forecast_pipeline

logger = logging.getLogger(__name__)
_scheduler: BackgroundScheduler | None = None


def run_scheduled_forecasts_once() -> dict[str, int]:
    """Iterate active shops with >= 14 days of sales data and refresh forecasts."""
    succeeded = 0
    skipped = 0
    failed = 0
    db = SessionLocal()
    try:
        shops = db.scalars(select(Shop)).all()
        for shop in shops:
            days = (
                db.scalar(
                    select(func.count(func.distinct(SalesRecord.date))).where(
                        SalesRecord.shop_id == shop.id
                    )
                )
                or 0
            )
            if days < 14:
                skipped += 1
                continue
            try:
                run_shop_forecast_pipeline(db, shop_id=shop.id)
                succeeded += 1
                logger.info("Scheduled forecast completed", extra={"shop_id": shop.id, "event": "scheduler_ok"})
            except Exception:
                db.rollback()
                failed += 1
                logger.exception("Scheduled forecast failed", extra={"shop_id": shop.id, "event": "scheduler_fail"})
    finally:
        db.close()
    return {"succeeded": succeeded, "skipped": skipped, "failed": failed}


def start_scheduler() -> BackgroundScheduler | None:
    global _scheduler
    settings = get_settings()
    if not settings.enable_scheduler:
        logger.info("Background scheduler disabled (ENABLE_SCHEDULER=false).")
        return None
    if _scheduler is not None and _scheduler.running:
        return _scheduler

    _scheduler = BackgroundScheduler()
    _scheduler.add_job(
        run_scheduled_forecasts_once,
        trigger=CronTrigger(hour=settings.scheduler_cron_hour, minute=settings.scheduler_cron_minute),
        id="daily_shop_forecasts",
        replace_existing=True,
    )
    _scheduler.start()
    logger.info(
        "Background scheduler started",
        extra={"event": "scheduler_started"},
    )
    return _scheduler


def stop_scheduler() -> None:
    global _scheduler
    if _scheduler is not None and _scheduler.running:
        _scheduler.shutdown(wait=False)
        _scheduler = None
