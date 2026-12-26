"""Phase 6 security tests: prove strict multi-shop data isolation."""

from __future__ import annotations

from fastapi.testclient import TestClient


def _create_shop_and_headers(client: TestClient, email: str, shop_name: str) -> dict[str, str]:
    resp = client.post(
        "/auth/signup",
        json={
            "shop_name": shop_name,
            "full_name": f"Owner {shop_name}",
            "email": email,
            "password": "StrongPassword1!",
        },
    )
    assert resp.status_code == 201, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def test_shop_a_and_shop_b_are_strictly_isolated(api_client: TestClient) -> None:
    hdr_a = _create_shop_and_headers(api_client, "alpha@example.com", "Alpha Mart")
    hdr_b = _create_shop_and_headers(api_client, "beta@example.com", "Beta Pharmacy")

    # Seed Shop A via synthetic demo loader and run forecast
    assert api_client.post("/data/load-demo", headers=hdr_a).status_code == 200
    run_a = api_client.post("/forecasts/run", headers=hdr_a, json={"horizon_days": 14})
    assert run_a.status_code == 200, run_a.text
    run_a_id = run_a.json()["run_id"]

    # Shop B starts completely empty and cannot see ANY of Shop A's data
    assert api_client.get("/data/products", headers=hdr_b).json() == []
    assert api_client.get("/data/sales-history?sku=RICE-5KG", headers=hdr_b).json() == []
    assert api_client.get("/forecasts/runs", headers=hdr_b).json() == []
    assert api_client.get(f"/forecasts/runs/{run_a_id}/series", headers=hdr_b).status_code == 404
    assert api_client.get(f"/reorder/latest?run_id={run_a_id}", headers=hdr_b).status_code == 404
    assert api_client.get(f"/reorder/export-csv?run_id={run_a_id}", headers=hdr_b).status_code == 404
    assert api_client.get("/drift/latest", headers=hdr_b).status_code == 404

    # Shop B uploads its own SKU with identical SKU name 'RICE-5KG' — no collision or leak
    sales_b = b"date,sku,sales\n2026-06-01,RICE-5KG,77\n2026-06-02,BETA-UNIQUE,3\n"
    up_b = api_client.post(
        "/data/upload-sales",
        headers=hdr_b,
        files={"file": ("b.csv", sales_b, "text/csv")},
    )
    assert up_b.status_code == 200
    prods_a = {p["sku"] for p in api_client.get("/data/products", headers=hdr_a).json()}
    prods_b = {p["sku"] for p in api_client.get("/data/products", headers=hdr_b).json()}
    assert "BETA-UNIQUE" not in prods_a
    assert prods_b == {"RICE-5KG", "BETA-UNIQUE"}

    # Shop B deleting/resetting its data must NOT touch Shop A
    assert api_client.delete("/data/reset", headers=hdr_b).status_code == 200
    assert api_client.get("/data/products", headers=hdr_b).json() == []
    assert len(api_client.get("/data/products", headers=hdr_a).json()) == len(prods_a)
    assert api_client.get(f"/reorder/latest?run_id={run_a_id}", headers=hdr_a).status_code == 200


def test_unauthenticated_requests_rejected(api_client: TestClient) -> None:
    assert api_client.get("/data/products").status_code == 401
    assert api_client.get("/reorder/latest").status_code == 401
    assert api_client.get("/billing/status").status_code == 401
