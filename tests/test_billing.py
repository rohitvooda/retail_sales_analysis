"""Phase 7 tests: subscription plans, usage limits, test-mode payments & live-mode guard."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from src.backend.config import Settings


def _signup(client: TestClient, email: str) -> tuple[dict[str, str], int]:
    resp = client.post(
        "/auth/signup",
        json={
            "shop_name": "Test Billing Shop",
            "full_name": "Owner",
            "email": email,
            "password": "Password123!",
        },
    )
    assert resp.status_code == 201
    data = resp.json()
    return {"Authorization": f"Bearer {data['access_token']}"}, data["shop"]["id"]


def test_plans_and_sku_usage_limit_enforced(api_client: TestClient) -> None:
    plans_resp = api_client.get("/billing/plans")
    assert plans_resp.status_code == 200
    assert plans_resp.json()["payment_mode"] == "test"
    codes = {p["code"] for p in plans_resp.json()["plans"]}
    assert codes == {"starter", "growth", "pro"}

    headers, _ = _signup(api_client, "limit@example.com")
    # Starter allows max 100 SKUs -> uploading 105 SKUs must be blocked with 402
    rows = ["date,sku,sales"] + [f"2026-01-01,SKU_{i},1" for i in range(105)]
    csv_bytes = "\n".join(rows).encode("utf-8")
    resp = api_client.post(
        "/data/upload-sales",
        headers=headers,
        files={"file": ("many.csv", csv_bytes, "text/csv")},
    )
    assert resp.status_code == 402
    assert "SKU limit exceeded" in resp.json()["detail"]


def test_test_mode_checkout_and_hmac_webhook_upgrade(api_client: TestClient) -> None:
    headers_a, _ = _signup(api_client, "pay_a@example.com")
    headers_b, _ = _signup(api_client, "pay_b@example.com")

    chk = api_client.post(
        "/billing/test-checkout",
        headers=headers_a,
        json={"plan_code": "growth", "store_count": 2},
    )
    assert chk.status_code == 200
    body = chk.json()
    assert body["mode"] == "test"
    assert body["amount_inr"] == 1999 * 2
    sig = body.pop("test_webhook_signature")

    # Tampered signature rejected
    bad = api_client.post(
        "/billing/test-webhook-confirm",
        headers=headers_a,
        json={"payload": body, "signature": "deadbeef"},
    )
    assert bad.status_code == 400

    # Cross-shop webhook replay rejected
    cross = api_client.post(
        "/billing/test-webhook-confirm",
        headers=headers_b,
        json={"payload": body, "signature": sig},
    )
    assert cross.status_code == 403

    # Valid signature upgrades Shop A to growth
    ok = api_client.post(
        "/billing/test-webhook-confirm",
        headers=headers_a,
        json={"payload": body, "signature": sig},
    )
    assert ok.status_code == 200
    assert ok.json()["plan_code"] == "growth"
    assert ok.json()["mode"] == "test"

    # Now Shop A can upload 105 SKUs cleanly
    rows = ["date,sku,sales"] + [f"2026-01-01,SKU_{i},1" for i in range(105)]
    up_ok = api_client.post(
        "/data/upload-sales",
        headers=headers_a,
        files={"file": ("many.csv", "\n".join(rows).encode("utf-8"), "text/csv")},
    )
    assert up_ok.status_code == 200


def test_live_payment_mode_blocked_by_default() -> None:
    s = Settings(payment_mode="live", allow_live_payments=False)
    with pytest.raises(RuntimeError, match="Live payment mode is blocked"):
        s.validate_payment_mode()
