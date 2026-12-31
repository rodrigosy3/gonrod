from __future__ import annotations

import functools
import json
import logging
from collections.abc import AsyncGenerator, Callable, Iterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import FastAPI
from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.server.dependencies import get_http_request
from fastmcp.server.http import StarletteWithLifespan
from pydantic import ValidationError
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette._utils import get_route_path
from starlette.types import ASGIApp, Receive, Scope, Send

from app.core.database import get_session_factory
from app.core.exceptions import AppError, ForbiddenError, UnauthorizedError
from app.core.security import PAT_PREFIX_BASE, hash_opaque_token
from app.core.time_utils import utc_now
from app.modules.auth.models import McpApiToken, User
from app.modules.auth.schemas import CurrentUserDTO
from app.modules.store.repository import StoreRepository
from app.realtime.ws_manager import WebSocketManager, ws_manager

logger = logging.getLogger(__name__)

SessionFactory = Callable[[], AbstractAsyncContextManager[AsyncSession]]
ClockFn = Callable[[], datetime]

ALL_STAFF_ROLES: frozenset[str] = frozenset({"OWNER", "ADMIN", "CASHIER", "WAITER"})
CASH_OPERATOR_ROLES: frozenset[str] = frozenset({"OWNER", "ADMIN", "CASHIER"})
MANAGER_ROLES: frozenset[str] = frozenset({"OWNER", "ADMIN"})

SCOPE_AUTH_KEY = "gonrod_mcp_auth"
SCOPE_SESSION_FACTORY_KEY = "gonrod_mcp_session_factory"
SCOPE_CLOCK_KEY = "gonrod_mcp_clock"
SCOPE_WS_MANAGER_KEY = "gonrod_mcp_ws_manager"


@dataclass(frozen=True)
class McpAuthContext:
    """Authenticated principal bound to an active MCP Personal Access Token."""

    user: CurrentUserDTO
    mcp_token_id: UUID


