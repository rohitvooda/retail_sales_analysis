# Architecture & Engineering Decisions

This log records routine technical decisions made while building the Retail Demand Forecasting & Reorder app.

## D001 — Preserve Existing Repository Files
- **Context:** The workspace already contains legacy SQL project files (`README.md`, `SQL - Retail Sales Analysis_utf .csv`, `sql_query_p1.sql`) and git history on `main`.
- **Decision:** Leave existing SQL files untouched during initial phases. New application code lives in `src/`, `tests/`, and root entrypoints (`prepare.py`, etc.). We will update or replace `README.md` only in Phase 8 (with a link/section noting the legacy SQL files) so nothing is lost.

## D002 — Missing `./data` Directory Handling
- **Context:** On initial inspection (`2026-12-27`), `./data` did not exist in the workspace, so Kaggle M5 CSVs are not yet available locally.
- **Decision:** Do not fabricate or invent M5 results. Build the complete Phase 1 `prepare.py` pipeline and verify its logic using a small, explicitly synthetic unit-test fixture inside `tests/test_prepare.py` (temporary directory only). Once real M5 CSVs are placed in `./data`, run `python prepare.py` and record the actual profile/results.

## D003 — M5 File Selection & Demo Boundary
- **Decision:** `prepare.py` prefers `sales_train_evaluation.csv` when present (covers `d_1`..`d_1941`) and falls back to `sales_train_validation.csv` (`d_1`..`d_1913`). M5 data is strictly for the demo; production customers upload their own CSVs mapped to a generic canonical schema (`date`, `sku`, `sales`, `price`, `on_hand`, `on_order`, `lead_time_days`, optional events/holidays).

## D004 — Phase 1 Reshape, Pre-Launch Trimming & Price Hygiene
- **Decision:**
  - Filter `sales` and `sell_prices` to the target store (`CA_1` by default) **before** melting to keep memory bounded (~5.8M rows for CA_1 instead of ~58M rows for all 10 stores).
  - Merge `calendar.csv` on `d` and `sell_prices.csv` on `(store_id, item_id, wm_yr_wk)` with `validate="many_to_one"`.
  - Trim leading pre-launch rows per item where `sell_price` has never been observed yet (configurable via `--keep-prelaunch`).
  - Handle any mid-history missing `sell_price` causally via per-item forward fill (`ffill` only, never `bfill`) and preserve a `price_was_missing` boolean flag so no future information leaks into historical rows.
  - Only keep the store's own SNAP column (e.g., `snap_CA` for `CA_1`, renamed to `snap`) alongside event columns.

## D005 — Storage Format Compatibility
- **Context:** Python 3.14.3 is installed with `pandas 3.0.2` and `numpy 2.4.4`; `pyarrow` is not yet installed.
- **Decision:** `prepare.py` writes Parquet when `pyarrow` (or `fastparquet`) is installed and automatically falls back to compressed CSV (`.csv.gz`) otherwise, recording the chosen format in `artifacts/data/summary.json`.

## D006 — Planned Stack for Phases 2–8
- **Forecasting (Phase 2):** Naive/seasonal-naive/moving-average baselines + LightGBM global model for direct/recursive 28-day horizon with quantile objectives (`0.10`, `0.50`, `0.90`). Strict time-based validation with zero future leakage. Metrics: M5 RMSSE and WAPE.
- **Reorder Engine (Phase 3):** `order = max(0, demand_over_lead_time + safety_stock - (on_hand + on_order))` using quantile forecast uncertainty (`q90 - q50` or residual std) for safety stock. Simulated M5 inventory clearly labeled as simulated.
- **Backend & DB (Phase 4):** FastAPI + SQLAlchemy 2.0 + PostgreSQL (with Alembic/SQL migrations and APScheduler for daily runs). SQLite allowed only for fast isolated unit tests when Postgres isn't running.
- **Frontend (Phase 5):** Streamlit dashboard with auth, "Order Today" table, forecast & stock charts, and CSV export.
- **Multi-tenancy (Phase 6):** Every business table scoped by `shop_id`; repository/service layer enforces `shop_id` on every query and mutation, backed by automated cross-tenant isolation tests.
- **Business & Billing (Phase 7):** Plans (`Starter` ₹999/store/mo, `Growth` ₹1,999/store/mo, `Pro` ₹2,999/store/mo — marked as pricing assumptions to validate), SKU/upload/store usage limits, and a payment provider abstraction in **test mode only** (no live keys).
- **Shipping (Phase 8):** Dockerfile + `docker-compose.yml` (Postgres, API, scheduler, Streamlit), structured JSON logging, PSI/mean-shift data drift check, automated pytest suite, deployment guide, and updated `README.md`.

