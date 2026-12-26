# ShelfSense — Forecasting Model Card & Benchmark

- **Dataset:** SYNTHETIC RETAIL BENCHMARK (12 SKUs x 240 days — NOT Kaggle M5)
- **Engine:** `lightgbm` (direct multi-horizon quantile regressors: `p10`, `p50`, `p90`)
- **Validation:** 3-fold rolling-origin time-based cross-validation (`horizon=28` days, zero future leakage)
- **Scale:** 12 SKUs, 2,880 SKU-day rows

## Mean Accuracy Across Folds

| Model | RMSSE | WAPE (%) | MAE | RMSE | Pinball p50 | 80% Coverage (%) |
|---|---:|---:|---:|---:|---:|---:|
| `naive_last` | 1.1622 | 33.5424 | 7.1875 | 9.6439 | 3.5938 | 68.3532 |
| `seasonal_naive_7` | 1.2781 | 36.8415 | 7.8482 | 10.4578 | 3.9241 | 65.873 |
| `moving_avg_7` | 1.0931 | 33.1794 | 7.0582 | 9.1894 | 3.5291 | 75.496 |
| `moving_avg_28` | 0.9318 | 26.4429 | 5.6599 | 7.7757 | 2.83 | 79.8611 |
| `global_lightgbm_quantile` | 0.79 | 22.2172 | 4.7579 | 6.3137 | 2.379 | 67.7579 |

## Simulated Reorder Policy Comparison (Final Fold)

> SIMULATED STOCK (M5 and backtests do not contain actual warehouse inventory)

| Policy | Fill Rate (%) | Stockout Units | Stockout SKU-Days | Ending On-Hand |
|---|---:|---:|---:|---:|
| ML Quantile (`p50` + `p90-p50` safety) | 93.39 | 497.0 | 75 | 108.0 |
| Baseline (`seasonal_naive_7`, no buffer) | 91.12 | 667.0 | 69 | 37.0 |

## Top Feature Importances (p50 Model)

| Feature | Importance (%) |
|---|---:|
| `day_of_month` | 18.29 |
| `same_dow_mean_4w` | 10.24 |
| `week_of_year` | 7.88 |
| `dow` | 6.9 |
| `roll_mean_28` | 6.88 |
| `sku_code` | 5.6 |
| `price_at_origin` | 4.14 |
| `dow_sin` | 3.38 |
| `roll_mean_14` | 3.29 |
| `month` | 3.26 |
