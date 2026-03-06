"""
app/core/websocket_manager.py — Real-time Connection Manager
Manages per-meeting WebSocket connections and broadcasts updates.
"""
from __future__ import annotations

import asyncio
import json
import logging
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Dict, List

from fastapi import WebSocket

logger = logging.getLogger(__name__)


class ConnectionManager:
    """
    Manages WebSocket connections grouped by meeting_id.
    Thread-safe for use with asyncio (single-threaded event loop).
    """

    def __init__(self):
        # meeting_id → list of active WebSocket connections
        self._connections: Dict[str, List[WebSocket]] = defaultdict(list)
        self._lock = asyncio.Lock()

    async def connect(self, websocket: WebSocket, meeting_id: str) -> None:
        await websocket.accept()
        async with self._lock:
            self._connections[meeting_id].append(websocket)
        logger.info("WS connected: meeting=%s total=%d", meeting_id, self.count(meeting_id))

    async def disconnect(self, websocket: WebSocket, meeting_id: str) -> None:
        async with self._lock:
            conns = self._connections.get(meeting_id, [])
            if websocket in conns:
                conns.remove(websocket)
        logger.info("WS disconnected: meeting=%s remaining=%d", meeting_id, self.count(meeting_id))

    def count(self, meeting_id: str) -> int:
        return len(self._connections.get(meeting_id, []))

    async def broadcast_to_meeting(
        self, meeting_id: str, event_type: str, data: Any
    ) -> None:
        """Send a JSON message to all clients in a meeting."""
        message = json.dumps(
            {
                "event": event_type,
                "data": data,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
        )
        dead: List[WebSocket] = []
        connections = list(self._connections.get(meeting_id, []))
        for ws in connections:
            try:
                await ws.send_text(message)
            except Exception:
                dead.append(ws)

        # Cleanup dead connections
        if dead:
            async with self._lock:
                for ws in dead:
                    try:
                        self._connections[meeting_id].remove(ws)
                    except ValueError:
                        pass

    async def send_to_socket(self, websocket: WebSocket, event_type: str, data: Any) -> None:
        """Send a message to a single WebSocket connection."""
        message = json.dumps(
            {
                "event": event_type,
                "data": data,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
        )
        await websocket.send_text(message)

    # ── Convenience broadcast helpers ────────────────────────────────────

    async def broadcast_transcript(self, meeting_id: str, segment: dict) -> None:
        await self.broadcast_to_meeting(meeting_id, "transcript_segment", segment)

    async def broadcast_summary_update(self, meeting_id: str, summary: str) -> None:
        await self.broadcast_to_meeting(meeting_id, "summary_update", {"summary": summary})

    async def broadcast_action_items(self, meeting_id: str, items: list) -> None:
        await self.broadcast_to_meeting(meeting_id, "action_items_update", {"items": items})

    async def broadcast_participant_event(
        self, meeting_id: str, event: str, user_info: dict
    ) -> None:
        await self.broadcast_to_meeting(meeting_id, event, user_info)  # "participant_joined" etc.

    async def broadcast_meeting_ended(self, meeting_id: str) -> None:
        await self.broadcast_to_meeting(meeting_id, "meeting_ended", {"meeting_id": meeting_id})


# Singleton instance shared across the application
ws_manager = ConnectionManager()
