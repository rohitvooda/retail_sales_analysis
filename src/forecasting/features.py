"""Leak-free feature engineering for direct multi-horizon (1..28 day) forecasting.

Every sales-derived and price-derived feature for a row (origin_date, target_date)
is computed strictly from information observed on or before `origin_date`.
Calendar features (day of week, month, holidays/events, snap) are known in advance
for `target_date`.

This guarantees mathematically that changing sales after `origin_date` cannot alter
any feature or prediction for `target_date > origin_date`.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

FEATURE_COLUMNS = [
    "horizon",
    "dow",
    "is_weekend",
    "day_of_month",
    "month",
    "week_of_year",
    "dow_sin",
    "dow_cos",
    "month_sin",
    "month_cos",
    "is_event",
    "snap",
    "sku_code",
    "category_code",
    "price_at_origin",
    "price_ratio_28d",
    "lag_0",
    "lag_6",
    "lag_13",
    "lag_27",
    "roll_mean_7",
    "roll_std_7",
    "roll_mean_14",
    "roll_mean_28",
    "roll_std_28",
    "roll_max_28",
    "roll_zero_rate_28",
    "same_dow_mean_4w",
    "trend_7_vs_28",
]


def standardize_sales_panel(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize either M5 processed DataFrame or customer upload DataFrame to canonical schema.

    Canonical columns:
      - sku (str)
      - date (datetime64[ns])
      - sales (float64 >= 0)
      - price (float64, optional -> NaN if absent)
      - category (str, optional -> 'GENERAL' if absent)
      - is_event (int8, optional -> 0 if absent)
      - snap (int8, optional -> 0 if absent)
    """
    out = df.copy()
    rename_map: dict[str, str] = {}
    if "sku" not in out.columns and "item_id" in out.columns:
        rename_map["item_id"] = "sku"
    if "price" not in out.columns and "sell_price" in out.columns:
        rename_map["sell_price"] = "price"
    if "category" not in out.columns and "cat_id" in out.columns:
        rename_map["cat_id"] = "category"
    if rename_map:
        out = out.rename(columns=rename_map)

    for required in ("sku", "date", "sales"):
        if required not in out.columns:
            raise ValueError(f"Panel DataFrame missing required column '{required}'.")

    out["sku"] = out["sku"].astype(str)
    out["date"] = pd.to_datetime(out["date"]).dt.normalize()
    out["sales"] = pd.to_numeric(out["sales"], errors="raise").astype("float64")
    if (out["sales"] < 0).any():
        raise ValueError("Sales contain negative values.")

    if "price" in out.columns:
        out["price"] = pd.to_numeric(out["price"], errors="coerce").astype("float64")
    else:
        out["price"] = np.nan

    if "category" in out.columns:
        out["category"] = out["category"].fillna("GENERAL").astype(str)
    else:
        out["category"] = "GENERAL"

    if "is_event" in out.columns:
        out["is_event"] = pd.to_numeric(out["is_event"], errors="coerce").fillna(0).astype("int8")
    elif "event_name_1" in out.columns:
        ev = out["event_name_1"].astype(str).fillna("None")
        out["is_event"] = ((ev != "None") & (ev != "") & (ev != "nan")).astype("int8")
    else:
        out["is_event"] = np.int8(0)

    if "snap" in out.columns:
        out["snap"] = pd.to_numeric(out["snap"], errors="coerce").fillna(0).astype("int8")
    else:
        out["snap"] = np.int8(0)

    keep = ["sku", "date", "sales", "price", "category", "is_event", "snap"]
    out = out[keep].sort_values(["sku", "date"], kind="mergesort").reset_index(drop=True)
    return out


