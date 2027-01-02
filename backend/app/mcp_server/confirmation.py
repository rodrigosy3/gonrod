from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from fastmcp import Context
from fastmcp.exceptions import ToolError
from mcp import MCPError
from mcp import types as mcp_types
from pydantic import BaseModel, Field
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession, AsyncSessionTransaction

from app.core.exceptions import ForbiddenError, NotFoundError, ValidationAppError
from app.mcp_server.server import (
    McpAuthContext,
    get_mcp_auth_context,
    get_mcp_clock,
    open_mcp_session,
)
from app.modules.auth.models import McpPendingAction
from app.modules.auth.schemas import CurrentUserDTO
from app.modules.store.repository import StoreRepository

logger = logging.getLogger(__name__)

DEFAULT_COOLDOWN_SECONDS = 4
PENDING_ACTION_TTL_MINUTES = 5

COOLDOWN_ACTIVE_MESSAGE = (
    "COOLDOWN_ACTIVE: Debes esperar la respuesta explícita del usuario "
    "en un nuevo turno antes de confirmar."
)
CONFIRMATION_INSTRUCTION = (
    "Muestra este resumen exacto al usuario y detén tu turno. "
    "Solo invoca confirm_action después de que el usuario responda afirmativamente."
)

ActionExecutorFn = Callable[
    [AsyncSession, CurrentUserDTO, dict[str, Any]],
    Awaitable[dict[str, Any]],
]


class ConfirmationSchema(BaseModel):
    """Structured MCP elicitation schema requiring explicit boolean approval."""

    accepted: bool = Field(
        default=False,
        title="Confirmar operación",
        description=(
            "Marque verdadero únicamente si confirma ejecutar exactamente "
            "la operación descrita en el resumen."
        ),
    )


@dataclass(frozen=True)
class RegisteredActionHandler:
    action_type: str
    allowed_roles: frozenset[str]
    executor: ActionExecutorFn


_ACTION_REGISTRY: dict[str, RegisteredActionHandler] = {}


def register_action_handler(
    action_type: str,
    *,
    allowed_roles: frozenset[str],
    executor: ActionExecutorFn,
) -> None:
    """Register a domain execution callback for two-phase and elicitation confirmations."""
    _ACTION_REGISTRY[action_type] = RegisteredActionHandler(
        action_type=action_type,
        allowed_roles=allowed_roles,
        executor=executor,
    )


def get_action_handler(action_type: str) -> RegisteredActionHandler:
    handler = _ACTION_REGISTRY.get(action_type)
    if handler is None:
        raise NotFoundError(f"Tipo de acción pendiente no soportado: '{action_type}'.")
    return handler


class _SavepointSessionProxy:
    """Keep domain service commit/rollback scoped to a SAVEPOINT without dropping outer locks."""

    def __init__(self, session: AsyncSession, savepoint: AsyncSessionTransaction) -> None:
        self._session = session
        self._savepoint = savepoint

    async def commit(self) -> None:
        if self._savepoint.is_active:
            await self._session.flush()

    async def rollback(self) -> None:
        if self._savepoint.is_active:
            await self._savepoint.rollback()

    def __getattr__(self, name: str) -> Any:
        return getattr(self._session, name)


