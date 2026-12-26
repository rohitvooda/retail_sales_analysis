"""Durable object-storage service for shop-scoped CSV uploads & archives.

Stores every uploaded sales and inventory file partitioned by `shop_<id>/` inside
`OBJECT_STORAGE_DIR` (backed by a Docker volume in production). Can be swapped to
S3 / Cloudflare R2 / MinIO later with the same interface.
"""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.backend.config import get_settings


def _safe_name(filename: str) -> str:
    base = Path(filename or "upload.csv").name
    cleaned = re.sub(r"[^a-zA-Z0-9._-]+", "_", base).strip("_")
    return cleaned or "upload.csv"


def _root_dir() -> Path:
    root = Path(get_settings().object_storage_dir)
    root.mkdir(parents=True, exist_ok=True)
    return root


def save_shop_upload(shop_id: int, category: str, filename: str, raw_bytes: bytes) -> dict[str, Any]:
    """Persist raw uploaded bytes under `shop_<id>/<category>/` with SHA-256 fingerprint."""
    shop_dir = _root_dir() / f"shop_{shop_id}" / _safe_name(category)
    shop_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    sha = hashlib.sha256(raw_bytes).hexdigest()
    target = shop_dir / f"{ts}_{sha[:10]}_{_safe_name(filename)}"
    target.write_bytes(raw_bytes)
    return {
        "object_key": f"shop_{shop_id}/{category}/{target.name}",
        "bytes": len(raw_bytes),
        "sha256": sha[:16],
    }


def list_shop_uploads(shop_id: int, limit: int = 20) -> list[dict[str, Any]]:
    shop_dir = _root_dir() / f"shop_{shop_id}"
    if not shop_dir.exists():
        return []
    files = sorted((p for p in shop_dir.rglob("*") if p.is_file()), key=lambda p: p.stat().st_mtime, reverse=True)
    return [
        {
            "category": p.parent.name,
            "filename": p.name,
            "size_bytes": p.stat().st_size,
            "uploaded_at": datetime.fromtimestamp(p.stat().st_mtime, tz=timezone.utc).isoformat(),
        }
        for p in files[:limit]
    ]


def delete_shop_uploads(shop_id: int) -> int:
    shop_dir = _root_dir() / f"shop_{shop_id}"
    if not shop_dir.exists():
        return 0
    removed = 0
    for p in shop_dir.rglob("*"):
        if p.is_file():
            p.unlink(missing_ok=True)
            removed += 1
    return removed


def storage_health() -> dict[str, Any]:
    try:
        root = _root_dir()
        return {"status": "ok", "writable": root.exists()}
    except Exception:
        return {"status": "error", "writable": False}
