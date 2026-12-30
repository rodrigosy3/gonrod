import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass
from uuid import UUID


@dataclass(frozen=True, slots=True)
class WsTicketRecord:
    user_id: UUID
    username: str
    role: str
    expires_at: float


def looks_like_jwt(value: str) -> bool:
    """Detect whether a string resembles a JWT (eyJ... header or 3-segment token)."""
    stripped = value.strip()
    if not stripped:
        return False
    if stripped.startswith("eyJ"):
        return True
    parts = stripped.split(".")
    return len(parts) == 3 and all(len(part) >= 4 for part in parts)


class WsTicketStore:
    """In-memory single-use ephemeral ticket store for /ws handshakes (--workers 1)."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._tickets: dict[str, WsTicketRecord] = {}
        self._clock = clock

    def purge_expired(self) -> int:
        now = self._clock()
        expired_keys = [
            key for key, record in self._tickets.items() if record.expires_at <= now
        ]
        for key in expired_keys:
            self._tickets.pop(key, None)
        return len(expired_keys)

    def issue_ticket(
        self,
        *,
        user_id: UUID,
        username: str,
        role: str,
        ttl_seconds: int = 30,
    ) -> tuple[str, int]:
        """Issue a 32-byte URL-safe opaque single-use ticket with strict TTL."""
        self.purge_expired()
        ticket = secrets.token_urlsafe(32)
        expires_at = self._clock() + ttl_seconds
        self._tickets[ticket] = WsTicketRecord(
            user_id=user_id,
            username=username,
            role=role,
            expires_at=expires_at,
        )
        return ticket, ttl_seconds

    def consume_ticket(self, ticket: str) -> WsTicketRecord | None:
        """Atomically consume and delete a single-use ticket if valid and unexpired."""
        if not ticket or looks_like_jwt(ticket):
            return None
        record = self._tickets.pop(ticket, None)
        self.purge_expired()
        if record is None:
            return None
        if self._clock() > record.expires_at:
            return None
        return record

    def revoke_user_tickets(self, user_id: UUID) -> int:
        """Remove all pending unconsumed tickets for a given user."""
        target_keys = [
            key for key, record in self._tickets.items() if record.user_id == user_id
        ]
        for key in target_keys:
            self._tickets.pop(key, None)
        return len(target_keys)


ws_ticket_store = WsTicketStore()
