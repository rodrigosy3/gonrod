import logging
from datetime import timedelta
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.exceptions import (
    ConflictError,
    ForbiddenError,
    NotFoundError,
    UnauthorizedError,
)
from app.core.security import (
    create_access_token,
    generate_mcp_pat,
    generate_refresh_token,
    hash_opaque_token,
    hash_password,
    verify_password,
)
from app.core.time_utils import utc_now
from app.core.ws_tickets import WsTicketStore, ws_ticket_store
from app.modules.audit.service import AuditService
from app.modules.auth.repository import AuthRepository
from app.modules.auth.schemas import (
    AuthUserSummary,
    CurrentUserDTO,
    LoginRequest,
    McpTokenCreatedResponse,
    McpTokenCreateRequest,
    McpTokenItemResponse,
    SessionItemResponse,
    TokenResponse,
    UserCreateRequest,
    UserResponse,
    UserUpdateRequest,
    WsTicketResponse,
)
from app.realtime.ws_manager import WebSocketManager, ws_manager

logger = logging.getLogger(__name__)

_DUMMY_PASSWORD_HASH = hash_password("gonrod_timing_mitigation_placeholder_secret")
SUBORDINATE_PAT_ROLES = {"ADMIN", "CASHIER", "WAITER"}
ADMIN_MANAGEABLE_ROLES = {"CASHIER", "WAITER"}