def compute_origin_snapshots(panel: pd.DataFrame) -> pd.DataFrame:
    """Compute strictly causal rolling/lag state AT each date `origin_date` (inclusive).

    No future row is ever touched. For a forecast origin `origin_date`:
      - lag_0 = sales[origin_date]
      - lag_6 = sales[origin_date - 6d]
      - roll_mean_7 = mean(sales[origin_date - 6d .. origin_date])
      - roll_mean_28 = mean(sales[origin_date - 27d .. origin_date])
      - same_dow_mean_4w is filled later using target weekday lookup or approximated
        using lags 0, 7, 14, 21 relative to target weekday (computed per horizon below).
    """
    df = panel.sort_values(["sku", "date"], kind="mergesort").copy()
    g_sales = df.groupby("sku", observed=True)["sales"]

    df["lag_0"] = df["sales"]
    df["lag_6"] = g_sales.shift(6)
    df["lag_13"] = g_sales.shift(13)
    df["lag_27"] = g_sales.shift(27)

    # Extra lags solely for exact same-weekday matching across target horizons
    for k in range(1, 29):
        df[f"_s_lag_{k}"] = g_sales.shift(k)

    df["roll_mean_7"] = g_sales.transform(lambda s: s.rolling(7, min_periods=1).mean())
    df["roll_std_7"] = g_sales.transform(lambda s: s.rolling(7, min_periods=2).std()).fillna(0.0)
    df["roll_mean_14"] = g_sales.transform(lambda s: s.rolling(14, min_periods=1).mean())
    df["roll_mean_28"] = g_sales.transform(lambda s: s.rolling(28, min_periods=1).mean())
    df["roll_std_28"] = g_sales.transform(lambda s: s.rolling(28, min_periods=2).std()).fillna(0.0)
    df["roll_max_28"] = g_sales.transform(lambda s: s.rolling(28, min_periods=1).max())
    df["roll_zero_rate_28"] = g_sales.transform(
        lambda s: (s == 0).astype(float).rolling(28, min_periods=1).mean()
    )
    df["trend_7_vs_28"] = df["roll_mean_7"] / (df["roll_mean_28"] + 0.1)

    # Price strictly causal (ffill within SKU only)
    df["price_at_origin"] = df.groupby("sku", observed=True)["price"].ffill()
    price_mean_28 = df.groupby("sku", observed=True)["price_at_origin"].transform(
        lambda s: s.rolling(28, min_periods=1).mean()
    )
    df["price_ratio_28d"] = (df["price_at_origin"] / price_mean_28.replace(0, np.nan)).fillna(1.0)
    df["price_at_origin"] = df["price_at_origin"].fillna(0.0)

    df = df.rename(columns={"date": "origin_date"})
    return df


def _add_calendar_features(df: pd.DataFrame, date_col: str = "target_date") -> pd.DataFrame:
    dt = pd.to_datetime(df[date_col])
    df["dow"] = dt.dt.dayofweek.astype("int8")
    df["is_weekend"] = (df["dow"] >= 5).astype("int8")
    df["day_of_month"] = dt.dt.day.astype("int8")
    df["month"] = dt.dt.month.astype("int8")
    df["week_of_year"] = dt.dt.isocalendar().week.astype("int16")
    df["dow_sin"] = np.sin(2.0 * np.pi * df["dow"] / 7.0).astype("float32")
    df["dow_cos"] = np.cos(2.0 * np.pi * df["dow"] / 7.0).astype("float32")
    df["month_sin"] = np.sin(2.0 * np.pi * df["month"] / 12.0).astype("float32")
    df["month_cos"] = np.cos(2.0 * np.pi * df["month"] / 12.0).astype("float32")
    return df


def _attach_same_dow_mean(rows: pd.DataFrame, horizon: int) -> np.ndarray:
    """Mean of up to 4 most recent same-weekday sales strictly <= origin_date."""
    # Offset from origin_date back to target's weekday:
    # target = origin + h; same weekday k weeks prior is origin + h - 7*k <= origin
    offsets = [7 * k - horizon for k in range(1, 5) if 7 * k - horizon >= 0]
    cols = []
    for off in offsets:
        if off == 0:
            cols.append(rows["lag_0"].to_numpy(dtype=float))
        elif off <= 28:
            cols.append(rows[f"_s_lag_{off}"].to_numpy(dtype=float))
    if not cols:
        return rows["roll_mean_28"].to_numpy(dtype=float)
    stacked = np.vstack(cols)
    with np.errstate(all="ignore"):
        means = np.nanmean(stacked, axis=0)
    fallback = rows["roll_mean_28"].to_numpy(dtype=float)
    return np.where(np.isnan(means), fallback, means)