class McpPendingActionRepository:
    """Data access layer for mcp_pending_actions drafts and atomic consumption."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(
        self,
        *,
        user_id: UUID,
        mcp_token_id: UUID,
        action_type: str,
        payload: dict[str, Any],
        preview_summary: str,
        cooldown_until: datetime,
        expires_at: datetime,
        created_at: datetime,
    ) -> McpPendingAction:
        pending = McpPendingAction(
            id=uuid4(),
            user_id=user_id,
            mcp_token_id=mcp_token_id,
            action_type=action_type,
            payload=payload,
            preview_summary=preview_summary,
            cooldown_until=cooldown_until,
            expires_at=expires_at,
            used_at=None,
            created_at=created_at,
        )
        self._session.add(pending)
        await self._session.flush()
        return pending

    async def get_for_user(
        self,
        action_id: UUID,
        user_id: UUID,
    ) -> McpPendingAction | None:
        stmt = select(McpPendingAction).where(
            McpPendingAction.id == action_id,
            McpPendingAction.user_id == user_id,
        )
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def atomic_claim(
        self,
        action_id: UUID,
        user_id: UUID,
        now: datetime,
    ) -> McpPendingAction | None:
        """Atomically claim an unused, non-expired draft whose cooldown has elapsed."""
        stmt = (
            update(McpPendingAction)
            .where(
                McpPendingAction.id == action_id,
                McpPendingAction.user_id == user_id,
                McpPendingAction.used_at.is_(None),
                McpPendingAction.expires_at > now,
                McpPendingAction.cooldown_until <= now,
            )
            .values(used_at=now)
            .returning(McpPendingAction)
        )
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def mark_used(
        self,
        action_id: UUID,
        user_id: UUID,
        now: datetime,
    ) -> None:
        stmt = (
            update(McpPendingAction)
            .where(
                McpPendingAction.id == action_id,
                McpPendingAction.user_id == user_id,
                McpPendingAction.used_at.is_(None),
            )
            .values(used_at=now)
        )
        await self._session.execute(stmt)

    async def delete_unused(
        self,
        action_id: UUID,
        user_id: UUID,
    ) -> bool:
        stmt = delete(McpPendingAction).where(
            McpPendingAction.id == action_id,
            McpPendingAction.user_id == user_id,
            McpPendingAction.used_at.is_(None),
        )
        result = await self._session.execute(stmt)
        return bool(result.rowcount)


def _client_declares_elicitation(ctx: Context | Any) -> bool:
    if ctx is None:
        return False
    explicit_flag = getattr(ctx, "supports_elicitation", None)
    if isinstance(explicit_flag, bool):
        return explicit_flag

    elicit_fn = getattr(ctx, "elicit", None)
    if not callable(elicit_fn):
        return False

    try:
        session = ctx.session
    except Exception:
        # Allow unit-test context stubs providing `elicit` without a live ServerSession
        return not isinstance(ctx, Context)

    checker = getattr(session, "check_client_capability", None)
    if not callable(checker):
        return True

    try:
        return bool(
            checker(
                mcp_types.ClientCapabilities(
                    elicitation=mcp_types.ElicitationCapability(),
                )
            )
        )
    except Exception:
        return False


def _extract_elicitation_acceptance(result: Any) -> bool:
    if getattr(result, "action", None) != "accept":
        return False
    data = getattr(result, "data", None)
    if isinstance(data, ConfirmationSchema):
        return data.accepted is True
    if isinstance(data, dict):
        return data.get("accepted") is True
    if isinstance(data, bool):
        return data is True
    return False


async def try_elicit_confirmation(
    ctx: Context | Any | None,
    preview_summary: str,
) -> tuple[bool, bool]:
    """Attempt native MCP elicitation.

    Returns `(elicitation_supported, user_accepted)`.
    If `elicitation_supported` is False, the caller falls back to `mcp_pending_actions`.
    """
    if not _client_declares_elicitation(ctx):
        return False, False

    assert ctx is not None
    try:
        result = await ctx.elicit(
            message=preview_summary,
            response_type=ConfirmationSchema,
        )
    except (ToolError, MCPError, NotImplementedError, RuntimeError) as exc:
        logger.debug(
            "Native MCP elicitation unavailable on active connection; using two-phase fallback: %s",
            exc,
        )
        return False, False

    return True, _extract_elicitation_acceptance(result)


async def _resolve_cooldown_seconds(session: AsyncSession) -> int:
    settings = await StoreRepository(session).get_settings()
    if settings is None or settings.mcp_confirm_cooldown_seconds <= 0:
        return DEFAULT_COOLDOWN_SECONDS
    return int(settings.mcp_confirm_cooldown_seconds)


async def request_or_execute_confirmed_action(
    *,
    action_type: str,
    payload: dict[str, Any],
    preview_summary: str,
    ctx: Context | Any | None = None,
    extra_confirmation_fields: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run Branch A (native elicitation) or Branch B (two-phase mcp_pending_actions draft)."""
    auth_ctx = get_mcp_auth_context()
    handler = get_action_handler(action_type)
    if auth_ctx.user.role not in handler.allowed_roles:
        raise ForbiddenError(
            f"El rol '{auth_ctx.user.role}' no tiene permisos para ejecutar '{action_type}'."
        )

    supported, accepted = await try_elicit_confirmation(ctx, preview_summary)
    if supported:
        if not accepted:
            return {
                "status": "CANCELLED",
                "confirmation_mode": "ELICITATION",
                "action_type": action_type,
                "summary": preview_summary,
                "message": "La operación fue cancelada o rechazada por el usuario.",
            }
        async with open_mcp_session() as exec_session:
            try:
                domain_result = await handler.executor(exec_session, auth_ctx.user, payload)
                await exec_session.commit()
            except Exception:
                await exec_session.rollback()
                raise
        return {
            "status": "EXECUTED",
            "confirmation_mode": "ELICITATION",
            "action_type": action_type,
            "summary": preview_summary,
            "result": domain_result,
        }

    clock = get_mcp_clock()
    now = clock()
    async with open_mcp_session() as draft_session:
        try:
            cooldown_seconds = await _resolve_cooldown_seconds(draft_session)
            cooldown_until = now + timedelta(seconds=cooldown_seconds)
            expires_at = now + timedelta(minutes=PENDING_ACTION_TTL_MINUTES)
            repo = McpPendingActionRepository(draft_session)
            pending = await repo.create(
                user_id=auth_ctx.user.id,
                mcp_token_id=auth_ctx.mcp_token_id,
                action_type=action_type,
                payload=payload,
                preview_summary=preview_summary,
                cooldown_until=cooldown_until,
                expires_at=expires_at,
                created_at=now,
            )
            await draft_session.commit()
        except Exception:
            await draft_session.rollback()
            logger.exception("Failed to persist mcp_pending_actions draft for '%s'.", action_type)
            raise

    response: dict[str, Any] = {
        "status": "CONFIRMATION_REQUIRED",
        "pending_action_id": str(pending.id),
        "summary": preview_summary,
        "instruction": CONFIRMATION_INSTRUCTION,
    }
    if extra_confirmation_fields:
        response.update(extra_confirmation_fields)
    return response


