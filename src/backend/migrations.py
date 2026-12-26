"""Idempotent schema migrations for newly added columns on existing databases."""

from __future__ import annotations

import logging

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine

logger = logging.getLogger(__name__)

_COLUMN_ADDITIONS: dict[str, list[tuple[str, str, str]]] = {
    "shops": [
        ("weekly_budget_inr", "DOUBLE PRECISION", "REAL"),
        ("weather_condition", "VARCHAR(24) NOT NULL DEFAULT 'normal'", "VARCHAR(24) NOT NULL DEFAULT 'normal'"),
        ("pos_token_hash", "VARCHAR(128)", "VARCHAR(128)"),
    ],
    "products": [
        ("supplier_name", "VARCHAR(160) NOT NULL DEFAULT 'General Supplier'", "VARCHAR(160) NOT NULL DEFAULT 'General Supplier'"),
        ("supplier_phone", "VARCHAR(40)", "VARCHAR(40)"),
    ],
}


def apply_safe_migrations(engine: Engine) -> None:
    """Safely add new columns to existing PostgreSQL or SQLite tables without data loss."""
    inspector = inspect(engine)
    dialect = engine.dialect.name
    existing_tables = set(inspector.get_table_names())

    with engine.begin() as conn:
        for table, cols in _COLUMN_ADDITIONS.items():
            if table not in existing_tables:
                continue
            existing_cols = {c["name"] for c in inspector.get_columns(table)}
            for col_name, pg_type, sqlite_type in cols:
                if col_name in existing_cols:
                    continue
                col_type = pg_type if dialect == "postgresql" else sqlite_type
                sql = f"ALTER TABLE {table} ADD COLUMN {col_name} {col_type}"
                conn.execute(text(sql))
                logger.info("Applied schema migration: %s", sql)
