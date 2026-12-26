"""Unit tests for Phase 1 M5 data preparation pipeline.

Uses a tiny synthetic M5-schema fixture inside pytest's tmp_path ONLY to test
reshaping, filtering, pre-launch trimming, causal price handling, and error
reporting. These numbers are unit-test fixtures, NOT real M5 results.
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest

from src.data.prepare import prepare_m5_store


def _write_fixture_m5(data_dir: Path, sales_filename: str = "sales_train_validation.csv") -> None:
    data_dir.mkdir(parents=True, exist_ok=True)

    # 10 days across 2 M5 weeks
    dates = pd.date_range("2011-01-29", periods=10, freq="D")
    calendar = pd.DataFrame(
        {
            "date": dates.strftime("%Y-%m-%d"),
            "wm_yr_wk": [11101] * 7 + [11102] * 3,
            "weekday": dates.day_name(),
            "wday": [((d.weekday() + 2) % 7) + 1 for d in dates],
            "month": dates.month,
            "year": dates.year,
            "d": [f"d_{i}" for i in range(1, 11)],
            "event_name_1": [None, "SuperBowl", None, None, None, None, None, None, None, None],
            "event_type_1": [None, "Sporting", None, None, None, None, None, None, None, None],
            "event_name_2": [None] * 10,
            "event_type_2": [None] * 10,
            "snap_CA": [1, 0, 1, 0, 0, 0, 0, 1, 0, 0],
            "snap_TX": [0] * 10,
            "snap_WI": [0] * 10,
        }
    )
    calendar.to_csv(data_dir / "calendar.csv", index=False)

    # 2 items in CA_1 (one pre-launch in week 11101) + 1 item in TX_1 (must be filtered out)
    sales_rows = [
        {
            "id": "FOODS_1_001_CA_1_validation",
            "item_id": "FOODS_1_001",
            "dept_id": "FOODS_1",
            "cat_id": "FOODS",
            "store_id": "CA_1",
            "state_id": "CA",
            **{f"d_{i}": i % 3 for i in range(1, 11)},
        },
        {
            "id": "HOBBIES_1_001_CA_1_validation",
            "item_id": "HOBBIES_1_001",
            "dept_id": "HOBBIES_1",
            "cat_id": "HOBBIES",
            "store_id": "CA_1",
            "state_id": "CA",
            **{f"d_{i}": (0 if i <= 7 else 2) for i in range(1, 11)},
        },
        {
            "id": "FOODS_1_001_TX_1_validation",
            "item_id": "FOODS_1_001",
            "dept_id": "FOODS_1",
            "cat_id": "FOODS",
            "store_id": "TX_1",
            "state_id": "TX",
            **{f"d_{i}": 99 for i in range(1, 11)},
        },
    ]
    pd.DataFrame(sales_rows).to_csv(data_dir / sales_filename, index=False)

    # FOODS_1_001 has price in week 11101 only -> week 11102 should be forward-filled and flagged
    # HOBBIES_1_001 has price in week 11102 only -> week 11101 is pre-launch and trimmed by default
    prices = pd.DataFrame(
        [
            {"store_id": "CA_1", "item_id": "FOODS_1_001", "wm_yr_wk": 11101, "sell_price": 2.50},
            {"store_id": "CA_1", "item_id": "HOBBIES_1_001", "wm_yr_wk": 11102, "sell_price": 5.00},
            {"store_id": "TX_1", "item_id": "FOODS_1_001", "wm_yr_wk": 11101, "sell_price": 9.99},
        ]
    )
    prices.to_csv(data_dir / "sell_prices.csv", index=False)


def test_prepare_filters_merges_and_trims_prelaunch(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    out_dir = tmp_path / "out"
    _write_fixture_m5(data_dir)

    summary = prepare_m5_store(data_dir=data_dir, output_dir=out_dir, store_id="CA_1", output_format="csv")

    assert summary["store_id"] == "CA_1"
    assert summary["raw_items"] == 2
    assert summary["raw_days"] == 10
    assert summary["rows_before_trim"] == 20
    assert summary["prelaunch_rows_removed"] == 7
    assert summary["rows"] == 13
    assert summary["mid_history_missing_prices_ffilled"] == 3
    assert summary["remaining_null_prices"] == 0

    df = pd.read_csv(summary["output_path"])
    assert set(df["store_id"].unique()) == {"CA_1"}
    assert "snap" in df.columns
    assert "snap_TX" not in df.columns

    # Check forward-fill and missingness flag on FOODS_1_001 in week 11102
    foods_w2 = df[(df["item_id"] == "FOODS_1_001") & (df["wm_yr_wk"] == 11102)]
    assert (foods_w2["sell_price"] == 2.50).all()
    assert foods_w2["price_was_missing"].all()

    # Check summary JSON persisted
    saved = json.loads(Path(summary["summary_path"]).read_text(encoding="utf-8"))
    assert saved["rows"] == 13


def test_prepare_prefers_evaluation_file_over_validation(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    out_dir = tmp_path / "out"
    _write_fixture_m5(data_dir, sales_filename="sales_train_validation.csv")
    _write_fixture_m5(data_dir, sales_filename="sales_train_evaluation.csv")

    summary = prepare_m5_store(data_dir=data_dir, output_dir=out_dir, store_id="CA_1", output_format="csv")
    assert summary["source_sales_file"] == "sales_train_evaluation.csv"


def test_prepare_keep_prelaunch_flag(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    out_dir = tmp_path / "out"
    _write_fixture_m5(data_dir)

    summary = prepare_m5_store(
        data_dir=data_dir,
        output_dir=out_dir,
        store_id="CA_1",
        trim_prelaunch=False,
        output_format="csv",
    )
    assert summary["rows"] == 20
    assert summary["prelaunch_rows_removed"] == 0
    # 7 prelaunch rows for HOBBIES + 3 missing week-2 rows for FOODS
    assert summary["mid_history_missing_prices_ffilled"] == 10
    assert summary["remaining_null_prices"] == 7


def test_prepare_missing_files_raises_clear_error(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="Missing required M5 file"):
        prepare_m5_store(data_dir=tmp_path / "empty", output_dir=tmp_path / "out")
