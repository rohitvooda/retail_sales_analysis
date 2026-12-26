# Deployment Guide — ShelfSense

## 1. Local Docker Compose (Recommended)

```powershell
Copy-Item .env.example .env
# Edit .env with strong values for POSTGRES_PASSWORD and JWT_SECRET_KEY
docker compose up --build
```

Services:
- FastAPI Backend & Swagger docs: `http://localhost:8000/docs`
- Streamlit Dashboard: `http://localhost:8501`
- PostgreSQL 16: `localhost:5432`

> **Note:** `src/backend/postgres_rls.sql` is mounted into PostgreSQL's init directory for optional defense-in-depth Row-Level Security. Before running the app with RLS enforced on a non-superuser role, set `SET LOCAL app.current_shop_id = '<shop_id>'` inside each request transaction.

## 2. Production Checklist (Before Going Public)

1. **Secrets:** Generate a unique 48-byte `JWT_SECRET_KEY` and strong `POSTGRES_PASSWORD`. Set `APP_ENV=production`. The app refuses to start in production without `JWT_SECRET_KEY`.
2. **Database:** Use managed PostgreSQL (RDS / Supabase / Neon / Cloud SQL) with automated daily backups and TLS (`?sslmode=require`).
3. **HTTPS:** Place Nginx, Caddy, or a cloud load balancer in front of both ports (`8000`, `8501`) with TLS certificates.
4. **Scheduler:** If running multiple API replicas, set `ENABLE_SCHEDULER=false` on web replicas and run a single dedicated worker container with `ENABLE_SCHEDULER=true` so daily forecasts don't execute twice.
5. **Payments:** Keep `PAYMENT_MODE=test` until you integrate a real provider (e.g., Razorpay / Stripe) in a sandbox first, pass legal/tax review, and explicitly approve switching to live keys.
6. **Data Licensing:** M5 (Walmart US) data is strictly for demo/research. Confirm Kaggle's M5 competition rules before any commercial use; production customers must upload only their own sales data.
7. **Logging & Alerts:** Logs are emitted as single-line JSON (`LOG_FORMAT=json`) with `request_id`, `status_code`, and `duration_ms`. Ship stdout to CloudWatch / Datadog / Grafana Loki and alert on 5xx spikes or `DRIFT` reports.
8. **CORS:** Restrict `CORS_ORIGINS` to your exact HTTPS dashboard domain.

## 3. Running Backups & Health Checks

- Health endpoint: `GET /health` → `{"status": "ok", ...}`
- Postgres backup: `pg_dump -Fc "$DATABASE_URL" > backup_$(date +%F).dump`
