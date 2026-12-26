"""Tests for shop-scoped SQL analytics reports and executive dashboard endpoints."""

from __future__ import annotations

from fastapi.testclient import TestClient


def _signup_and_headers(client: TestClient, email: str, shop_name: str) -> dict[str, str]:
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


def test_sql_analytics_and_cross_shop_isolation(api_client: TestClient) -> None:
    hdr_a = _signup_and_headers(api_client, "sql_a@example.com", "SQL Shop A")
    hdr_b = _signup_and_headers(api_client, "sql_b@example.com", "SQL Shop B")

    assert api_client.post("/data/load-demo", headers=hdr_a).status_code == 200
    assert api_client.post("/forecasts/run", headers=hdr_a, json={"horizon_days": 14}).status_code == 200

    # Summary for Shop A has revenue/units/critical counts; Shop B is all zeros
    sum_a = api_client.get("/analytics/summary", headers=hdr_a)
    assert sum_a.status_code == 200
    assert sum_a.json()["active_skus"] == 8
    assert sum_a.json()["total_revenue"] > 0
    assert sum_a.json()["total_units"] > 0

    sum_b = api_client.get("/analytics/summary", headers=hdr_b)
    assert sum_b.status_code == 200
    assert sum_b.json()["active_skus"] == 0
    assert sum_b.json()["total_units"] == 0

    # Trend and weekday pattern
    assert len(api_client.get("/analytics/daily-trend?days=30", headers=hdr_a).json()) == 30
    assert len(api_client.get("/analytics/weekday-pattern", headers=hdr_a).json()) == 7

    # All SQL reports execute cleanly for Shop A and return 0 rows for Shop B
    catalog = api_client.get("/analytics/sql-reports", headers=hdr_a).json()
    assert len(catalog) >= 7
    for spec in catalog:
        key = spec["key"]
        ra = api_client.get(f"/analytics/sql-reports/{key}", headers=hdr_a)
        assert ra.status_code == 200, f"{key}: {ra.text}"
        assert ra.json()["row_count"] > 0
        rb = api_client.get(f"/analytics/sql-reports/{key}", headers=hdr_b)
        assert rb.status_code == 200
        assert rb.json()["row_count"] == 0

    # CSV export works
    csv_resp = api_client.get("/analytics/sql-reports/category_performance/export-csv", headers=hdr_a)
    assert csv_resp.status_code == 200
    assert "text/csv" in csv_resp.headers["content-type"]
    assert "category" in csv_resp.text

    # Unknown report rejected with 404
    assert api_client.get("/analytics/sql-reports/drop_table_hack", headers=hdr_a).status_code == 404
