"""CSV upload parsing and strict validation with flexible customer column aliases."""

from __future__ import annotations

import io
from typing import Any

import pandas as pd

SALES_ALIASES = {
    "sku": ["sku", "item_id", "product_id", "product_code", "item"],
    "date": ["date", "sale_date", "order_date", "day"],
    "sales": ["sales", "qty", "quantity", "quantiy", "units", "units_sold"],
    "price": ["price", "sell_price", "unit_price", "price_per_unit", "mrp"],
    "category": ["category", "cat_id", "dept", "department", "group"],
    "name": ["name", "product_name", "item_name", "description"],
    "is_event": ["is_event", "is_holiday", "holiday", "festival", "promo"],
    "snap": ["snap", "snap_ca", "promotion_flag"],
    "unit_cost": ["unit_cost", "cost", "cogs"],
    "lead_time_days": ["lead_time_days", "lead_time", "supplier_lead_time"],
}

INVENTORY_ALIASES = {
    "sku": ["sku", "item_id", "product_id", "product_code", "item"],
    "on_hand": ["on_hand", "stock", "qty_on_hand", "current_stock", "available_qty"],
    "on_order": ["on_order", "in_transit", "qty_on_order", "incoming", "po_qty"],
    "lead_time_days": ["lead_time_days", "lead_time", "supplier_lead_time"],
    "moq": ["moq", "min_order_qty", "minimum_order_qty"],
    "pack_size": ["pack_size", "case_pack", "pack"],
    "unit_cost": ["unit_cost", "cost", "purchase_price"],
    "as_of_date": ["as_of_date", "date", "snapshot_date"],
}


def _apply_aliases(df: pd.DataFrame, aliases: dict[str, list[str]]) -> pd.DataFrame:
    lower_cols = {c.strip().lower(): c for c in df.columns}
    rename: dict[str, str] = {}
    for canonical, candidates in aliases.items():
        if canonical in df.columns:
            continue
        for cand in candidates:
            if cand in lower_cols:
                rename[lower_cols[cand]] = canonical
                break
    out = df.rename(columns=rename)
    out.columns = [c.strip() for c in out.columns]
    return out


