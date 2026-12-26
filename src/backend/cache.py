"""Redis-backed cache & rate-limiting service with graceful local fallback.

Connects the API server to Redis for:
  - Fast shop-scoped dashboard response caching (auto-invalidated on writes)
  - Login brute-force protection / rate limiting
If Redis is not configured or temporarily unreachable (e.g., isolated unit tests),
operations degrade safely to no-op caching without crashing the app.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from src.backend.config import get_settings

logger = logging.getLogger(__name__)

_client = None
_client_url: str | None = None


def _get_client():
    global _client, _client_url
    url = get_settings().redis_url.strip()
    if not url:
        return None
    if _client is not None and _client_url == url:
        return _client
    try:
        import redis

        _client = redis.Redis.from_url(
            url,
            decode_responses=True,
            socket_connect_timeout=1.5,
            socket_timeout=1.5,
        )
        _client_url = url
        return _client
    except Exception as exc:
        logger.warning("Redis unavailable; continuing without cache: %s", exc)
        _client = None
        return None


def redis_health() -> dict[str, Any]:
    client = _get_client()
    if client is None:
        return {"configured": False, "status": "disabled"}
    try:
        pong = client.ping()
        return {"configured": True, "status": "ok" if pong else "error"}
    except Exception:
        return {"configured": True, "status": "unreachable"}


def cache_get_json(key: str) -> Any | None:
    client = _get_client()
    if client is None:
        return None
    try:
        raw = client.get(key)
        return json.loads(raw) if raw else None
    except Exception:
        return None


def cache_set_json(key: str, value: Any, ttl_seconds: int = 120) -> None:
    client = _get_client()
    if client is None:
        return
    try:
        client.setex(key, ttl_seconds, json.dumps(value, default=str))
    except Exception:
        pass


def invalidate_shop_cache(shop_id: int) -> None:
    client = _get_client()
    if client is None:
        return
    pattern = f"shop:{shop_id}:*"
    try:
        keys = list(client.scan_iter(match=pattern, count=100))
        if keys:
            client.delete(*keys)
    except Exception:
        pass


def check_login_rate_limit(identifier: str, max_attempts: int = 12, window_seconds: int = 300) -> bool:
    """Return True if login attempt is allowed, False if throttled."""
    client = _get_client()
    if client is None:
        return True
    key = f"rl:login:{identifier.lower().strip()}"
    try:
        current = client.incr(key)
        if current == 1:
            client.expire(key, window_seconds)
        return int(current) <= max_attempts
    except Exception:
        return True


def reset_login_rate_limit(identifier: str) -> None:
    client = _get_client()
    if client is None:
        return
    try:
        client.delete(f"rl:login:{identifier.lower().strip()}")
    except Exception:
        pass
