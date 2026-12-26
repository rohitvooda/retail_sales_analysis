"""Phase 1: Load, filter, reshape, validate, and merge Kaggle M5 CSVs for one store.

Expected input files in --data-dir (default: ./data):
  - calendar.csv
  - sell_prices.csv
  - sales_train_evaluation.csv  (preferred) OR  sales_train_validation.csv

Usage:
    python prepare.py --data-dir ./data --store CA_1 --output-dir ./artifacts/data
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

ID_COLUMNS = ["id", "item_id", "dept_id", "cat_id", "store_id", "state_id"]
REQUIRED_CALENDAR_COLS = [
    "date",
    "wm_yr_wk",
    "wday",
    "month",
    "year",
    "d",
    "event_name_1",
    "event_type_1",
    "event_name_2",
    "event_type_2",
]
REQUIRED_PRICE_COLS = ["store_id", "item_id", "wm_yr_wk", "sell_price"]
STORE_TO_SNAP = {"CA": "snap_CA", "TX": "snap_TX", "WI": "snap_WI"}


def find_m5_files(data_dir: Path) -> dict[str, Path]:
    """Locate required M5 CSV files and raise a clear error if any are missing."""
    calendar_path = data_dir / "calendar.csv"
    prices_path = data_dir / "sell_prices.csv"
    eval_path = data_dir / "sales_train_evaluation.csv"
    val_path = data_dir / "sales_train_validation.csv"

    sales_path = eval_path if eval_path.exists() else val_path

    missing: list[str] = []
    if not calendar_path.exists():
        missing.append("calendar.csv")
    if not prices_path.exists():
        missing.append("sell_prices.csv")
    if not sales_path.exists():
        missing.append("sales_train_evaluation.csv (or sales_train_validation.csv)")

    if missing:
        raise FileNotFoundError(
            f"Missing required M5 file(s) in '{data_dir.resolve()}': "
            f"{', '.join(missing)}. "
            "Place the Kaggle M5 CSV files in ./data and rerun `python prepare.py`."
        )

    return {
        "calendar": calendar_path,
        "prices": prices_path,
        "sales": sales_path,
    }


def _validate_columns(df: pd.DataFrame, required: list[str], name: str) -> None:
    missing = [c for c in required if c not in df.columns]
    if missing:
        raise ValueError(f"{name} is missing required column(s): {missing}")


def _state_from_store(store_id: str) -> str:
    prefix = store_id.split("_")[0].upper()
    if prefix not in STORE_TO_SNAP:
        raise ValueError(
            f"Unsupported store_id '{store_id}'. Expected prefix in {sorted(STORE_TO_SNAP)}."
        )
    return prefix


def _has_parquet_engine() -> bool:
    return (
        importlib.util.find_spec("pyarrow") is not None
        or importlib.util.find_spec("fastparquet") is not None
    )


def prepare_m5_store(
    data_dir: Path,
    output_dir: Path,
    store_id: str = "CA_1",
    trim_prelaunch: bool = True,
    output_format: str = "auto",
) -> dict[str, Any]:
    """Load, filter, reshape, merge, validate, and save M5 data for a single store."""
    files = find_m5_files(data_dir)
    state = _state_from_store(store_id)
    snap_col = STORE_TO_SNAP[state]

    # 1. Load calendar
    calendar = pd.read_csv(files["calendar"])
    _validate_columns(calendar, REQUIRED_CALENDAR_COLS + [snap_col], files["calendar"].name)
    cal_keep = REQUIRED_CALENDAR_COLS + [snap_col]
    calendar = calendar[cal_keep].copy()
    calendar["date"] = pd.to_datetime(calendar["date"])
    calendar["wm_yr_wk"] = calendar["wm_yr_wk"].astype("int32")
    calendar["wday"] = calendar["wday"].astype("int8")
    calendar["month"] = calendar["month"].astype("int8")
    calendar["year"] = calendar["year"].astype("int16")
    calendar = calendar.rename(columns={snap_col: "snap"})
    calendar["snap"] = calendar["snap"].astype("int8")
    for event_col in ["event_name_1", "event_type_1", "event_name_2", "event_type_2"]:
        calendar[event_col] = calendar[event_col].fillna("None").astype("category")

    # 2. Load sales and filter to target store BEFORE melting
    sales_wide = pd.read_csv(files["sales"])
    _validate_columns(sales_wide, ID_COLUMNS, files["sales"].name)
    day_cols = [c for c in sales_wide.columns if c.startswith("d_") and c[2:].isdigit()]
    if not day_cols:
        raise ValueError(f"{files['sales'].name} contains no 'd_*' day columns.")
    day_cols.sort(key=lambda c: int(c[2:]))

    store_sales = sales_wide.loc[sales_wide["store_id"] == store_id, ID_COLUMNS + day_cols].copy()
    if store_sales.empty:
        available = sorted(sales_wide["store_id"].dropna().unique().tolist())
        raise ValueError(f"Store '{store_id}' not found in {files['sales'].name}. Available: {available}")

    raw_item_count = int(store_sales["item_id"].nunique())
    raw_day_count = len(day_cols)

    # 3. Reshape wide -> long
    long_df = store_sales.melt(
        id_vars=ID_COLUMNS,
        value_vars=day_cols,
        var_name="d",
        value_name="sales",
    )
    del sales_wide, store_sales

    if long_df["sales"].isna().any():
        missing_sales = int(long_df["sales"].isna().sum())
        raise ValueError(f"Found {missing_sales} missing sales values for store '{store_id}'.")

    long_df["sales"] = long_df["sales"].astype("int32")
    if (long_df["sales"] < 0).any():
        raise ValueError("Sales contain negative values; expected non-negative unit counts.")

    # 4. Merge calendar (many-to-one on d)
    df = long_df.merge(calendar, on="d", how="left", validate="many_to_one")
    del long_df
    if df["date"].isna().any():
        unmatched = int(df["date"].isna().sum())
        raise ValueError(f"{unmatched} sales rows failed to match calendar.csv on column 'd'.")

    # 5. Load sell_prices filtered to target store & merge (many-to-one)
    prices = pd.read_csv(files["prices"])
    _validate_columns(prices, REQUIRED_PRICE_COLS, files["prices"].name)
    prices = prices.loc[prices["store_id"] == store_id, REQUIRED_PRICE_COLS].copy()
    prices["wm_yr_wk"] = prices["wm_yr_wk"].astype("int32")
    prices["sell_price"] = prices["sell_price"].astype("float32")
    if prices.duplicated(subset=["store_id", "item_id", "wm_yr_wk"]).any():
        raise ValueError("sell_prices.csv has duplicate (store_id, item_id, wm_yr_wk) rows.")

    df = df.merge(
        prices,
        on=["store_id", "item_id", "wm_yr_wk"],
        how="left",
        validate="many_to_one",
    )
    del prices

    # 6. Sort deterministically for causal operations
    df = df.sort_values(["item_id", "date"], kind="mergesort").reset_index(drop=True)

    # Record pre-trim counts and price missingness
    rows_before_trim = int(len(df))
    has_price_ever = df["sell_price"].notna().groupby(df["item_id"], observed=True).cumsum() > 0
    prelaunch_rows = int((~has_price_ever).sum())

    if trim_prelaunch:
        df = df.loc[has_price_ever].reset_index(drop=True)

    # Flag missing prices before strictly causal forward-fill (no bfill -> zero leakage)
    df["price_was_missing"] = df["sell_price"].isna()
    mid_history_missing_prices = int(df["price_was_missing"].sum())
    if mid_history_missing_prices > 0:
        df["sell_price"] = df.groupby("item_id", observed=True)["sell_price"].ffill()

    # Numeric day index (e.g. d_1913 -> 1913)
    df["d_num"] = df["d"].str.slice(2).astype("int16")

    # Compact dtypes
    for col in ["id", "item_id", "dept_id", "cat_id", "store_id", "state_id", "d"]:
        df[col] = df[col].astype("category")

    # 7. Final integrity checks
    if df.duplicated(subset=["store_id", "item_id", "date"]).any():
        raise ValueError("Merged dataset contains duplicate (store_id, item_id, date) rows.")

    # 8. Persist dataset + profile summary
    output_dir.mkdir(parents=True, exist_ok=True)
    chosen_format = output_format
    if chosen_format == "auto":
        chosen_format = "parquet" if _has_parquet_engine() else "csv.gz"

    if chosen_format == "parquet":
        if not _has_parquet_engine():
            raise RuntimeError("Parquet requested but neither pyarrow nor fastparquet is installed.")
        out_path = output_dir / f"m5_{store_id.lower()}.parquet"
        df.to_parquet(out_path, index=False)
    elif chosen_format == "csv.gz":
        out_path = output_dir / f"m5_{store_id.lower()}.csv.gz"
        df.to_csv(out_path, index=False, compression="gzip")
    elif chosen_format == "csv":
        out_path = output_dir / f"m5_{store_id.lower()}.csv"
        df.to_csv(out_path, index=False)
    else:
        raise ValueError(f"Unsupported output format '{chosen_format}'. Choose auto, parquet, csv.gz, or csv.")

    cat_summary = (
        df.groupby("cat_id", observed=True)["sales"]
        .agg(items="count", total_units="sum")
        .reset_index()
    )
    categories = {
        str(row["cat_id"]): {
            "rows": int(row["items"]),
            "total_units": int(row["total_units"]),
        }
        for _, row in cat_summary.iterrows()
    }

    summary: dict[str, Any] = {
        "source_sales_file": files["sales"].name,
        "store_id": store_id,
        "state_id": state,
        "output_path": str(out_path),
        "output_format": chosen_format,
        "trim_prelaunch": trim_prelaunch,
        "raw_items": raw_item_count,
        "raw_days": raw_day_count,
        "rows_before_trim": rows_before_trim,
        "prelaunch_rows_removed": prelaunch_rows if trim_prelaunch else 0,
        "rows": int(len(df)),
        "unique_items": int(df["item_id"].nunique()),
        "date_min": df["date"].min().strftime("%Y-%m-%d"),
        "date_max": df["date"].max().strftime("%Y-%m-%d"),
        "total_units_sold": int(df["sales"].sum()),
        "mean_daily_sales": round(float(df["sales"].mean()), 4),
        "zero_sales_pct": round(float((df["sales"] == 0).mean() * 100.0), 2),
        "max_daily_sales": int(df["sales"].max()),
        "mid_history_missing_prices_ffilled": mid_history_missing_prices,
        "remaining_null_prices": int(df["sell_price"].isna().sum()),
        "price_min": round(float(df["sell_price"].min()), 4) if df["sell_price"].notna().any() else None,
        "price_max": round(float(df["sell_price"].max()), 4) if df["sell_price"].notna().any() else None,
        "categories": categories,
    }

    summary_path = output_dir / f"m5_{store_id.lower()}_summary.json"
    summary_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    summary["summary_path"] = str(summary_path)
    return summary


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Load, reshape, validate, and merge Kaggle M5 CSVs for one store."
    )
    parser.add_argument("--data-dir", type=Path, default=Path("data"), help="Folder containing M5 CSVs.")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("artifacts/data"),
        help="Destination folder for processed data and summary JSON.",
    )
    parser.add_argument("--store", type=str, default="CA_1", help="M5 store_id to extract (default: CA_1).")
    parser.add_argument(
        "--keep-prelaunch",
        action="store_true",
        help="Keep leading rows before an item's first observed sell_price.",
    )
    parser.add_argument(
        "--format",
        choices=["auto", "parquet", "csv.gz", "csv"],
        default="auto",
        help="Output file format (default: auto).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        summary = prepare_m5_store(
            data_dir=args.data_dir,
            output_dir=args.output_dir,
            store_id=args.store,
            trim_prelaunch=not args.keep_prelaunch,
            output_format=args.format,
        )
    except (FileNotFoundError, ValueError, RuntimeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