## D007 — Runtime Fixes Discovered During Verification (Python 3.14 / Windows)
- **SQLAlchemy 2.0.40 → 2.0.59:** `SQLAlchemy 2.0.40` raised `TypeError: descriptor '__getitem__' requires a 'typing.Union' object` on Python 3.14. Upgraded to `SQLAlchemy 2.0.59` and pinned `SQLAlchemy>=2.0.44,<2.1` in `requirements.txt`. Also kept explicit `Optional[...]` annotations in `src/backend/models.py`.
- **LightGBM inside FastAPI AnyIO worker threads on Windows:** First-time `LoadLibrary("lib_lightgbm.dll")` inside a worker thread triggered Windows fatal exception `0xc0000008`. Fixed in `src/forecasting/model.py` by pre-importing `lightgbm` at module import time on the main thread and setting `n_jobs=1` on Windows (`os.name == "nt"`).
- **Direct `bcrypt` instead of `passlib`:** `passlib` has compatibility issues with `bcrypt 5.0.0`, so `src/backend/security.py` calls `bcrypt.hashpw` / `bcrypt.checkpw` directly.

## D008 — Local PostgreSQL 16 Setup, SQL Analytics & Mobile-First UI
- **Dedicated PostgreSQL 16 container on port `5434`:** Native Windows services `postgresql-x64-18` (port `5432`) and `postgresql-x64-19` (port `5433`) were already running locally. To avoid colliding with them, our Docker Compose PostgreSQL 16 service binds to `${POSTGRES_PORT:-5434}:5432` and local `.env` points to `127.0.0.1:5434/shelfsense` with randomly generated credentials.
- **`psycopg2` driver fallback:** Windows Application Control blocked `psycopg`'s binary DLL (`pq`), while `psycopg2-binary 2.9.12` loaded cleanly. `Settings.normalized_database_url()` automatically picks `psycopg` when importable and falls back to `psycopg2`.
- **Removed premature `initdb` RLS mount:** `postgres_rls.sql` should run *after* tables are created by `init_db()`/Alembic rather than in `/docker-entrypoint-initdb.d/`.
- **Curated Shop-Scoped SQL Reports:** `/analytics/*` exposes 7 parameterized SQL reports (compatible with both PostgreSQL and SQLite) strictly filtered by `shop_id` — zero raw client SQL execution.
- **Mobile-First Responsive UI:** Custom CSS in `src/frontend/app.py` + `.streamlit/config.toml` provides 2-column mobile KPI grids, 44px touch targets, 16px input font (prevents iOS zoom), card-based **Order Today** queue, pill navigation bar (wrapping on desktop, scrollable on phone), and responsive Plotly charts (`displayModeBar: false`).

## D009 — Real-Time Retail Suite & Zero-Jargon Redesign
- **Warm Light Textured UI:** Switched to light theme (`.streamlit/config.toml`) with subtle dot-grid backdrop, emerald-teal hero banner, hidden Streamlit chrome, and zero developer terms surfaced in user-facing screens.
- **3-Server Architecture:** PostgreSQL 16 (`5434`, primary DB with 14 tables) + Redis 7 (`6380`, analytics cache, login rate limiting & pub/sub events) + shop-partitioned Object Storage (`./artifacts/uploads`, S3/R2/MinIO-compatible interface).
- **8 Real-Time Features Implemented:**
  1. Alerts feed + Redis pub/sub + morning WhatsApp digest preview (`wa.me` manual share — no unauthorized automated messaging).
  2. Supplier-grouped Purchase Orders with prefilled `wa.me` links.
  3. Live `−5`/`−1`/`+1`/`+5` mobile stock adjuster with atomic DB update, instant `order_qty` recalculation, cache invalidation & WebSocket broadcast (`/ws/shop`).
  4. POS/billing sync webhook (`POST /integrations/pos-sale` authenticated by SHA-256-hashed per-shop `X-Shop-Key`).
  5. Live Store Pace banner (latest day vs same-weekday 4-week average).
  6. Pharmacy/grocery batch expiry tracker (`stock_batches`) + weekly purchase budget planner (`/orders/budget-plan`).
  7. India regional festival calendar (`src/backend/signals.py`) + weather guidance selector (`normal`/`rainy`/`hot`).
  8. PWA manifest served at `/manifest.json` (`src/frontend/static/manifest.json`).
- **Engine Parameter Normalization:** Translated `n_estimators` ↔ `max_iter` inside `QuantileForecastModel.fit()` so `sklearn_hgb` fallback always succeeds when LightGBM DLL is unavailable.
- **Safe Migrations:** Added idempotent `src/backend/migrations.py` executed inside `init_db()` so new columns are added cleanly without dropping existing PostgreSQL data.