class AuthService:
    """Business rules and transactional coordination for authentication, RBAC, and PATs."""

    def __init__(
        self,
        session: AsyncSession,
        *,
        settings: Settings | None = None,
        ticket_store: WsTicketStore = ws_ticket_store,
        websocket_manager: WebSocketManager = ws_manager,
    ) -> None:
        self._session = session
        self._repo = AuthRepository(session)
        self._audit = AuditService(session)
        self._settings = settings or get_settings()
        self._ticket_store = ticket_store
        self._ws_manager = websocket_manager

    async def get_authenticated_user(self, user_id: UUID) -> CurrentUserDTO:
        user = await self._repo.get_user_by_id(user_id)
        if user is None:
            raise UnauthorizedError("Usuario no encontrado o sesión inválida.")
        if user.role == "CUSTOMER":
            raise ForbiddenError("El rol CUSTOMER no tiene acceso habilitado en el MVP.")
        if not user.is_active:
            raise UnauthorizedError("La cuenta de usuario se encuentra inactiva.")
        return CurrentUserDTO.model_validate(user)

    async def is_user_active_for_ws(self, user_id: UUID) -> bool:
        user = await self._repo.get_user_by_id(user_id)
        if user is None:
            return False
        return bool(user.is_active and user.role != "CUSTOMER")

    async def login(
        self,
        payload: LoginRequest,
        ip_address: str | None = None,
    ) -> tuple[TokenResponse, str]:
        user = await self._repo.get_user_by_username(payload.username)
        if user is None:
            verify_password(payload.password, _DUMMY_PASSWORD_HASH)
            raise UnauthorizedError("Credenciales inválidas.")

        if not verify_password(payload.password, user.password_hash):
            raise UnauthorizedError("Credenciales inválidas.")

        if user.role == "CUSTOMER":
            raise ForbiddenError("El rol CUSTOMER no tiene acceso habilitado.")

        if not user.is_active:
            raise ForbiddenError("La cuenta de usuario está desactivada.")

        plain_refresh, refresh_hash = generate_refresh_token()
        expires_at = utc_now() + timedelta(days=self._settings.refresh_token_expire_days)

        try:
            await self._repo.create_refresh_token(
                user_id=user.id,
                token_hash=refresh_hash,
                device_label=payload.device_label,
                ip_address=ip_address,
                expires_at=expires_at,
            )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            raise

        access_token, expires_in = create_access_token(
            user_id=user.id,
            username=user.username,
            role=user.role,
            settings=self._settings,
        )
        response = TokenResponse(
            access_token=access_token,
            token_type="bearer",
            expires_in=expires_in,
            user=AuthUserSummary.model_validate(user),
        )
        return response, plain_refresh

    async def refresh_session(
        self,
        raw_refresh_token: str | None,
        ip_address: str | None = None,
    ) -> tuple[TokenResponse, str]:
        if not raw_refresh_token:
            raise UnauthorizedError("No se proporcionó cookie de sesión activa.")

        token_hash = hash_opaque_token(raw_refresh_token)
        stored = await self._repo.get_refresh_token_by_hash_for_update(token_hash)
        if stored is None:
            raise UnauthorizedError("Token de refresco inválido.")

        now = utc_now()

        # Reuse detection: token already rotated -> revoke full chain and persist before 401
        if stored.replaced_by_id is not None:
            try:
                await self._repo.revoke_refresh_chain(stored, now)
                await self._session.commit()
            except Exception:
                await self._session.rollback()
                raise
            logger.warning(
                "Refresh token reuse detected for user_id=%s; rotation chain revoked.",
                stored.user_id,
            )
            raise UnauthorizedError(
                "Se detectó reutilización de sesión; inicie sesión nuevamente."
            )

        if stored.revoked_at is not None or stored.expires_at <= now:
            raise UnauthorizedError("La sesión ha expirado o fue revocada.")

        user = await self._repo.get_user_by_id(stored.user_id)
        if user is None or not user.is_active:
            raise UnauthorizedError("La cuenta asociada a la sesión no está activa.")
        if user.role == "CUSTOMER":
            raise ForbiddenError("El rol CUSTOMER no tiene acceso habilitado.")

        plain_new_refresh, new_refresh_hash = generate_refresh_token()
        new_expires_at = now + timedelta(days=self._settings.refresh_token_expire_days)

        try:
            replacement = await self._repo.create_refresh_token(
                user_id=user.id,
                token_hash=new_refresh_hash,
                device_label=stored.device_label,
                ip_address=ip_address or stored.ip_address,
                expires_at=new_expires_at,
            )
            stored.revoked_at = now
            stored.replaced_by_id = replacement.id
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            raise

        access_token, expires_in = create_access_token(
            user_id=user.id,
            username=user.username,
            role=user.role,
            settings=self._settings,
        )
        response = TokenResponse(
            access_token=access_token,
            token_type="bearer",
            expires_in=expires_in,
            user=AuthUserSummary.model_validate(user),
        )
        return response, plain_new_refresh

    async def logout(self, raw_refresh_token: str | None) -> None:
        if not raw_refresh_token:
            return
        token_hash = hash_opaque_token(raw_refresh_token)
        try:
            stored = await self._repo.get_refresh_token_by_hash_for_update(token_hash)
            if stored is not None and stored.revoked_at is None:
                stored.revoked_at = utc_now()
                await self._session.commit()
        except Exception:
            await self._session.rollback()
            raise

    async def list_sessions(
        self,
        actor: CurrentUserDTO,
        current_refresh_token: str | None = None,
    ) -> list[SessionItemResponse]:
        current_hash = (
            hash_opaque_token(current_refresh_token) if current_refresh_token else None
        )
        sessions = await self._repo.list_active_sessions(actor.id, utc_now())
        return [
            SessionItemResponse(
                id=item.id,
                device_label=item.device_label,
                ip_address=item.ip_address,
                created_at=item.created_at,
                expires_at=item.expires_at,
                is_current=(current_hash is not None and item.token_hash == current_hash),
            )
            for item in sessions
        ]

    async def revoke_session(self, actor: CurrentUserDTO, session_id: UUID) -> None:
        target = await self._repo.get_refresh_token_by_id(session_id)
        if target is None or target.user_id != actor.id:
            raise NotFoundError("La sesión solicitada no existe.")
        if target.revoked_at is None:
            try:
                target.revoked_at = utc_now()
                await self._session.commit()
            except Exception:
                await self._session.rollback()
                raise

    def issue_ws_ticket(self, actor: CurrentUserDTO) -> WsTicketResponse:
        ticket, ttl = self._ticket_store.issue_ticket(
            user_id=actor.id,
            username=actor.username,
            role=actor.role,
            ttl_seconds=self._settings.ws_ticket_ttl_seconds,
        )
        return WsTicketResponse(ticket=ticket, expires_in=ttl)

    async def list_users(self) -> list[UserResponse]:
        users = await self._repo.list_users()
        return [UserResponse.model_validate(u) for u in users]

    async def create_user(
        self,
        actor: CurrentUserDTO,
        payload: UserCreateRequest,
    ) -> UserResponse:
        if actor.role == "ADMIN" and payload.role not in ADMIN_MANAGEABLE_ROLES:
            raise ForbiddenError("ADMIN solo puede crear cuentas CASHIER o WAITER.")

        existing = await self._repo.get_user_by_username(payload.username)
        if existing is not None:
            raise ConflictError("El nombre de usuario ya se encuentra registrado.")

        password_hash = hash_password(payload.password)
        try:
            created = await self._repo.create_user(
                username=payload.username,
                password_hash=password_hash,
                full_name=payload.full_name,
                role=payload.role,
            )
            await self._audit.record(
                actor_user_id=actor.id,
                actor_username=actor.username,
                actor_role=actor.role,
                source_channel="PWA",
                action="USER_CREATED",
                entity_type="user",
                entity_id=created.id,
                details={
                    "username": created.username,
                    "full_name": created.full_name,
                    "role": created.role,
                },
            )
            await self._session.commit()
        except IntegrityError as exc:
            await self._session.rollback()
            raise ConflictError("El nombre de usuario ya se encuentra registrado.") from exc
        except Exception:
            await self._session.rollback()
            raise

        return UserResponse.model_validate(created)

    async def update_user(
        self,
        actor: CurrentUserDTO,
        user_id: UUID,
        payload: UserUpdateRequest,
    ) -> UserResponse:
        target = await self._repo.get_user_by_id(user_id)
        if target is None:
            raise NotFoundError("El usuario solicitado no existe.")

        if actor.role == "ADMIN":
            if target.role in {"OWNER", "ADMIN"}:
                raise ForbiddenError("ADMIN no puede modificar cuentas OWNER ni ADMIN.")
            if payload.role in {"OWNER", "ADMIN"}:
                raise ForbiddenError("ADMIN no puede promover cuentas a OWNER ni ADMIN.")

        # Protect last active OWNER from deactivation or role demotion
        demoting_owner = (
            target.role == "OWNER"
            and payload.role is not None
            and payload.role != "OWNER"
        )
        deactivating_owner = target.role == "OWNER" and payload.is_active is False
        if (demoting_owner or deactivating_owner) and target.is_active:
            active_owner_ids = await self._repo.lock_active_owner_ids()
            if len(active_owner_ids) <= 1 and target.id in active_owner_ids:
                await self._session.rollback()
                raise ConflictError(
                    "No se puede desactivar ni cambiar el rol del único OWNER activo."
                )

        changed_fields: dict[str, object] = {}
        deactivated = False
        now = utc_now()

        try:
            if payload.full_name is not None and payload.full_name != target.full_name:
                target.full_name = payload.full_name
                changed_fields["full_name"] = payload.full_name

            if payload.role is not None and payload.role != target.role:
                changed_fields["previous_role"] = target.role
                changed_fields["role"] = payload.role
                target.role = payload.role

            if payload.password is not None:
                target.password_hash = hash_password(payload.password)
                changed_fields["password_updated"] = True

            if payload.is_active is not None and payload.is_active != target.is_active:
                target.is_active = payload.is_active
                changed_fields["is_active"] = payload.is_active
                if payload.is_active is False:
                    deactivated = True

            if payload.is_active is False:
                await self._repo.revoke_all_user_refresh_tokens(target.id, now)
                await self._repo.revoke_all_user_mcp_tokens(target.id, now)
                deactivated = True

            await self._audit.record(
                actor_user_id=actor.id,
                actor_username=actor.username,
                actor_role=actor.role,
                source_channel="PWA",
                action="USER_UPDATED",
                entity_type="user",
                entity_id=target.id,
                details={"username": target.username, "changes": changed_fields},
            )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            raise

        if deactivated:
            self._ticket_store.revoke_user_tickets(target.id)
            await self._ws_manager.disconnect_user(target.id)

        return UserResponse.model_validate(target)

    async def delete_user(self, actor: CurrentUserDTO, user_id: UUID) -> None:
        if actor.role != "OWNER":
            raise ForbiddenError("Solo OWNER puede eliminar cuentas de usuario.")

        try:
            active_owner_ids = await self._repo.lock_active_owner_ids()
            target = await self._repo.get_user_by_id(user_id)
            if target is None:
                await self._session.rollback()
                raise NotFoundError("El usuario solicitado no existe.")

            if (
                target.role == "OWNER"
                and target.is_active
                and len(active_owner_ids) <= 1
                and target.id in active_owner_ids
            ):
                await self._session.rollback()
                raise ConflictError("No se puede eliminar al único OWNER activo del sistema.")

            now = utc_now()
            target.deleted_at = now
            target.is_active = False

            await self._repo.revoke_all_user_refresh_tokens(target.id, now)
            await self._repo.revoke_all_user_mcp_tokens(target.id, now)

            await self._audit.record(
                actor_user_id=actor.id,
                actor_username=actor.username,
                actor_role=actor.role,
                source_channel="PWA",
                action="USER_DELETED",
                entity_type="user",
                entity_id=target.id,
                details={"username": target.username, "role": target.role},
            )
            await self._session.commit()
        except (NotFoundError, ConflictError, ForbiddenError):
            raise
        except Exception:
            await self._session.rollback()
            raise

        self._ticket_store.revoke_user_tickets(user_id)
        await self._ws_manager.disconnect_user(user_id)

    async def list_mcp_tokens(self, actor: CurrentUserDTO) -> list[McpTokenItemResponse]:
        filter_user_id = None if actor.role == "OWNER" else actor.id
        tokens = await self._repo.list_mcp_tokens(user_id=filter_user_id)
        return [McpTokenItemResponse.model_validate(t) for t in tokens]

    async def create_mcp_token(
        self,
        actor: CurrentUserDTO,
        payload: McpTokenCreateRequest,
    ) -> McpTokenCreatedResponse:
        target_user_id = actor.id
        target_username = actor.username

        if payload.user_id is not None and payload.user_id != actor.id:
            if actor.role != "OWNER":
                raise ForbiddenError(
                    "ADMIN solo puede emitir Personal Access Tokens para su propia cuenta."
                )
            target_user = await self._repo.get_user_by_id(payload.user_id)
            if target_user is None:
                raise NotFoundError("El usuario destinatario del PAT no existe.")
            if target_user.role not in SUBORDINATE_PAT_ROLES:
                raise ForbiddenError(
                    "OWNER solo puede emitir PATs delegados para cuentas de roles inferiores "
                    "(ADMIN, CASHIER, WAITER)."
                )
            if not target_user.is_active:
                raise ConflictError("No se puede emitir un PAT para un usuario inactivo.")
            target_user_id = target_user.id
            target_username = target_user.username

        plain_token, token_prefix, token_hash = generate_mcp_pat()
        expires_at = (
            utc_now() + timedelta(days=payload.expires_in_days)
            if payload.expires_in_days is not None
            else None
        )

        try:
            created = await self._repo.create_mcp_token(
                user_id=target_user_id,
                label=payload.label,
                token_prefix=token_prefix,
                token_hash=token_hash,
                expires_at=expires_at,
            )
            await self._audit.record(
                actor_user_id=actor.id,
                actor_username=actor.username,
                actor_role=actor.role,
                source_channel="PWA",
                action="MCP_TOKEN_CREATED",
                entity_type="mcp_api_token",
                entity_id=created.id,
                details={
                    "label": created.label,
                    "token_prefix": created.token_prefix,
                    "target_user_id": str(target_user_id),
                    "target_username": target_username,
                    "expires_at": created.expires_at.isoformat() if created.expires_at else None,
                },
            )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            raise

        return McpTokenCreatedResponse(
            id=created.id,
            user_id=created.user_id,
            label=created.label,
            token_prefix=created.token_prefix,
            plain_token=plain_token,
            expires_at=created.expires_at,
            created_at=created.created_at,
        )

    async def revoke_mcp_token(self, actor: CurrentUserDTO, token_id: UUID) -> None:
        token = await self._repo.get_mcp_token_by_id(token_id)
        if token is None:
            raise NotFoundError("El token MCP solicitado no existe.")

        if actor.role != "OWNER" and token.user_id != actor.id:
            raise ForbiddenError("ADMIN solo puede revocar sus propios tokens MCP.")

        try:
            if token.revoked_at is None:
                token.revoked_at = utc_now()
            await self._audit.record(
                actor_user_id=actor.id,
                actor_username=actor.username,
                actor_role=actor.role,
                source_channel="PWA",
                action="MCP_TOKEN_REVOKED",
                entity_type="mcp_api_token",
                entity_id=token.id,
                details={
                    "label": token.label,
                    "token_prefix": token.token_prefix,
                    "target_user_id": str(token.user_id),
                },
            )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            raise

    async def bootstrap_initial_owner(self) -> bool:
        """Idempotently create the first OWNER on startup if none exists and env vars are set."""
        username = (self._settings.bootstrap_owner_username or "").strip()
        password = self._settings.bootstrap_owner_password or ""
        if not username or not password:
            return False

        owner_count = await self._repo.count_owners()
        if owner_count > 0:
            return False

        try:
            created = await self._repo.create_user(
                username=username,
                password_hash=hash_password(password),
                full_name=self._settings.bootstrap_owner_full_name.strip()
                or "Propietario Principal",
                role="OWNER",
            )
            await self._audit.record(
                actor_user_id=None,
                actor_username="SYSTEM",
                actor_role="SYSTEM",
                source_channel="SYSTEM",
                action="USER_CREATED",
                entity_type="user",
                entity_id=created.id,
                details={
                    "username": created.username,
                    "role": "OWNER",
                    "bootstrap": True,
                },
            )
            await self._session.commit()
            logger.info("Bootstrapped initial OWNER account '%s'.", created.username)
            return True
        except IntegrityError:
            await self._session.rollback()
            return False
        except Exception:
            await self._session.rollback()
            raise