def parse_and_validate_sales_csv(raw_bytes: bytes, max_mb: int = 25) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Validate uploaded sales CSV and return normalized DataFrame + validation report."""
    if len(raw_bytes) == 0:
        raise ValueError("Uploaded CSV file is empty.")
    if len(raw_bytes) > max_mb * 1024 * 1024:
        raise ValueError(f"File exceeds maximum allowed size of {max_mb} MB.")

    try:
        df = pd.read_csv(io.BytesIO(raw_bytes))
    except Exception as exc:
        raise ValueError(f"Could not parse CSV: {exc}") from exc

    if df.empty:
        raise ValueError("CSV contains headers but zero data rows.")

    df = _apply_aliases(df, SALES_ALIASES)
    missing = [c for c in ("sku", "date", "sales") if c not in df.columns]
    if missing:
        raise ValueError(
            f"Sales CSV missing required column(s): {missing}. "
            "Expected columns like: date, sku, sales (optional: price, category, is_event)."
        )

    warnings: list[str] = []
    df["sku"] = df["sku"].astype(str).str.strip()
    if (df["sku"] == "").any() or (df["sku"].str.lower() == "nan").any():
        bad = int(((df["sku"] == "") | (df["sku"].str.lower() == "nan")).sum())
        raise ValueError(f"Sales CSV has {bad} row(s) with empty SKU values.")

    parsed_dates = pd.to_datetime(df["date"], errors="coerce")
    bad_dates = int(parsed_dates.isna().sum())
    if bad_dates > 0:
        raise ValueError(f"Sales CSV has {bad_dates} row(s) with unparseable dates.")
    df["date"] = parsed_dates.dt.date

    parsed_sales = pd.to_numeric(df["sales"], errors="coerce")
    bad_sales = int(parsed_sales.isna().sum())
    if bad_sales > 0:
        raise ValueError(f"Sales CSV has {bad_sales} row(s) with non-numeric sales values.")
    if (parsed_sales < 0).any():
        neg = int((parsed_sales < 0).sum())
        raise ValueError(f"Sales CSV has {neg} row(s) with negative sales values.")
    df["sales"] = parsed_sales.astype(float)

    # Aggregate duplicate (sku, date) rows cleanly (common in POS transaction exports!)
    dup_count = int(df.duplicated(subset=["sku", "date"]).sum())
    agg_dict: dict[str, str] = {"sales": "sum"}

    if "price" in df.columns:
        df["price"] = pd.to_numeric(df["price"], errors="coerce")
        if (df["price"].dropna() < 0).any():
            raise ValueError("Sales CSV contains negative prices.")
        agg_dict["price"] = "mean"
    else:
        df["price"] = None

    if "category" in df.columns:
        df["category"] = df["category"].fillna("GENERAL").astype(str).str.strip().replace("", "GENERAL")
        agg_dict["category"] = "first"
    else:
        df["category"] = "GENERAL"

    for flag in ("is_event", "snap"):
        if flag in df.columns:
            df[flag] = (pd.to_numeric(df[flag], errors="coerce").fillna(0) > 0).astype(int)
            agg_dict[flag] = "max"
        else:
            df[flag] = 0

    if "unit_cost" in df.columns:
        df["unit_cost"] = pd.to_numeric(df["unit_cost"], errors="coerce")
        agg_dict["unit_cost"] = "mean"
    if "lead_time_days" in df.columns:
        df["lead_time_days"] = pd.to_numeric(df["lead_time_days"], errors="coerce")
        agg_dict["lead_time_days"] = "max"
    if "name" in df.columns:
        df["name"] = df["name"].astype(str).str.strip()
        agg_dict["name"] = "first"

    if dup_count > 0:
        warnings.append(
            f"Aggregated {dup_count} duplicate (sku, date) transaction row(s) into daily totals."
        )
        df = df.groupby(["sku", "date"], as_index=False).agg(agg_dict)
        for c in ("price", "category", "is_event", "snap"):
            if c not in df.columns:
                df[c] = "GENERAL" if c == "category" else (None if c == "price" else 0)

    report = {
        "rows_ingested": int(len(df)),
        "unique_skus": int(df["sku"].nunique()),
        "date_min": str(min(df["date"])),
        "date_max": str(max(df["date"])),
        "duplicates_aggregated": dup_count,
        "warnings": warnings,
    }
    return df, report


def parse_and_validate_inventory_csv(raw_bytes: bytes, max_mb: int = 25) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Validate uploaded current-stock CSV and return normalized DataFrame + report."""
    if len(raw_bytes) == 0:
        raise ValueError("Uploaded inventory CSV file is empty.")
    if len(raw_bytes) > max_mb * 1024 * 1024:
        raise ValueError(f"File exceeds maximum allowed size of {max_mb} MB.")

    try:
        df = pd.read_csv(io.BytesIO(raw_bytes))
    except Exception as exc:
        raise ValueError(f"Could not parse inventory CSV: {exc}") from exc

    if df.empty:
        raise ValueError("Inventory CSV contains zero data rows.")

    df = _apply_aliases(df, INVENTORY_ALIASES)
    missing = [c for c in ("sku", "on_hand") if c not in df.columns]
    if missing:
        raise ValueError(
            f"Inventory CSV missing required column(s): {missing}. "
            "Expected columns like: sku, on_hand, on_order, lead_time_days."
        )

    df["sku"] = df["sku"].astype(str).str.strip()
    if (df["sku"] == "").any():
        raise ValueError("Inventory CSV contains empty SKU values.")

    df["on_hand"] = pd.to_numeric(df["on_hand"], errors="coerce")
    if df["on_hand"].isna().any() or (df["on_hand"] < 0).any():
        raise ValueError("Inventory CSV 'on_hand' must be non-negative numbers.")

    if "on_order" in df.columns:
        df["on_order"] = pd.to_numeric(df["on_order"], errors="coerce").fillna(0.0)
        if (df["on_order"] < 0).any():
            raise ValueError("Inventory CSV 'on_order' must be non-negative.")
    else:
        df["on_order"] = 0.0

    for col, default in (("lead_time_days", None), ("moq", None), ("pack_size", None), ("unit_cost", None)):
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")
        else:
            df[col] = default

    warnings: list[str] = []
    if df.duplicated(subset=["sku"]).any():
        dups = int(df.duplicated(subset=["sku"]).sum())
        warnings.append(f"Kept last snapshot for {dups} duplicate SKU row(s).")
        df = df.drop_duplicates(subset=["sku"], keep="last")

    report = {
        "rows_ingested": int(len(df)),
        "unique_skus": int(df["sku"].nunique()),
        "warnings": warnings,
    }
    return df, report