def build_direct_dataset(
    panel: pd.DataFrame,
    origin_dates: list[pd.Timestamp],
    horizon_days: int = 28,
    sku_encoder: dict[str, int] | None = None,
    category_encoder: dict[str, int] | None = None,
    future_calendar: pd.DataFrame | None = None,
    include_target: bool = True,
) -> tuple[pd.DataFrame, dict[str, int], dict[str, int]]:
    """Build direct multi-horizon feature matrix for given `origin_dates`.

    When `include_target=True`, joins actual `sales` at `target_date` (strictly
    inner join so incomplete trailing windows are omitted).
    When `include_target=False`, emits prediction rows for all `(sku, origin, h=1..H)`.
    """
    std = standardize_sales_panel(panel)
    if sku_encoder is None:
        sku_encoder = {sku: idx for idx, sku in enumerate(sorted(std["sku"].unique()))}
    if category_encoder is None:
        category_encoder = {cat: idx for idx, cat in enumerate(sorted(std["category"].unique()))}

    max_needed_date = max(origin_dates)
    # Only compute origin snapshots using data <= max_needed_date (strictly causal)
    hist_for_features = std.loc[std["date"] <= max_needed_date].copy()
    snaps = compute_origin_snapshots(hist_for_features)
    origin_set = {pd.Timestamp(d).normalize() for d in origin_dates}
    snaps = snaps.loc[snaps["origin_date"].isin(origin_set)].copy()
    if snaps.empty:
        raise ValueError("No origin snapshot rows found for the requested origin_dates.")

    snaps["sku_code"] = snaps["sku"].map(sku_encoder).fillna(-1).astype("int32")
    snaps["category_code"] = snaps["category"].map(category_encoder).fillna(-1).astype("int32")

    # Prepare lookup tables for future calendar & targets
    cal_lookup = None
    if future_calendar is not None and not future_calendar.empty:
        fc = future_calendar.copy()
        fc["target_date"] = pd.to_datetime(fc["date"]).dt.normalize()
        cal_cols = ["target_date"]
        for c in ("is_event", "snap"):
            if c in fc.columns:
                cal_cols.append(c)
        cal_lookup = fc[cal_cols].drop_duplicates(subset=["target_date"])
    elif include_target:
        cal_lookup = (
            std[["date", "is_event", "snap"]]
            .drop_duplicates(subset=["date"])
            .rename(columns={"date": "target_date"})
        )

    target_lookup = (
        std[["sku", "date", "sales"]].rename(columns={"date": "target_date", "sales": "target_sales"})
        if include_target
        else None
    )

    chunks: list[pd.DataFrame] = []
    base_cols = [
        "sku",
        "origin_date",
        "category",
        "sku_code",
        "category_code",
        "price_at_origin",
        "price_ratio_28d",
        "lag_0",
        "lag_6",
        "lag_13",
        "lag_27",
        "roll_mean_7",
        "roll_std_7",
        "roll_mean_14",
        "roll_mean_28",
        "roll_std_28",
        "roll_max_28",
        "roll_zero_rate_28",
        "trend_7_vs_28",
    ]

    for h in range(1, horizon_days + 1):
        chunk = snaps[base_cols].copy()
        chunk["horizon"] = np.int16(h)
        chunk["target_date"] = chunk["origin_date"] + pd.to_timedelta(h, unit="D")
        chunk["same_dow_mean_4w"] = _attach_same_dow_mean(snaps, h)

        if cal_lookup is not None:
            chunk = chunk.merge(cal_lookup, on="target_date", how="left")
            chunk["is_event"] = chunk.get("is_event", 0)
            chunk["snap"] = chunk.get("snap", 0)
            chunk["is_event"] = chunk["is_event"].fillna(0).astype("int8")
            chunk["snap"] = chunk["snap"].fillna(0).astype("int8")
        else:
            chunk["is_event"] = np.int8(0)
            chunk["snap"] = np.int8(0)

        if include_target and target_lookup is not None:
            chunk = chunk.merge(target_lookup, on=["sku", "target_date"], how="inner")
            chunk = chunk.rename(columns={"target_sales": "sales"})

        if not chunk.empty:
            chunk = _add_calendar_features(chunk, "target_date")
            chunks.append(chunk)

    if not chunks:
        raise ValueError("Constructed direct forecasting dataset is empty.")

    result = pd.concat(chunks, ignore_index=True)
    for col in ("lag_6", "lag_13", "lag_27"):
        result[col] = result[col].fillna(result["roll_mean_28"])

    result = result.sort_values(["sku", "origin_date", "horizon"], kind="mergesort").reset_index(drop=True)
    return result, sku_encoder, category_encoder
