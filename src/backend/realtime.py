"""In-process WebSocket broadcast manager with Redis pub/sub fan-out support."""

from __future__ import annotations

import asyncio
import json
import logging
from collections import defaultdict
from typing import Any

from fastapi import WebSocket

from src.backend.cache import _get_client as get_redis_client

logger = logging.getLogger(__name__)


class ShopRealtimeHub:
    """Tracks live WebSocket connections per shop and publishes events to Redis."""

    def __init__(self) -> None:
        self._connections: dict[int, set[WebSocket]] = defaultdict(set)

    async def connect(self, shop_id: int, ws: WebSocket) -> None:
        await ws.accept()
        self._connections[shop_id].add(ws)

    def disconnect(self, shop_id: int, ws: WebSocket) -> None:
        conns = self._connections.get(shop_id)
        if conns and ws in conns:
            conns.discard(ws)

    def publish_redis_event(self, shop_id: int, event_type: str, payload: dict[str, Any]) -> None:
        """Fire-and-forget Redis pub/sub publish (multi-worker safe)."""
        client = get_redis_client()
        if client is None:
            return
        try:
            message = json.dumps({"shop_id": shop_id, "event": event_type, "data": payload}, default=str)
            client.publish(f"shop:{shop_id}:events", message)
        except Exception:
            pass

    async def broadcast_shop_event(self, shop_id: int, event_type: str, payload: dict[str, Any]) -> None:
        self.publish_redis_event(shop_id, event_type, payload)
        conns = list(self._connections.get(shop_id, set()))
        if not conns:
            return
        msg = json.dumps({"event": event_type, "data": payload}, default=str)
        dead: list[WebSocket] = []
        for ws in conns:
            try:
                await ws.send_text(msg)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.disconnect(shop_id, ws)

    def emit_sync(self, shop_id: int, event_type: str, payload: dict[str, Any]) -> None:
        """Helper callable from synchronous route handlers."""
        self.publish_redis_event(shop_id, event_type, payload)
        try:
            loop = asyncio.get_running_loop()
            loop.create_task(self.broadcast_shop_event(shop_id, event_type, payload))
        except RuntimeError:
            # No active event loop in sync threadpool — Redis pub/sub already notified
            pass


realtime_hub = ShopRealtimeHub()
