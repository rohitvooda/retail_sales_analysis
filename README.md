<div align="center">

# 🛍️ ShelfSense — Retail Demand Forecasting & Smart Restock Platform

**Never run out. Never overbuy.**  
A full-stack, multi-tenant retail ML SaaS platform that turns past sales, stock counts, supplier lead times, festivals, and expiry dates into a clear daily **Order List** — ready on any phone or desktop.

### 🚀 [Live 3D Website →](https://shelfsense-api-v0k4.onrender.com/) &nbsp;|&nbsp; [Open Live Store App →](https://shelfsense-api-v0k4.onrender.com/app) &nbsp;|&nbsp; [API Docs →](https://shelfsense-api-v0k4.onrender.com/docs)

[![Live Demo](https://img.shields.io/badge/Live_Demo-Online-16a34a?style=flat-square&logo=render&logoColor=white)](https://shelfsense-api-v0k4.onrender.com/)
![Python](https://img.shields.io/badge/Python-3.12%2B-0f766e?style=flat-square&logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-Backend-059669?style=flat-square&logo=fastapi&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-1e40af?style=flat-square&logo=postgresql&logoColor=white)
![Redis](https://img.shields.io/badge/Redis-7-dc2626?style=flat-square&logo=redis&logoColor=white)
![LightGBM](https://img.shields.io/badge/ML-LightGBM_Quantiles-0d9488?style=flat-square)
![Three.js](https://img.shields.io/badge/Frontend-Three.js_%2B_GSAP_%2B_Lenis-062521?style=flat-square)
![Tests](https://img.shields.io/badge/pytest-22%20passed-15803d?style=flat-square)

![ShelfSense 3D Landing Page](docs/images/hero-3d-landing.png)

</div>

---

## 💡 The Concept (Why Shops Pay for This)

Every supermarket, pharmacy, kirana, and distributor loses money on **both sides of the shelf**:
- **Order too little →** Empty shelves, lost sales, and unhappy customers walking across the street.
- **Order too much →** Cash trapped in slow-moving stock and expired batches.

**ShelfSense solves this in 5 steps:**

1. **Input** — Past daily sales, prices, holidays/festivals, current stock, and supplier delivery days.
2. **Learn** — A leak-free **LightGBM quantile model** learns weekday rushes, trends, promo/price effects, and event spikes.
3. **Forecast** — Predicts each product’s next **28 days** as a range: **Low (`p10`) · Expected (`p50`) · High (`p90`)**.
4. **Decide** — Converts uncertainty directly into an order quantity:
   ```text
   Order Qty = max(0, Demand over Lead Time + Safety Stock − (On Hand + On Order))
   ```
   *Example:* Expected demand over lead time is **100**, safety stock is **20**, you have **50** in the shop and **30** on the way → **Order 40 units.**
5. **Act** — Open on any phone, tweak shelf counts live (`−5 / −1 / +1 / +5`), fit orders to your weekly cash budget, and send grouped purchase orders straight to suppliers on **WhatsApp**.

---

## 📸 Product Screenshots

### Commercial Store App — Budget Planner & Smart Order List (`/app`)
Clean, jargon-free mobile & desktop workspace built for real shop owners (deep forest-emerald navigation, warm ivory textured canvas, bottom tab bar on phones, live `−/+` stock controls, and WhatsApp supplier orders).

![ShelfSense Commercial App Budget Plan](docs/images/app-budget-plan.png)

### Store Reports & Best Sellers
Business-friendly summaries (*Monthly Sales*, *Sales by Category*, *Best & Slow Sellers*, *Weekday vs Weekend*, *Festival Days*, *Restock Budget*, *Low Stock Watchlist*) with one-click CSV/Excel export.

![ShelfSense Store Reports](docs/images/store-reports.png)

<table>
  <tr>
    <td width="50%" align="center">
      <b>28-Day Quantile Demand Forecast (<code>p10 / p50 / p90</code>)</b><br/><br/>
      <img src="docs/images/forecast-quantiles.png" alt="Quantile Forecast Chart" />
    </td>
    <td width="50%" align="center">
      <b>Live Parameterized PostgreSQL Analytics</b><br/><br/>
      <img src="docs/images/sql-insights.png" alt="PostgreSQL SQL Insights" />
    </td>
  </tr>
</table>

---

## 🏗️ System Architecture (Multi-Server Real-World Stack)

```mermaid
flowchart LR
    Phone["Android / iPhone / Desktop Browser"] --> Web["Commercial Landing (/) + Store App (/app)<br/>Three.js · GSAP · Lenis · Chart.js"]
    Web --> API["FastAPI Backend + WebSockets (:8000)"]
    POS["Billing / POS Webhook"] --> API
    API --> PG["PostgreSQL 16 (:5434)<br/>14 tables + RLS policies"]
    API --> Redis["Redis 7 (:6380)<br/>Cache · Rate Limit · Pub/Sub"]
    API --> Store["Object Storage<br/>Shop-partitioned CSV Archive (S3-ready)"]
    API --> ML["Direct Multi-Horizon Quantile ML<br/>LightGBM + Baselines + PSI Drift"]
    API --> Sched["APScheduler<br/>Automated Daily Refreshes"]
```

| Layer | Technology | Role |
|---|---|---|
| **Marketing Site (`/`)** | HTML/CSS/JS, **Three.js**, **GSAP + ScrollTrigger**, **Lenis** | Interactive 3D hero sculpture, smooth inertia scroll, live ROI savings calculator, pricing, real signup/login |
| **Store App (`/app`)** | Custom responsive SPA + **Chart.js** + PWA `manifest.json` | Mobile-first bottom nav, live `−/+` stock adjustment, WhatsApp supplier POs, expiry tracker, budget planner |
| **Alternate Analytics UI** | **Streamlit** + **Plotly** (`src/frontend/app.py`) | Rapid analytics & SQL query inspection UI |
| **API & Real-Time Layer** | **FastAPI**, **WebSockets**, **APScheduler**, **PyJWT + bcrypt** | REST API, live event broadcast, scheduled daily forecasts, tenant-scoped auth |
| **Primary Database** | **PostgreSQL 16** + SQLAlchemy 2.0 + safe migrations + RLS SQL | Stores shops, users, products, sales, inventory, batches, alerts, forecasts, orders, plans |
| **Cache & Event Bus** | **Redis 7** | Analytics response caching, sign-in rate limiting, multi-worker pub/sub |
| **File Archive** | Shop-partitioned Object Storage (`src/backend/storage.py`) | Durable immutable CSV upload storage (S3 / R2 / MinIO-ready) |
| **ML & Optimization** | **LightGBM 4.7** (with sklearn HGB fallback), `pandas`, `numpy` | Leak-free direct 28-day `p10/p50/p90` quantiles, reorder engine, stock simulator, PSI drift check |

---

## 🤖 Machine Learning Pipeline & Verified Benchmark

- **Direct Multi-Horizon Quantiles:** Predicts `p10`, `p50`, and `p90` across horizons `h = 1..28` days with non-crossing enforcement (`0 <= p10 <= p50 <= p90`).
- **Strict Zero-Leakage Guarantee:** Every sales/price feature (`lag_0/6/13/27`, rolling `7/14/28d` mean/std/max/zero-rate, `same_dow_mean_4w`, `price_ratio_28d`) comes strictly from `date <= origin_date`. Verified by an automated **future-perturbation unit test** (`tests/test_forecasting.py`).
- **Rolling-Origin Cross-Validation:** 3 non-overlapping 28-day holdout folds compared against 4 baselines (`naive_last`, `seasonal_naive_7`, `moving_avg_7`, `moving_avg_28`).
- **Data Drift Monitoring:** Population Stability Index (**PSI**) + mean & zero-rate shift alerts between historical reference and recent sales windows.

### Measured Results (3-Fold Rolling-Origin CV)

> **Honest Dataset Note:** Kaggle M5 CSV files were not present locally during this run, so the benchmark below ran on a deterministic **synthetic retail dataset** (12 SKUs × 240 days = 2,880 rows — **NOT Kaggle M5**). Full details live in [`docs/MODEL_CARD.md`](docs/MODEL_CARD.md). Place M5 CSVs in `./data` and run `python prepare.py && python benchmark.py` to regenerate on real M5 store `CA_1`.

| Model | RMSSE ↓ | WAPE (%) ↓ | MAE ↓ | RMSE ↓ | Pinball `p50` ↓ | 80% Coverage |
|---|---:|---:|---:|---:|---:|---:|
| `naive_last` | 1.1622 | 33.54 | 7.19 | 9.64 | 3.59 | 68.35% |
| `seasonal_naive_7` | 1.2781 | 36.84 | 7.85 | 10.46 | 3.92 | 65.87% |
| `moving_avg_7` | 1.0931 | 33.18 | 7.06 | 9.19 | 3.53 | 75.50% |
| `moving_avg_28` | 0.9318 | 26.44 | 5.66 | 7.78 | 2.83 | 79.86% |
| **`global_lightgbm_quantile`** | **`0.7900`** | **`22.22`** | **`4.76`** | **`6.31`** | **`2.38`** | **67.76%** |

**Simulated Reorder Policy Impact (Final Fold — explicitly simulated stock):**
- **ML Quantile Policy** (`p50` + `p90 − p50` safety buffer): **`93.39%` fill rate**, **`497` stockout units**, **`20.47` avg daily on-hand**
- **Baseline** (`seasonal_naive_7`, no buffer): **`91.12%` fill rate**, **`667` stockout units**, **`34.35` avg daily on-hand**
- **Improvement:** **`−170` stockout units (−25.5%)** and **`+2.27%` fill rate** with lower average stock.

---

## ⚡ 8 Real-Time Features Built In

1. **Live Store Pace Banner** — Compares today/latest day sales against the same weekday’s 4-week average.
2. **India Festival Calendar & Weather Tips** — Forward-looking demand nudges for Diwali, Pongal, Eid, Holi, Onam, New Year, plus *Clear / Rainy / Hot* weather modes.
3. **Live Mobile Stock Adjuster (`−5 / −1 / +1 / +5`)** — Updates PostgreSQL, invalidates Redis cache, recalculates `order_qty`, and broadcasts via WebSocket (`/ws/shop`).
4. **Supplier-Grouped WhatsApp Orders** — Builds ready-to-send `wa.me` purchase order messages grouped by supplier (owner taps Send — no unauthorized auto-messaging).
5. **Weekly Purchase Budget Planner** — Prioritizes urgent items inside your weekly cash limit (`Buy Now` vs `Can Wait`).
6. **Batch Expiry Tracker** — Color-coded expiry countdowns for pharmacies, dairy, and bakery with automatic 30-day alerts.
7. **Alerts Feed & Morning Digest** — Low-stock & expiry alerts + one-tap WhatsApp morning summary generator.
8. **Automatic Billing / POS Sync Webhook** — `POST /integrations/pos-sale` (protected by SHA-256-hashed per-shop `X-Shop-Key`) records live sales and deducts shelf stock automatically.

---

## 🌐 How to Deploy Online (Connect to the Internet)

### Option A — Render Blueprint (Recommended, 3 Clicks)
This repo includes a ready-to-use [`render.yaml`](render.yaml) Blueprint:

1. Open [https://dashboard.render.com](https://dashboard.render.com) and sign in with GitHub.
2. Click **New → Blueprint**, select this repository (`rohitvooda/retail_sales_analysis`), and click **Apply**.
3. Render automatically provisions **PostgreSQL 16**, generates a secure `JWT_SECRET_KEY`, builds the **Docker** image, and deploys your live **HTTPS** URL!
4. After deploy:
   - Open `https://<your-api-url>/` to see the **3D landing page**.
   - Open `https://<your-api-url>/app` on **any Android, iPhone, or laptop anywhere**.
   - *(Optional)* Set `REDIS_URL` from a free [Upstash Redis](https://upstash.com) database for live caching & rate limiting.
   - *(Note)* On Render’s free tier, services sleep after inactivity and Postgres expires after 30 days — upgrade to paid tiers before onboarding paying customers.

### Option B — Docker Compose (VPS / Cloud VM / Local Full Stack)
```bash
cp .env.example .env
# Edit .env with strong POSTGRES_PASSWORD and JWT_SECRET_KEY values
docker compose up --build -d
```
Services started:
- **Commercial Site & Store App + API:** `http://localhost:8000/` and `http://localhost:8000/app`
- **API Docs (Swagger):** `http://localhost:8000/docs`
- **Streamlit Analytics Dashboard:** `http://localhost:8501`
- **PostgreSQL 16:** port `5434` (configurable via `POSTGRES_PORT`)
- **Redis 7:** port `6380` (configurable via `REDIS_PORT`)

See [`DEPLOYMENT.md`](DEPLOYMENT.md) for HTTPS reverse proxy, backups, PostgreSQL Row-Level Security (`src/backend/postgres_rls.sql`), and production checklist.

---

## 📱 How to Use the App After Deploying

1. **Open the live link** (`https://your-domain/` on any phone or desktop).
2. **Create your shop account** — click **Start Free Trial**, enter your shop name, email, password, and usual supplier delivery days.
   - *Just want to explore?* Click **Preview Live App** or **Load Sample Store** to populate 8 products, suppliers, and expiry batches immediately.
3. **Upload your store data (`Add Data`):**
   - Upload your daily **Sales CSV** (`date`, `sku`, `sales`, optional `price`, `category`, `is_event`). Common Excel/POS column names (`sale_date`, `item_id`, `qty`, `unit_price`) are auto-mapped.
   - Upload your **Stock CSV** (`sku`, `on_hand`, `on_order`, `lead_time_days`).
4. **Refresh & check your Order List (`Order List`):**
   - Tap **Refresh List** to generate your 28-day forecast and restock queue.
   - Walk your aisles with your phone and tap **`−5 / −1 / +1 / +5`** to correct real shelf counts live.
   - Open **Send to Suppliers** → tap **Open in WhatsApp to Send** for prefilled supplier orders.
   - Open **Budget Plan** → enter your weekly cash limit (e.g. `₹20,000`) to see what to buy now vs hold.
5. **Track Expiry & Daily Alerts (`Expiry & Alerts`):**
   - Log batch expiry dates for pharmacy, dairy, or bakery items.
   - Tap **Prepare Morning WhatsApp Summary** for a daily digest message.
6. **Check Trends & Reports (`Home`, `Demand`, `Reports`):**
   - Monitor live store pace, upcoming Indian festivals, category mix, and download clean CSV reports anytime.
7. **Automate Sales Sync (`Account → Connect Billing`):**
   - Generate your private **Store Sync Key** and point your POS/billing webhook to `POST /integrations/pos-sale` with header `X-Shop-Key`.
8. **Access from any device:**
   - Sign in with the same email & password on your phone, tablet, or manager’s laptop — every device sees the exact same live PostgreSQL data securely isolated to your shop.

---

## 💻 Local Development & Tests

```powershell
# 1. Install dependencies
python -m pip install -r requirements.txt

# 2. Run the full automated test suite (22 tests)
python -m pytest -v

# 3. Run the 3-fold rolling-origin ML benchmark & update Model Card
python benchmark.py --horizon 28 --folds 3

# 4. Run the unified web + API server (defaults to SQLite if DATABASE_URL unset)
python -m uvicorn src.backend.main:app --host 0.0.0.0 --port 8000
```

Open `http://127.0.0.1:8000` (landing site) or `http://127.0.0.1:8000/app` (store app).

### Kaggle M5 Demo Pipeline (Optional)
Download `calendar.csv`, `sell_prices.csv`, and `sales_train_evaluation.csv` (or `sales_train_validation.csv`) from Kaggle into `./data/`, then:
```powershell
python prepare.py --store CA_1
python train.py --input artifacts/data/m5_ca_1.parquet --horizon 28
python benchmark.py --horizon 28 --folds 3
```
*Check Kaggle’s M5 competition rules before any commercial use; real customers must use their own sales data.*

---

## 💼 Business Model (Pilot Assumptions)

| Plan | Price / Store / Mo* | Max Products | Max Stores | Highlights |
|---|---:|---:|---:|---|
| **Starter** | ₹999 | 100 | 1 | Daily Order List, expiry alerts, budget planner |
| **Growth** | ₹1,999 | 1,000 | 3 | Billing sync, festival/weather tips, full reports |
| **Pro** | ₹2,999 | 10,000 | 10 | Multi-branch access, priority onboarding, custom digests |

*\*Pricing figures are assumptions to test with early customers, not validated market rates. Billing inside the app runs strictly in **test mode** (`PAYMENT_MODE=test`) with HMAC-signed simulated webhooks — no real money is ever charged.*

---

## 🔒 Security & Multi-Tenancy

- Every business table and query is strictly scoped by `shop_id` (proven by automated cross-tenant isolation tests in `tests/test_multi_shop.py`, `tests/test_analytics.py`, and `tests/test_realtime_features.py`).
- Defense-in-depth **PostgreSQL Row-Level Security** script included at [`src/backend/postgres_rls.sql`](src/backend/postgres_rls.sql).
- `bcrypt` password hashing, JWT bearer auth, Redis sign-in rate limiting, SHA-256-hashed POS sync keys, and zero secrets in code (`.env` is gitignored).

---

## 📚 Project Documentation

- [`RESUME_GUIDE.md`](RESUME_GUIDE.md) — Resume bullet points, ML deep-dive, and interview talking points
- [`docs/MODEL_CARD.md`](docs/MODEL_CARD.md) — Exact measured 3-fold benchmark metrics & feature importances
- [`DECISIONS.md`](DECISIONS.md) — Architecture & engineering decision log (`D001`–`D009`)
- [`DEPLOYMENT.md`](DEPLOYMENT.md) — Production deployment, RLS, backups & monitoring checklist

### Repository Structure
```text
├── src/
│   ├── web/                    # Three.js + GSAP + Lenis site (index.html) & store app (app.html)
│   ├── frontend/               # Alternate Streamlit dashboard & PWA manifest.json
│   ├── backend/                # FastAPI, SQLAlchemy 2.0, Redis cache, storage, billing, scheduler, RLS
│   ├── forecasting/            # Metrics, leak-free features, baselines, LightGBM quantiles, benchmark
│   ├── reorder/                # Reorder formula engine & SIMULATED stock backtester
│   ├── monitoring/drift.py     # PSI & mean-shift data drift detector
│   └── data/prepare.py         # Kaggle M5 CA_1 loader & reshaper
├── docs/
│   ├── images/                 # Verified app screenshots rendered in this README
│   └── MODEL_CARD.md           # Rolling-origin ML benchmark report
├── tests/                      # 22 unit, E2E, multi-shop isolation, billing & real-time tests
├── prepare.py · train.py · benchmark.py
├── Dockerfile · docker-compose.yml · render.yaml · .env.example
└── SQL - Retail Sales Analysis_utf .csv · sql_query_p1.sql  # Preserved legacy SQL project files
```

---

<div align="center">
  Built for real retail shops — designed to show end-to-end <b>Applied ML + Full-Stack Systems Engineering</b>.<br/>
  <sub>Original PostgreSQL transactional SQL analysis files (<code>SQL - Retail Sales Analysis_utf .csv</code> &amp; <code>sql_query_p1.sql</code>) are preserved intact in the repo root.</sub>
</div>