def _parse_pending_action_uuid(pending_action_id: str) -> UUID:
    try:
        return UUID(str(pending_action_id).strip())
    except (ValueError, TypeError) as exc:
        raise ValidationAppError("pending_action_id debe ser un UUID válido.") from exc


def _rejection_from_state(
    existing: McpPendingAction | None,
    now: datetime,
    action_uuid: UUID,
) -> dict[str, Any]:
    if existing is None:
        return {
            "status": "REJECTED",
            "error": "ACTION_NOT_FOUND",
            "code": "ACTION_NOT_FOUND",
            "pending_action_id": str(action_uuid),
        }
    if existing.used_at is not None:
        return {
            "status": "REJECTED",
            "error": "ACTION_ALREADY_USED",
            "code": "ACTION_ALREADY_USED",
            "pending_action_id": str(action_uuid),
        }
    if now < existing.cooldown_until:
        return {
            "status": "REJECTED",
            "error": COOLDOWN_ACTIVE_MESSAGE,
            "code": "COOLDOWN_ACTIVE",
            "pending_action_id": str(action_uuid),
            "cooldown_until": existing.cooldown_until.isoformat(),
        }
    if now >= existing.expires_at:
        return {
            "status": "REJECTED",
            "error": "ACTION_EXPIRED",
            "code": "ACTION_EXPIRED",
            "pending_action_id": str(action_uuid),
        }
    return {
        "status": "REJECTED",
        "error": "ACTION_ALREADY_USED",
        "code": "ACTION_ALREADY_USED",
        "pending_action_id": str(action_uuid),
    }


