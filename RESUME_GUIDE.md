# ShelfSense — Resume & Interview Guide

Use this project to showcase **end-to-end Applied Machine Learning + Full-Stack Systems Engineering** in software engineering, ML engineering, or data science interviews.

---

## System Architecture

```mermaid
flowchart LR
    Phone["Mobile & Desktop Browser (Responsive Web App)"] --> UI["Streamlit Retail UI (port 8501)"]
    UI --> API["FastAPI Backend + WebSockets (port 8000)"]
    POS["POS / Billing Webhook"] --> API
    API --> PG["PostgreSQL 16 (14 tables + RLS ready)"]
    API --> Redis["Redis 7 (Cache, Rate Limit, Pub/Sub)"]
    API --> Store["Object Storage (CSV Archive, S3-ready)"]
    API --> ML["Direct Multi-Horizon Quantile ML (LightGBM / HGB)"]
    API --> Sched["APScheduler (Daily Auto-Forecasts)"]
```

---

## ML Concepts Demonstrated (Ready to Explain in Interviews)

1. **Problem Framing:** Direct multi-horizon forecasting (`h = 1..28` days) predicting **conditional quantiles** (`p10`, `p50`, `p90`) rather than just point estimates, so uncertainty directly powers **safety stock** optimization.
2. **Feature Engineering (Zero Leakage):**
   - Strictly causal lags (`lag_0`, `lag_6`, `lag_13`, `lag_27`) and rolling statistics (`mean`, `std`, `max`, `zero_rate` over 7/14/28d) computed only from `date <= origin_date`.
   - Same-weekday 4-week rolling mean matching target day-of-week strictly from history `<= origin_date`.
   - Cyclical calendar encodings (`sin`/`cos` of weekday and month), event/festival flags, price level & 28-day price ratio.
   - Mathematically tested via **perturbation unit test** (`test_zero_leakage_future_sales_perturbation`): changing future sales to `99999` leaves all features bit-for-bit identical.
3. **Time-Based Cross-Validation:** 3-fold rolling-origin backtesting (`benchmark.py`), zero random shuffling, strict cutoff separation.
4. **Domain Metrics:** M5-style **RMSSE** (scale-free across intermittent SKUs), **WAPE** (volume-weighted error), **Pinball Loss** (quantile calibration), **80% Interval Coverage**, plus **PSI** (Population Stability Index) for **data drift detection**.
5. **Non-Crossing Quantile Enforcement:** Sorts predicted `(p10, p50, p90)` per row to guarantee `0 <= p10 <= p50 <= p90`.
6. **Prescriptive Decision Layer (OR / Inventory Optimization):**
   `order_qty = max(0, demand_over_lead_time + safety_stock - (on_hand + on_order))` with service-level scaling, MOQ/pack-size rounding, weekly budget prioritization, and simulated stockout vs leftover-stock backtesting.

---

## Sample Resume Bullet Points

*(Replace bracketed numbers only with actual outputs you run from `artifacts/benchmark/MODEL_CARD.md` or real Kaggle M5 runs!)*

- **Built ShelfSense**, an end-to-end multi-tenant retail demand forecasting and inventory replenishment platform using **Python, FastAPI, PostgreSQL 16, Redis 7, LightGBM, Docker, and Streamlit**, supporting real-time mobile restocking and CSV/POS webhook ingestion.
- **Engineered a leak-free direct 28-day quantile forecasting pipeline (`p10`/`p50`/`p90`)** with causal lag/rolling features, cyclical calendar encodings, and 3-fold rolling-origin CV; benchmarked against naive, seasonal-naive, and moving-average baselines using **RMSSE, WAPE, Pinball Loss, and 80% coverage**. *(See `artifacts/benchmark/MODEL_CARD.md` for measured run results.)*
- **Designed an uncertainty-aware reorder & inventory simulation engine** combining quantile forecasts, supplier lead times, MOQ/pack rounding, batch expiry tracking, and weekly cash-budget optimization — reducing simulated stockouts relative to a no-buffer baseline.
- **Implemented production backend architecture** with JWT/`bcrypt` auth, strict `shop_id` tenant isolation (+ PostgreSQL RLS policies), Redis analytics caching & login rate limiting, WebSocket pub/sub live updates, APScheduler daily jobs, PSI data drift monitoring, and 22 automated `pytest` tests.

---

## Key Interview Talking Points

- **Why direct quantile forecasting instead of recursive RMSE?** Recursive lag-1 errors compound over 28 days, and RMSE only predicts the mean. Direct quantile models produce calibrated uncertainty bands (`p90 - p50`) that map directly into asymmetric stockout vs holding costs.
- **How did you prevent data leakage?** Every sales/price feature comes strictly from `date <= origin_date`; we validate with an automated future-perturbation test and rolling-origin cutoffs where `max(train.target_date) <= val_origin`.
- **Why PostgreSQL + Redis + Object Storage?** PostgreSQL gives ACID transactions and multi-tenant Row-Level Security for orders/sales; Redis accelerates cached dashboard reads, rate-limits logins, and fans out real-time stock events; Object Storage archives immutable raw uploads separately from hot tables.
- **Honest limitations to discuss:** M5 lacks real inventory/stockout records (so backtest inventory is explicitly labeled *simulated*), Streamlit is ideal for fast MVPs while a high-traffic consumer mobile app would migrate to Next.js/PWA or React Native, and real-world pilots need direct billing/POS sync plus local festival/weather history.
