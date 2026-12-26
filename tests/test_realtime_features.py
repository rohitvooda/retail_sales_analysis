"""Tests for real-time features: live stock adjust, POS sync, POs, budget, expiry, alerts & pulse."""

from __future__ import annotations

from datetime import date, timedelta

from fastapi.testclient import TestClient


def _signup(client: TestClient, email: str, shop_name: str) -> dict[str, str]:
    resp = client.post(
        "/auth/signup",
        json={
            "shop_name": shop_name,
            "full_name": "Owner",
            "email": email,
            "password": "Password123!",
        },
    )
    assert resp.status_code == 201, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def test_realtime_features_and_shop_isolation(api_client: TestClient) -> None:
    hdr_a = _signup(api_client, "rt_a@example.com", "Realtime Kirana A")
    hdr_b = _signup(api_client, "rt_b@example.com", "Realtime Kirana B")

    assert api_client.post("/data/load-demo", headers=hdr_a).status_code == 200
    assert api_client.post("/forecasts/run", headers=hdr_a, json={"horizon_days": 14}).status_code == 200

    # 1. PWA manifest serves cleanly
    mf = api_client.get("/manifest.json")
    assert mf.status_code == 200
    assert mf.json()["short_name"] == "ShelfSense"

    # 2. Live stock adjustment updates PostgreSQL/DB & recalculates order_qty
    before = {i["sku"]: i for i in api_client.get("/reorder/latest", headers=hdr_a).json()["items"]}
    milk_before = before["MILK-1L"]["on_hand"]
    adj = api_client.patch("/inventory/MILK-1L/adjust", headers=hdr_a, json={"delta": 100})
    assert adj.status_code == 200
    assert adj.json()["on_hand"] == milk_before + 100
    assert adj.json()["order_qty"] == 0

    # Push stock to 0 -> triggers CRITICAL low-stock alert
    adj_low = api_client.patch("/inventory/MILK-1L/adjust", headers=hdr_a, json={"on_hand": 0})
    assert adj_low.status_code == 200
    assert adj_low.json()["urgency"] == "CRITICAL"
    assert adj_low.json()["order_qty"] > 0

    # 3. Supplier Purchase Orders + WhatsApp link
    po = api_client.get("/orders/purchase-orders", headers=hdr_a)
    assert po.status_code == 200
    assert len(po.json()["suppliers"]) >= 1
    assert "https://wa.me/" in po.json()["suppliers"][0]["whatsapp_url"]
    assert api_client.get("/orders/purchase-orders", headers=hdr_b).json()["suppliers"] == []

    # 4. Budget planner splits buy_now vs defer
    bp = api_client.get("/orders/budget-plan?budget_inr=5000", headers=hdr_a)
    assert bp.status_code == 200
    assert bp.json()["spent_inr"] <= 5000.0
    assert len(bp.json()["buy_now"]) + len(bp.json()["defer"]) >= 1

    # 5. Expiry batch tracking + isolation
    exp_date = str(date.today() + timedelta(days=10))
    b_res = api_client.post(
        "/batches",
        headers=hdr_a,
        json={"sku": "PARA-500", "batch_code": "TST-01", "quantity": 12, "expiry_date": exp_date},
    )
    assert b_res.status_code == 201
    bid = b_res.json()["id"]
    assert len(api_client.get("/batches", headers=hdr_a).json()) >= 1
    # Shop B cannot see or delete Shop A's batch
    assert api_client.get("/batches", headers=hdr_b).json() == []
    assert api_client.delete(f"/batches/{bid}", headers=hdr_b).status_code == 404

    # 6. Live pulse + festivals + weather update
    assert api_client.patch("/shop/settings", headers=hdr_a, json={"weather_condition": "rainy"}).status_code == 200
    pulse = api_client.get("/analytics/live-pulse", headers=hdr_a)
    assert pulse.status_code == 200
    assert pulse.json()["has_data"] is True
    assert pulse.json()["weather"]["condition"] == "rainy"

    # 7. Alerts & morning digest
    alerts = api_client.get("/alerts", headers=hdr_a).json()
    assert len(alerts) >= 1
    assert api_client.get("/alerts", headers=hdr_b).json() == []
    dg = api_client.post("/alerts/generate-digest", headers=hdr_a)
    assert dg.status_code == 200
    assert "https://wa.me/" in dg.json()["whatsapp_share_url"]
    assert api_client.post("/alerts/mark-all-read", headers=hdr_a).status_code == 200

    # 8. POS webhook key rotation & live sale deduction
    key_resp = api_client.post("/integrations/pos-key/rotate", headers=hdr_a)
    assert key_resp.status_code == 200
    sync_key = key_resp.json()["sync_key"]

    # Bad key rejected
    assert (
        api_client.post(
            "/integrations/pos-sale",
            headers={"X-Shop-Key": "wrong_key"},
            json={"sku": "RICE-5KG", "qty": 2},
        ).status_code
        == 401
    )

    # Valid sale event deducts stock
    on_hand_before = {i["sku"]: i["on_hand"] for i in api_client.get("/reorder/latest", headers=hdr_a).json()["items"]}["RICE-5KG"]
    pos_ok = api_client.post(
        "/integrations/pos-sale",
        headers={"X-Shop-Key": sync_key},
        json={"sku": "RICE-5KG", "qty": 3, "price": 420.0},
    )
    assert pos_ok.status_code == 200
    assert pos_ok.json()["on_hand"] == max(0.0, on_hand_before - 3)
