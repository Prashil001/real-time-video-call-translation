import asyncio
import json
import logging
from collections import defaultdict

from fastapi import WebSocket


logger = logging.getLogger("room-connection-manager")


class RoomConnectionManager:
    def __init__(self) -> None:
        self._rooms: dict[str, dict[str, WebSocket]] = defaultdict(dict)
        self._lock = asyncio.Lock()

    async def connect(self, room_id: str, user_id: str, websocket: WebSocket) -> None:
        async with self._lock:
            self._rooms[room_id][user_id] = websocket
        logger.info("User %s joined room %s", user_id, room_id)

    async def disconnect(self, room_id: str, user_id: str) -> None:
        async with self._lock:
            room = self._rooms.get(room_id)
            if not room:
                return

            room.pop(user_id, None)
            if not room:
                self._rooms.pop(room_id, None)
        logger.info("User %s left room %s", user_id, room_id)

    async def broadcast_to_room(self, room_id: str, payload: dict) -> None:
        async with self._lock:
            sockets = list(self._rooms.get(room_id, {}).items())

        if not sockets:
            return

        serialized = json.dumps(payload)
        stale_connections: list[str] = []

        for user_id, socket in sockets:
            try:
                await socket.send_text(serialized)
            except Exception:  # noqa: BLE001
                logger.warning("Dropping stale websocket for user %s in room %s", user_id, room_id)
                stale_connections.append(user_id)

        for user_id in stale_connections:
            await self.disconnect(room_id, user_id)

    async def shutdown(self) -> None:
        async with self._lock:
            sockets = [socket for room in self._rooms.values() for socket in room.values()]
            self._rooms.clear()

        for socket in sockets:
            try:
                await socket.close()
            except Exception:  # noqa: BLE001
                pass