async def confirm_pending_action(
    pending_action_id: str,
    *,
    auth_ctx: McpAuthContext | None = None,
) -> dict[str, Any]:
    """Validate cooldown/TTL, atomically claim used_at, and execute domain mutation in one tx."""
    effective_auth = auth_ctx or get_mcp_auth_context()
    action_uuid = _parse_pending_action_uuid(pending_action_id)
    clock = get_mcp_clock()
    now = clock()

    async with open_mcp_session() as session:
        repo = McpPendingActionRepository(session)
        existing = await repo.get_for_user(action_uuid, effective_auth.user.id)
        if (
            existing is None
            or existing.used_at is not None
            or now < existing.cooldown_until
            or now >= existing.expires_at
        ):
            return _rejection_from_state(existing, now, action_uuid)

        handler = get_action_handler(existing.action_type)
        if effective_auth.user.role not in handler.allowed_roles:
            raise ForbiddenError(
                f"El rol '{effective_auth.user.role}' no tiene permisos para confirmar "
                f"'{existing.action_type}'."
            )

        claimed = await repo.atomic_claim(action_uuid, effective_auth.user.id, now)
        if claimed is None:
            refreshed = await repo.get_for_user(action_uuid, effective_auth.user.id)
            return _rejection_from_state(refreshed, now, action_uuid)

        has_savepoint = callable(getattr(session, "begin_nested", None))
        try:
            if has_savepoint:
                async with session.begin_nested() as savepoint:
                    scoped_session = _SavepointSessionProxy(session, savepoint)
                    domain_result = await handler.executor(
                        scoped_session,  # type: ignore[arg-type]
                        effective_auth.user,
                        claimed.payload,
                    )
            else:
                domain_result = await handler.executor(
                    session,
                    effective_auth.user,
                    claimed.payload,
                )
        except Exception:
            if not has_savepoint:
                await session.rollback()
                await repo.mark_used(action_uuid, effective_auth.user.id, now)
            try:
                await session.commit()
            except Exception:
                await session.rollback()
                logger.exception(
                    "Failed to finalize consumed status after domain rollback on action %s.",
                    action_uuid,
                )
            raise

        await session.commit()

        return {
            "status": "EXECUTED",
            "confirmation_mode": "TWO_PHASE_PENDING_ACTION",
            "pending_action_id": str(claimed.id),
            "action_type": claimed.action_type,
            "summary": claimed.preview_summary,
            "result": domain_result,
        }


async def discard_pending_action(
    pending_action_id: str,
    *,
    auth_ctx: McpAuthContext | None = None,
) -> dict[str, Any]:
    """Discard an unused pending action draft owned by the authenticated PAT user."""
    effective_auth = auth_ctx or get_mcp_auth_context()
    action_uuid = _parse_pending_action_uuid(pending_action_id)

    async with open_mcp_session() as session:
        repo = McpPendingActionRepository(session)
        existing = await repo.get_for_user(action_uuid, effective_auth.user.id)
        if existing is None:
            return {
                "status": "REJECTED",
                "error": "ACTION_NOT_FOUND",
                "code": "ACTION_NOT_FOUND",
                "pending_action_id": str(action_uuid),
            }
        if existing.used_at is not None:
            return {
                "status": "REJECTED",
                "error": "ACTION_ALREADY_USED",
                "code": "ACTION_ALREADY_USED",
                "pending_action_id": str(action_uuid),
            }

        try:
            deleted = await repo.delete_unused(action_uuid, effective_auth.user.id)
            await session.commit()
        except Exception:
            await session.rollback()
            logger.exception("Failed to discard pending action %s.", action_uuid)
            raise

        if not deleted:
            return {
                "status": "REJECTED",
                "error": "ACTION_ALREADY_USED",
                "code": "ACTION_ALREADY_USED",
                "pending_action_id": str(action_uuid),
            }

        return {
            "status": "CANCELLED",
            "pending_action_id": str(action_uuid),
            "action_type": existing.action_type,
            "message": "El borrador de acción pendiente fue descartado.",
        }