class _McpHttpRejection(Exception):
    """Internal HTTP rejection used by the ASGI PAT + kill switch guard."""

    def __init__(
        self,
        *,
        status_code: int,
        code: str,
        message: str,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.headers = headers or {}


_current_mcp_auth_var: ContextVar[McpAuthContext | None] = ContextVar(
    "gonrod_mcp_auth",
    default=None,
)
_current_session_factory_var: ContextVar[SessionFactory | None] = ContextVar(
    "gonrod_mcp_session_factory",
    default=None,
)
_current_clock_var: ContextVar[ClockFn | None] = ContextVar(
    "gonrod_mcp_clock",
    default=None,
)
_current_ws_manager_var: ContextVar[WebSocketManager | None] = ContextVar(
    "gonrod_mcp_ws_manager",
    default=None,
)


def _active_http_scope() -> dict[str, Any] | None:
    try:
        request = get_http_request()
        return request.scope
    except RuntimeError:
        return None


@contextmanager
def bind_mcp_runtime(
    *,
    auth_context: McpAuthContext | None = None,
    session_factory: SessionFactory | None = None,
    clock: ClockFn | None = None,
    websocket_manager: WebSocketManager | None = None,
) -> Iterator[None]:
    """Bind MCP auth and runtime dependencies for the current execution context."""
    tokens: list[tuple[ContextVar[Any], Any]] = []
    if auth_context is not None:
        tokens.append((_current_mcp_auth_var, _current_mcp_auth_var.set(auth_context)))
    if session_factory is not None:
        tokens.append(
            (_current_session_factory_var, _current_session_factory_var.set(session_factory))
        )
    if clock is not None:
        tokens.append((_current_clock_var, _current_clock_var.set(clock)))
    if websocket_manager is not None:
        tokens.append((_current_ws_manager_var, _current_ws_manager_var.set(websocket_manager)))
    try:
        yield
    finally:
        for var, tok in reversed(tokens):
            var.reset(tok)


def get_mcp_auth_context() -> McpAuthContext:
    """Return the authenticated MCP PAT context for the active tool call."""
    scope = _active_http_scope()
    if scope is not None and SCOPE_AUTH_KEY in scope:
        ctx = scope[SCOPE_AUTH_KEY]
        if isinstance(ctx, McpAuthContext):
            return ctx

    ctx = _current_mcp_auth_var.get()
    if ctx is not None:
        return ctx

    raise UnauthorizedError("Contexto de autenticación MCP no disponible.")


def require_mcp_roles(*allowed_roles: str) -> McpAuthContext:
    """Enforce RBAC role check for the authenticated MCP PAT holder."""
    auth_ctx = get_mcp_auth_context()
    if not auth_ctx.user.is_active or auth_ctx.user.role == "CUSTOMER":
        raise ForbiddenError("La cuenta asociada al PAT no tiene acceso habilitado.")
    if auth_ctx.user.role not in set(allowed_roles):
        raise ForbiddenError(
            f"El rol '{auth_ctx.user.role}' no tiene permisos para ejecutar esta herramienta."
        )
    return auth_ctx


def get_mcp_session_factory() -> SessionFactory:
    scope = _active_http_scope()
    if scope is not None and scope.get(SCOPE_SESSION_FACTORY_KEY) is not None:
        return scope[SCOPE_SESSION_FACTORY_KEY]
    override = _current_session_factory_var.get()
    if override is not None:
        return override
    return get_session_factory()


def get_mcp_clock() -> ClockFn:
    scope = _active_http_scope()
    if scope is not None and scope.get(SCOPE_CLOCK_KEY) is not None:
        return scope[SCOPE_CLOCK_KEY]
    override = _current_clock_var.get()
    if override is not None:
        return override
    return utc_now


def get_mcp_ws_manager() -> WebSocketManager:
    scope = _active_http_scope()
    if scope is not None and scope.get(SCOPE_WS_MANAGER_KEY) is not None:
        return scope[SCOPE_WS_MANAGER_KEY]
    override = _current_ws_manager_var.get()
    if override is not None:
        return override
    return ws_manager


@asynccontextmanager
async def open_mcp_session() -> AsyncGenerator[AsyncSession, None]:
    """Open an AsyncSession with mandatory rollback on unhandled errors."""
    factory = get_mcp_session_factory()
    async with factory() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise


def mcp_tool_guard(fn: Callable[..., Any]) -> Callable[..., Any]:
    """Global exception boundary for MCP tools preserving structured error codes."""

    @functools.wraps(fn)
    async def _wrapper(*args: Any, **kwargs: Any) -> Any:
        try:
            return await fn(*args, **kwargs)
        except ToolError:
            raise
        except ValidationError as exc:
            first_msg = (
                str(exc.errors()[0].get("msg", "Datos de entrada inválidos."))
                if exc.errors()
                else "Datos de entrada inválidos."
            )
            logger.warning("Validation error in MCP tool '%s': %s", fn.__name__, first_msg)
            raise ToolError(f"VALIDATION_ERROR: {first_msg}") from exc
        except AppError as exc:
            if exc.status_code >= 500:
                logger.error(
                    "Server AppError [%s] in MCP tool '%s': %s",
                    exc.code,
                    fn.__name__,
                    exc.message,
                    exc_info=True,
                )
            else:
                logger.warning(
                    "Domain AppError [%s] in MCP tool '%s': %s",
                    exc.code,
                    fn.__name__,
                    exc.message,
                )
            raise ToolError(f"{exc.code}: {exc.message}") from exc
        except Exception as exc:
            logger.exception("Unhandled exception in MCP tool '%s'.", fn.__name__)
            raise ToolError(
                "INTERNAL_ERROR: Ocurrió un error interno al procesar la operación MCP."
            ) from exc

    return _wrapper


def _extract_bearer_pat(raw_headers: list[tuple[bytes, bytes]]) -> str | None:
    for raw_name, raw_value in raw_headers:
        if raw_name.lower() == b"authorization":
            try:
                header_val = raw_value.decode("latin-1").strip()
            except UnicodeDecodeError:
                return None
            parts = header_val.split(None, 1)
            if len(parts) != 2 or parts[0].lower() != "bearer":
                return None
            token = parts[1].strip()
            if not token.startswith(PAT_PREFIX_BASE) or len(token) <= len(PAT_PREFIX_BASE):
                return None
            return token
    return None


async def verify_mcp_request_access(
    raw_headers: list[tuple[bytes, bytes]],
    *,
    session_factory: SessionFactory,
    clock: ClockFn,
) -> McpAuthContext:
    """Enforce global mcp_enabled kill switch and authenticate Bearer PAT in one DB roundtrip."""
    now = clock()
    async with session_factory() as session:
        try:
            store_repo = StoreRepository(session)
            settings = await store_repo.get_settings()
            if settings is not None and not settings.mcp_enabled:
                raise _McpHttpRejection(
                    status_code=503,
                    code="MCP_DISABLED",
                    message="El canal MCP está deshabilitado en Ajustes",
                )

            plain_pat = _extract_bearer_pat(raw_headers)
            if plain_pat is None:
                raise _McpHttpRejection(
                    status_code=401,
                    code="UNAUTHORIZED",
                    message="Se requiere encabezado Authorization Bearer con PAT válido.",
                    headers={"WWW-Authenticate": "Bearer"},
                )

            token_hash = hash_opaque_token(plain_pat)
            stmt = (
                select(McpApiToken, User)
                .join(User, McpApiToken.user_id == User.id)
                .where(
                    McpApiToken.token_hash == token_hash,
                    McpApiToken.revoked_at.is_(None),
                    or_(McpApiToken.expires_at.is_(None), McpApiToken.expires_at > now),
                    User.is_active.is_(True),
                    User.deleted_at.is_(None),
                    User.role != "CUSTOMER",
                )
            )
            row = (await session.execute(stmt)).first()
            if row is None:
                raise _McpHttpRejection(
                    status_code=401,
                    code="UNAUTHORIZED",
                    message="Personal Access Token inválido, expirado o revocado.",
                    headers={"WWW-Authenticate": "Bearer"},
                )

            mcp_token, user = row[0], row[1]
            mcp_token.last_used_at = now
            await session.commit()

            return McpAuthContext(
                user=CurrentUserDTO.model_validate(user),
                mcp_token_id=mcp_token.id,
            )
        except _McpHttpRejection:
            await session.rollback()
            raise
        except Exception:
            await session.rollback()
            logger.exception("Failed while verifying MCP kill switch and PAT authentication.")
            raise _McpHttpRejection(
                status_code=503,
                code="INTERNAL_ERROR",
                message="No se pudo verificar el estado de acceso del canal MCP.",
            ) from None


async def _send_json_response(
    send: Send,
    *,
    status_code: int,
    payload: dict[str, Any],
    extra_headers: dict[str, str] | None = None,
) -> None:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers: list[tuple[bytes, bytes]] = [
        (b"content-type", b"application/json; charset=utf-8"),
        (b"content-length", str(len(body)).encode("ascii")),
    ]
    if extra_headers:
        for key, val in extra_headers.items():
            headers.append((key.lower().encode("latin-1"), val.encode("latin-1")))

    await send(
        {
            "type": "http.response.start",
            "status": status_code,
            "headers": headers,
        }
    )
    await send(
        {
            "type": "http.response.body",
            "body": body,
            "more_body": False,
        }
    )


class McpPatAuthMiddleware:
    """ASGI guard enforcing business_settings.mcp_enabled and Bearer gonrod_pat_ auth on /mcp."""

    def __init__(self, app: ASGIApp, *, parent_app: FastAPI | None = None) -> None:
        self._app = app
        self._parent_app = parent_app

    def _resolve_session_factory(self) -> SessionFactory:
        if self._parent_app is not None:
            override = getattr(self._parent_app.state, "mcp_session_factory", None)
            if override is not None:
                return override
        return get_session_factory()

    def _resolve_clock(self) -> ClockFn:
        if self._parent_app is not None:
            override = getattr(self._parent_app.state, "mcp_clock", None)
            if override is not None:
                return override
        return utc_now

    def _resolve_ws_manager(self) -> WebSocketManager:
        if self._parent_app is not None:
            override = getattr(self._parent_app.state, "mcp_ws_manager", None)
            if override is not None:
                return override
        return ws_manager

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return

        session_factory = self._resolve_session_factory()
        clock = self._resolve_clock()
        websocket_mgr = self._resolve_ws_manager()

        try:
            auth_ctx = await verify_mcp_request_access(
                list(scope.get("headers", ())),
                session_factory=session_factory,
                clock=clock,
            )
        except _McpHttpRejection as rejection:
            await _send_json_response(
                send,
                status_code=rejection.status_code,
                payload={
                    "error": {
                        "code": rejection.code,
                        "message": rejection.message,
                    }
                },
                extra_headers=rejection.headers,
            )
            return

        child_scope = dict(scope)
        if get_route_path(child_scope) == "/mcp":
            child_scope["root_path"] = f"{child_scope.get('root_path', '')}/mcp"
            child_scope["path"] = f"{child_scope.get('path', '/mcp')}/"

        child_scope[SCOPE_AUTH_KEY] = auth_ctx
        child_scope[SCOPE_SESSION_FACTORY_KEY] = session_factory
        child_scope[SCOPE_CLOCK_KEY] = clock
        child_scope[SCOPE_WS_MANAGER_KEY] = websocket_mgr

        with bind_mcp_runtime(
            auth_context=auth_ctx,
            session_factory=session_factory,
            clock=clock,
            websocket_manager=websocket_mgr,
        ):
            await self._app(child_scope, receive, send)


mcp = FastMCP("gonrod-mcp")


def _register_all_tools() -> None:
    from app.mcp_server.tools_read import register_read_tools
    from app.mcp_server.tools_write import register_write_tools

    register_read_tools(mcp)
    register_write_tools(mcp)


_tools_registered = False


def ensure_mcp_tools_registered() -> FastMCP:
    global _tools_registered
    if not _tools_registered:
        _register_all_tools()
        _tools_registered = True
    return mcp


def create_mcp_asgi_app(
    parent_app: FastAPI | None = None,
) -> tuple[ASGIApp, StarletteWithLifespan]:
    """Create a per-application ASGI mount for /mcp and expose its FastMCP Starlette lifespan."""
    server = ensure_mcp_tools_registered()
    mcp_http_app = server.http_app(path="/")
    protected_app = McpPatAuthMiddleware(mcp_http_app, parent_app=parent_app)
    return protected_app, mcp_http_app
