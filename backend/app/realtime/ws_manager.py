import asyncio
import logging
from collections import defaultdict
from collections.abc import Awaitable, Callable
from datetime import date
from typing import Any
from uuid import UUID

from fastapi import WebSocket, WebSocketDisconnect

from app.core.time_utils import to_local_datetime, utc_now
from app.core.ws_tickets import WsTicketStore, looks_like_jwt, ws_ticket_store

logger = logging.getLogger(__name__)

WS_POLICY_VIOLATION = 1008
FIRST_FRAME_AUTH_TIMEOUT_SECONDS = 5.0

ActiveUserChecker = Callable[[UUID], Awaitable[bool]]


class WebSocketManager:
    """In-memory WebSocket connection hub for single-worker modular monolith."""

    def __init__(self) -> None:
        self._connections_by_user: dict[UUID, set[WebSocket]] = defaultdict(set)

    @property
    def active_connection_count(self) -> int:
        return sum(len(sockets) for sockets in self._connections_by_user.values())

    def register(self, user_id: UUID, websocket: WebSocket) -> None:
        self._connections_by_user[user_id].add(websocket)

    def unregister(self, user_id: UUID, websocket: WebSocket) -> None:
        sockets = self._connections_by_user.get(user_id)
        if not sockets:
            return
        sockets.discard(websocket)
        if not sockets:
            self._connections_by_user.pop(user_id, None)

    async def disconnect_user(
        self,
        user_id: UUID,
        code: int = WS_POLICY_VIOLATION,
        reason: str = "Sesión finalizada",
    ) -> int:
        """Close and remove all active WebSocket connections belonging to user_id."""
        sockets = list(self._connections_by_user.pop(user_id, set()))
        closed = 0
        for ws in sockets:
            try:
                await ws.close(code=code, reason=reason)
                closed += 1
            except Exception:
                logger.debug("Ignoring close error for already-disconnected WebSocket.")
        return closed

    async def broadcast_event(
        self,
        *,
        event: str,
        business_date: date | str,
        data: dict[str, Any],
        timezone: str = "America/Lima",
    ) -> None:
        """Emit standard post-commit event envelope to all connected clients."""
        timestamp_str = (
            to_local_datetime(utc_now(), timezone=timezone)
            .replace(microsecond=0)
            .isoformat()
        )
        bdate_str = (
            business_date.isoformat() if isinstance(business_date, date) else business_date
        )
        envelope = {
            "event": event,
            "timestamp": timestamp_str,
            "business_date": bdate_str,
            "data": data,
        }
        stale: list[tuple[UUID, WebSocket]] = []
        for user_id, sockets in list(self._connections_by_user.items()):
            for ws in list(sockets):
                try:
                    await ws.send_json(envelope)
                except Exception:
                    stale.append((user_id, ws))
        for user_id, ws in stale:
            self.unregister(user_id, ws)


ws_manager = WebSocketManager()


def _has_forbidden_query_params(websocket: WebSocket) -> bool:
    """Detect forbidden ?token= param or any JWT-like query parameter value without logging it."""
    for key, value in websocket.query_params.multi_items():
        if key.lower() in {"token", "access_token", "jwt", "authorization"}:
            return True
        if looks_like_jwt(value):
            return True
    return False


async def handle_websocket_connection(
    websocket: WebSocket,
    *,
    ticket_store: WsTicketStore = ws_ticket_store,
    manager: WebSocketManager = ws_manager,
    is_user_active: ActiveUserChecker | None = None,
) -> None:
    """Authenticate /ws via ephemeral single-use ticket and maintain connection lifecycle."""
    if _has_forbidden_query_params(websocket):
        logger.warning("Rejected /ws handshake due to forbidden query parameter policy.")
        await websocket.close(code=WS_POLICY_VIOLATION)
        return

    query_ticket = websocket.query_params.get("ticket")
    record = None

    if query_ticket is not None:
        record = ticket_store.consume_ticket(query_ticket)
        if record is None or record.role == "CUSTOMER":
            logger.warning("Rejected /ws handshake with invalid or expired query ticket.")
            await websocket.close(code=WS_POLICY_VIOLATION)
            return
        if is_user_active is not None and not await is_user_active(record.user_id):
            logger.warning("Rejected /ws handshake for inactive user_id=%s.", record.user_id)
            await websocket.close(code=WS_POLICY_VIOLATION)
            return
        await websocket.accept()
    else:
        await websocket.accept()
        try:
            first_frame = await asyncio.wait_for(
                websocket.receive_json(),
                timeout=FIRST_FRAME_AUTH_TIMEOUT_SECONDS,
            )
        except Exception:
            logger.warning("Rejected /ws connection: missing valid auth frame within timeout.")
            await websocket.close(code=WS_POLICY_VIOLATION)
            return

        if not isinstance(first_frame, dict) or first_frame.get("type") != "auth":
            logger.warning("Rejected /ws connection: first frame was not auth type.")
            await websocket.close(code=WS_POLICY_VIOLATION)
            return

        frame_ticket = first_frame.get("ticket")
        if not isinstance(frame_ticket, str) or looks_like_jwt(frame_ticket):
            logger.warning("Rejected /ws connection: invalid auth frame ticket format.")
            await websocket.close(code=WS_POLICY_VIOLATION)
            return

        record = ticket_store.consume_ticket(frame_ticket)
        if record is None or record.role == "CUSTOMER":
            logger.warning("Rejected /ws connection: invalid or expired frame ticket.")
            await websocket.close(code=WS_POLICY_VIOLATION)
            return
        if is_user_active is not None and not await is_user_active(record.user_id):
            logger.warning("Rejected /ws connection for inactive user_id=%s.", record.user_id)
            await websocket.close(code=WS_POLICY_VIOLATION)
            return

    manager.register(record.user_id, websocket)
    try:
        while True:
            message = await websocket.receive_json()
            if isinstance(message, dict) and message.get("type") == "ping":
                await websocket.send_json({"type": "pong"})
    except WebSocketDisconnect:
        pass
    except Exception:
        logger.debug("WebSocket receive loop closed for user_id=%s.", record.user_id)
    finally:
        manager.unregister(record.user_id, websocket)
