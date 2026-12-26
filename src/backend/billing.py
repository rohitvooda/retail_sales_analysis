"""Phase 7: Subscription plans, usage limits, and test-mode-only payment provider.

NOTE: Prices below (₹999 / ₹1,999 / ₹2,999 per store/month) are pricing assumptions
to test with customers, NOT validated market rates.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from src.backend.config import get_settings
from src.backend.models import PaymentEvent, Product, Subscription, UsageRecord


@dataclass(frozen=True)
class PlanSpec:
    code: str
    name: str
    price_inr_per_store_month: int
    suggested_setup_fee_inr: int
    max_skus: int
    max_uploads_per_month: int
    max_forecasts_per_month: int
    max_stores: int
    max_users: int
    pricing_note: str = "Pricing assumption to validate with customers, not a market rate."


PLANS: dict[str, PlanSpec] = {
    "starter": PlanSpec(
        code="starter",
        name="Starter",
        price_inr_per_store_month=999,
        suggested_setup_fee_inr=1999,
        max_skus=100,
        max_uploads_per_month=10,
        max_forecasts_per_month=30,
        max_stores=1,
        max_users=2,
    ),
    "growth": PlanSpec(
        code="growth",
        name="Growth",
        price_inr_per_store_month=1999,
        suggested_setup_fee_inr=4999,
        max_skus=1000,
        max_uploads_per_month=60,
        max_forecasts_per_month=120,
        max_stores=3,
        max_users=5,
    ),
    "pro": PlanSpec(
        code="pro",
        name="Pro",
        price_inr_per_store_month=2999,
        suggested_setup_fee_inr=9999,
        max_skus=10000,
        max_uploads_per_month=500,
        max_forecasts_per_month=500,
        max_stores=10,
        max_users=25,
    ),
}


def list_plans() -> list[dict[str, Any]]:
    return [asdict(p) for p in PLANS.values()]


def current_period_ym() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m")


def get_or_create_subscription(db: Session, shop_id: int) -> Subscription:
    sub = db.scalar(select(Subscription).where(Subscription.shop_id == shop_id))
    if sub is None:
        now = datetime.now(timezone.utc)
        sub = Subscription(
            shop_id=shop_id,
            plan_code="starter",
            status="trialing",
            store_count=1,
            billing_mode="test",
            trial_ends_at=now + timedelta(days=42),  # 6-week pilot trial
            current_period_end=now + timedelta(days=42),
        )
        db.add(sub)
        db.flush()
    return sub


def get_or_create_usage(db: Session, shop_id: int, period_ym: str | None = None) -> UsageRecord:
    ym = period_ym or current_period_ym()
    rec = db.scalar(
        select(UsageRecord).where(UsageRecord.shop_id == shop_id, UsageRecord.period_ym == ym)
    )
    if rec is None:
        rec = UsageRecord(shop_id=shop_id, period_ym=ym, uploads_count=0, forecasts_count=0, unique_skus_count=0)
        db.add(rec)
        db.flush()
    return rec


def get_plan_for_shop(db: Session, shop_id: int) -> tuple[Subscription, PlanSpec]:
    sub = get_or_create_subscription(db, shop_id)
    plan = PLANS.get(sub.plan_code, PLANS["starter"])
    return sub, plan


def enforce_upload_limits(db: Session, shop_id: int, incoming_skus: set[str]) -> None:
    _, plan = get_plan_for_shop(db, shop_id)
    usage = get_or_create_usage(db, shop_id)

    if usage.uploads_count >= plan.max_uploads_per_month:
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail=(
                f"Monthly upload limit reached for plan '{plan.name}' "
                f"({usage.uploads_count}/{plan.max_uploads_per_month}). Upgrade plan to continue."
            ),
        )

    existing_skus = set(
        db.scalars(select(Product.sku).where(Product.shop_id == shop_id)).all()
    )
    projected_total = len(existing_skus | incoming_skus)
    if projected_total > plan.max_skus:
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail=(
                f"SKU limit exceeded for plan '{plan.name}' "
                f"({projected_total}/{plan.max_skus} SKUs). Upgrade plan to upload more products."
            ),
        )


def enforce_forecast_limits(db: Session, shop_id: int) -> None:
    _, plan = get_plan_for_shop(db, shop_id)
    usage = get_or_create_usage(db, shop_id)
    if usage.forecasts_count >= plan.max_forecasts_per_month:
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail=(
                f"Monthly forecast limit reached for plan '{plan.name}' "
                f"({usage.forecasts_count}/{plan.max_forecasts_per_month}). Upgrade plan to continue."
            ),
        )


def record_upload_usage(db: Session, shop_id: int) -> None:
    usage = get_or_create_usage(db, shop_id)
    usage.uploads_count += 1
    sku_count = db.scalar(select(func.count(Product.id)).where(Product.shop_id == shop_id)) or 0
    usage.unique_skus_count = int(sku_count)


def record_forecast_usage(db: Session, shop_id: int) -> None:
    usage = get_or_create_usage(db, shop_id)
    usage.forecasts_count += 1


class TestModePaymentProvider:
    """Mock payment provider strictly restricted to TEST mode (zero real charges)."""

    provider_name = "mock_test_provider"

    def _ensure_test_mode(self) -> None:
        settings = get_settings()
        if settings.payment_mode.lower() != "test":
            raise RuntimeError("TestModePaymentProvider cannot run outside PAYMENT_MODE=test.")

    def create_test_checkout(
        self,
        db: Session,
        shop_id: int,
        plan_code: str,
        store_count: int = 1,
    ) -> dict[str, Any]:
        self._ensure_test_mode()
        if plan_code not in PLANS:
            raise HTTPException(status_code=400, detail=f"Unknown plan '{plan_code}'.")
        if store_count < 1:
            raise HTTPException(status_code=400, detail="store_count must be >= 1.")

        plan = PLANS[plan_code]
        if store_count > plan.max_stores:
            raise HTTPException(
                status_code=400,
                detail=f"Plan '{plan.name}' supports at most {plan.max_stores} store(s).",
            )

        amount_inr = plan.price_inr_per_store_month * store_count
        ref = f"test_chk_{secrets.token_hex(8)}"
        payload = {
            "checkout_id": ref,
            "shop_id": shop_id,
            "plan_code": plan_code,
            "store_count": store_count,
            "amount_inr": amount_inr,
            "currency": "INR",
            "mode": "test",
            "note": "TEST MODE ONLY — no real money charged.",
        }
        event = PaymentEvent(
            shop_id=shop_id,
            provider=self.provider_name,
            mode="test",
            event_type="checkout.created",
            plan_code=plan_code,
            amount_inr=amount_inr,
            currency="INR",
            external_ref=ref,
            status="pending",
            payload_json=json.dumps(payload),
        )
        db.add(event)
        db.commit()

        # Produce an HMAC signature so the caller/test can simulate a verified webhook
        sig = sign_test_webhook(payload)
        return {**payload, "test_webhook_signature": sig}

    def confirm_test_payment(
        self,
        db: Session,
        shop_id: int,
        payload: dict[str, Any],
        signature: str,
    ) -> dict[str, Any]:
        self._ensure_test_mode()
        if not verify_test_webhook(payload, signature):
            raise HTTPException(status_code=400, detail="Invalid test webhook signature.")

        if int(payload.get("shop_id", -1)) != shop_id:
            raise HTTPException(status_code=403, detail="Webhook shop_id does not match authenticated shop.")

        plan_code = str(payload.get("plan_code", ""))
        if plan_code not in PLANS:
            raise HTTPException(status_code=400, detail=f"Unknown plan '{plan_code}'.")

        store_count = max(1, int(payload.get("store_count", 1)))
        amount_inr = int(payload.get("amount_inr", PLANS[plan_code].price_inr_per_store_month * store_count))
        evt_ref = f"test_paid_{payload.get('checkout_id', secrets.token_hex(6))}"

        existing = db.scalar(select(PaymentEvent).where(PaymentEvent.external_ref == evt_ref))
        if existing is None:
            db.add(
                PaymentEvent(
                    shop_id=shop_id,
                    provider=self.provider_name,
                    mode="test",
                    event_type="payment.succeeded",
                    plan_code=plan_code,
                    amount_inr=amount_inr,
                    currency="INR",
                    external_ref=evt_ref,
                    status="succeeded",
                    payload_json=json.dumps(payload),
                )
            )

        sub = get_or_create_subscription(db, shop_id)
        sub.plan_code = plan_code
        sub.store_count = store_count
        sub.status = "active"
        sub.billing_mode = "test"
        sub.current_period_end = datetime.now(timezone.utc) + timedelta(days=30)
        db.commit()
        db.refresh(sub)

        return {
            "status": "succeeded",
            "mode": "test",
            "plan_code": sub.plan_code,
            "store_count": sub.store_count,
            "subscription_status": sub.status,
            "current_period_end": sub.current_period_end.isoformat() if sub.current_period_end else None,
            "note": "TEST MODE ONLY — subscription updated without charging real money.",
        }


def sign_test_webhook(payload: dict[str, Any]) -> str:
    secret = get_settings().resolved_webhook_secret().encode("utf-8")
    body = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hmac.new(secret, body, hashlib.sha256).hexdigest()


def verify_test_webhook(payload: dict[str, Any], signature: str) -> bool:
    expected = sign_test_webhook(payload)
    return hmac.compare_digest(expected, signature)
