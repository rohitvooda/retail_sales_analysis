"""End-to-end API tests: signup -> CSV upload -> forecast -> reorder list -> CSV export -> drift."""

from __future__ import annotations

import numpy as np
import pandas as pd
from fastapi.testclient import TestClient


def _signup(client: TestClient, email: str, shop_name: str) -> dict:
    resp = client.post(
        "/auth/signup",
        json={
            "shop_name": shop_name,
            "full_name": "Owner",
            "email": email,
            "password": "Password123!",
            "default_lead_time_days": 5,
            "default_service_level": 0.90,
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _make_sales_csv_bytes(n_days: int = 75) -> bytes:
    rng = np.random.default_rng(11)
    dates = pd.date_range("2026-01-01", periods=n_days, freq="D")
    rows = []
    for sku in ("RICE-5KG", "OIL-1L"):
        for d in dates:
            rows.append(
                {
                    "sale_date": d.strftime("%Y-%m-%d"),  # alias test
                    "item_id": sku,  # alias test
                    "qty": int(rng.poisson(10)),  # alias test
                    "unit_price": 120.0,  # alias test
                    "cat_id": "GROCERY",
                }
            )
    return pd.DataFrame(rows).to_csv(index=False).encode("utf-8")


def test_full_user_journey_signup_upload_forecast_export(api_client: TestClient) -> None:
    # Health
    h = api_client.get("/health")
    assert h.status_code == 200
    assert h.json()["payment_mode"] == "test"

    # Signup + Login
    auth = _signup(api_client, "shop1@example.com", "Kirana One")
    headers = {"Authorization": f"Bearer {auth['access_token']}"}
    login = api_client.post("/auth/login", json={"email": "shop1@example.com", "password": "Password123!"})
    assert login.status_code == 200

    # Reject bad CSV (negative sales)
    bad_csv = b"date,sku,sales\n2026-01-01,A,-5\n"
    bad_resp = api_client.post(
        "/data/upload-sales",
        headers=headers,
        files={"file": ("bad.csv", bad_csv, "text/csv")},
    )
    assert bad_resp.status_code == 400
    assert "negative" in bad_resp.json()["detail"].lower()

    # Upload valid sales CSV with column aliases
    up_sales = api_client.post(
        "/data/upload-sales",
        headers=headers,
        files={"file": ("sales.csv", _make_sales_csv_bytes(), "text/csv")},
    )
    assert up_sales.status_code == 200, up_sales.text
    assert up_sales.json()["validation"]["unique_skus"] == 2

    # Upload inventory CSV
    inv_csv = b"sku,stock,incoming,lead_time\nRICE-5KG,15,5,5\nOIL-1L,150,0,4\n"
    up_inv = api_client.post(
        "/data/upload-inventory",
        headers=headers,
        files={"file": ("inv.csv", inv_csv, "text/csv")},
    )
    assert up_inv.status_code == 200, up_inv.text

    # Run forecast
    fc = api_client.post("/forecasts/run", headers=headers, json={"horizon_days": 14, "engine": "auto"})
    assert fc.status_code == 200, fc.text
    fc_data = fc.json()
    assert fc_data["reorder_count"] == 2
    assert fc_data["simulation"]["simulated"] is True

    # Reorder list
    ro = api_client.get("/reorder/latest", headers=headers)
    assert ro.status_code == 200
    items = {i["sku"]: i for i in ro.json()["items"]}
    assert items["RICE-5KG"]["order_qty"] > 0
    assert items["RICE-5KG"]["stock_source"] == "ACTUAL"
    assert items["OIL-1L"]["order_qty"] == 0

    # Export CSV
    exp = api_client.get("/reorder/export-csv", headers=headers)
    assert exp.status_code == 200
    assert "text/csv" in exp.headers["content-type"]
    assert "RICE-5KG" in exp.text
    assert "order_qty" in exp.text

    # Drift report exists
    dr = api_client.get("/drift/latest", headers=headers)
    assert dr.status_code == 200
    assert dr.json()["status"] in {"OK", "WARN", "DRIFT", "INSUFFICIENT_DATA"}
