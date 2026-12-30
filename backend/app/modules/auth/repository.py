from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.time_utils import utc_now
from app.modules.auth.models import McpApiToken, RefreshToken, User


class AuthRepository:
    """Data access layer for users, refresh_tokens, and mcp_api_tokens."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_user_by_id(self, user_id: UUID) -> User | None:
        stmt = select(User).where(User.id == user_id, User.deleted_at.is_(None))
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_user_by_username(self, username: str) -> User | None:
        stmt = select(User).where(
            func.lower(User.username) == username.lower(),
            User.deleted_at.is_(None),
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_users(self) -> list[User]:
        stmt = (
            select(User)
            .where(User.deleted_at.is_(None))
            .order_by(User.created_at.asc())
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def count_owners(self) -> int:
        stmt = (
            select(func.count())
            .select_from(User)
            .where(User.role == "OWNER", User.deleted_at.is_(None))
        )
        result = await self._session.execute(stmt)
        return int(result.scalar_one())

    async def lock_active_owner_ids(self) -> list[UUID]:
        """Pessimistic lock on active non-deleted OWNER rows (ADR-002)."""
        stmt = (
            select(User.id)
            .where(
                User.role == "OWNER",
                User.is_active.is_(True),
                User.deleted_at.is_(None),
            )
            .with_for_update()
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def create_user(
        self,
        *,
        username: str,
        password_hash: str,
        full_name: str,
        role: str,
    ) -> User:
        user = User(
            id=uuid4(),
            username=username,
            password_hash=password_hash,
            full_name=full_name,
            role=role,
            is_active=True,
            deleted_at=None,
            created_at=utc_now(),
        )
        self._session.add(user)
        await self._session.flush()
        return user

    async def create_refresh_token(
        self,
        *,
        user_id: UUID,
        token_hash: str,
        device_label: str,
        ip_address: str | None,
        expires_at: datetime,
    ) -> RefreshToken:
        token = RefreshToken(
            id=uuid4(),
            user_id=user_id,
            token_hash=token_hash,
            replaced_by_id=None,
            device_label=device_label,
            ip_address=ip_address,
            expires_at=expires_at,
            revoked_at=None,
            created_at=utc_now(),
        )
        self._session.add(token)
        await self._session.flush()
        return token

    async def get_refresh_token_by_hash_for_update(self, token_hash: str) -> RefreshToken | None:
        stmt = (
            select(RefreshToken)
            .where(RefreshToken.token_hash == token_hash)
            .with_for_update()
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_refresh_token_by_id(self, token_id: UUID) -> RefreshToken | None:
        stmt = select(RefreshToken).where(RefreshToken.id == token_id)
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_active_sessions(self, user_id: UUID, now: datetime) -> list[RefreshToken]:
        stmt = (
            select(RefreshToken)
            .where(
                RefreshToken.user_id == user_id,
                RefreshToken.revoked_at.is_(None),
                RefreshToken.expires_at > now,
            )
            .order_by(RefreshToken.created_at.desc())
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def revoke_refresh_chain(self, root_token: RefreshToken, now: datetime) -> int:
        """Walk forward along replaced_by_id revoking the entire rotation lineage."""
        revoked_count = 0
        visited: set[UUID] = set()
        current: RefreshToken | None = root_token

        while current is not None and current.id not in visited:
            visited.add(current.id)
            if current.revoked_at is None:
                current.revoked_at = now
                revoked_count += 1
            if current.replaced_by_id is None:
                break
            stmt = (
                select(RefreshToken)
                .where(RefreshToken.id == current.replaced_by_id)
                .with_for_update()
            )
            res = await self._session.execute(stmt)
            current = res.scalar_one_or_none()

        await self._session.flush()
        return revoked_count

    async def revoke_all_user_refresh_tokens(self, user_id: UUID, now: datetime) -> int:
        stmt = (
            update(RefreshToken)
            .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        result = await self._session.execute(stmt)
        return int(result.rowcount or 0)

    async def create_mcp_token(
        self,
        *,
        user_id: UUID,
        label: str,
        token_prefix: str,
        token_hash: str,
        expires_at: datetime | None,
    ) -> McpApiToken:
        token = McpApiToken(
            id=uuid4(),
            user_id=user_id,
            label=label,
            token_prefix=token_prefix,
            token_hash=token_hash,
            last_used_at=None,
            expires_at=expires_at,
            revoked_at=None,
            created_at=utc_now(),
        )
        self._session.add(token)
        await self._session.flush()
        return token

    async def get_mcp_token_by_id(self, token_id: UUID) -> McpApiToken | None:
        stmt = select(McpApiToken).where(McpApiToken.id == token_id)
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_mcp_tokens(self, user_id: UUID | None = None) -> list[McpApiToken]:
        stmt = select(McpApiToken).order_by(McpApiToken.created_at.desc())
        if user_id is not None:
            stmt = stmt.where(McpApiToken.user_id == user_id)
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def revoke_all_user_mcp_tokens(self, user_id: UUID, now: datetime) -> int:
        stmt = (
            update(McpApiToken)
            .where(McpApiToken.user_id == user_id, McpApiToken.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        result = await self._session.execute(stmt)
        return int(result.rowcount or 0)
