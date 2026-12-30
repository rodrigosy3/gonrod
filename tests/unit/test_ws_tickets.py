import logging
from uuid import UUID, uuid4

import pytest
from app.core.ws_tickets import WsTicketStore, ws_ticket_store
from app.main import create_app
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect


def test_ws_ticket_store_single_use_and_ttl_expiration() -> None:
    current_time = 1000.0
    store = WsTicketStore(clock=lambda: current_time)
    user_id = uuid4()

    ticket, ttl = store.issue_ticket(
        user_id=user_id,
        username="cajero1",
        role="CASHIER",
        ttl_seconds=30,
    )
    assert ttl == 30
    assert len(ticket) >= 43

    # First consumption succeeds
    consumed = store.consume_ticket(ticket)
    assert consumed is not None
    assert consumed.user_id == user_id
    assert consumed.role == "CASHIER"

    # Immediate second reuse fails
    assert store.consume_ticket(ticket) is None

    # Expired ticket fails after 30s TTL
    expiring_ticket, _ = store.issue_ticket(
        user_id=user_id,
        username="cajero1",
        role="CASHIER",
        ttl_seconds=30,
    )
    current_time += 30.1
    assert store.consume_ticket(expiring_ticket) is None


def test_websocket_rejects_missing_reused_and_jwt_query_without_leaking_logs(
    caplog: pytest.LogCaptureFixture,
) -> None:
    app = create_app()
    app.state.skip_bootstrap = True

    async def _always_active(_uid: UUID) -> bool:
        return True

    app.state.ws_user_active_checker = _always_active

    fake_jwt = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiJzZWNyZXQifQ.signature123"
    secret_query_token = "super_secret_token_in_url_999"

    with TestClient(app) as client:
        # 1. Reject ?token=... with 1008 and zero secret leakage in logs
        with (
            caplog.at_level(logging.DEBUG),
            pytest.raises(WebSocketDisconnect) as exc_token,
            client.websocket_connect(f"/ws?token={secret_query_token}"),
        ):
            pass
        assert exc_token.value.code == 1008
        assert secret_query_token not in caplog.text

        # 2. Reject JWT passed in ?ticket=eyJ... with 1008 and zero JWT leakage in logs
        caplog.clear()
        with (
            caplog.at_level(logging.DEBUG),
            pytest.raises(WebSocketDisconnect) as exc_jwt,
            client.websocket_connect(f"/ws?ticket={fake_jwt}"),
        ):
            pass
        assert exc_jwt.value.code == 1008
        assert fake_jwt not in caplog.text

        # 3. Reject invalid/unknown ticket
        with (
            pytest.raises(WebSocketDisconnect) as exc_invalid,
            client.websocket_connect("/ws?ticket=non_existent_opaque_ticket"),
        ):
            pass
        assert exc_invalid.value.code == 1008

        # 4. Valid single-use ticket connects once and rejects second reuse
        user_id = uuid4()
        valid_ticket, _ = ws_ticket_store.issue_ticket(
            user_id=user_id,
            username="owner",
            role="OWNER",
            ttl_seconds=30,
        )
        with client.websocket_connect(f"/ws?ticket={valid_ticket}") as ws:
            ws.send_json({"type": "ping"})
            assert ws.receive_json() == {"type": "pong"}

        with (
            pytest.raises(WebSocketDisconnect) as exc_reused,
            client.websocket_connect(f"/ws?ticket={valid_ticket}"),
        ):
            pass
        assert exc_reused.value.code == 1008

        # 5. Alternative first-frame auth succeeds with fresh ticket and rejects invalid frame
        frame_ticket, _ = ws_ticket_store.issue_ticket(
            user_id=user_id,
            username="owner",
            role="OWNER",
            ttl_seconds=30,
        )
        with client.websocket_connect("/ws") as ws_frame:
            ws_frame.send_json({"type": "auth", "ticket": frame_ticket})
            ws_frame.send_json({"type": "ping"})
            assert ws_frame.receive_json() == {"type": "pong"}

        with (
            pytest.raises(WebSocketDisconnect) as exc_bad_frame,
            client.websocket_connect("/ws") as ws_bad,
        ):
            ws_bad.send_json({"type": "auth", "ticket": fake_jwt})
            ws_bad.receive_json()
        assert exc_bad_frame.value.code == 1008
