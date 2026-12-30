from collections.abc import Callable, Coroutine
from typing import Annotated, Any
from uuid import UUID

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db_session
from app.core.exceptions import ForbiddenError, UnauthorizedError
from app.core.security import decode_access_token
from app.modules.auth.schemas import CurrentUserDTO
from app.modules.auth.service import AuthService

_bearer_scheme = HTTPBearer(auto_error=False)


def get_auth_service(
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> AuthService:
    return AuthService(session)


async def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)],
    auth_service: Annotated[AuthService, Depends(get_auth_service)],
) -> CurrentUserDTO:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise UnauthorizedError("Se requiere encabezado Authorization Bearer válido.")

    payload = decode_access_token(credentials.credentials)
    raw_sub = payload.get("sub")
    try:
        user_id = UUID(str(raw_sub))
    except (TypeError, ValueError) as exc:
        raise UnauthorizedError("Identificador de usuario inválido en el token.") from exc

    return await auth_service.get_authenticated_user(user_id)


def require_roles(
    *allowed_roles: str,
) -> Callable[..., Coroutine[Any, Any, CurrentUserDTO]]:
    allowed = set(allowed_roles)

    async def _dependency(
        current_user: Annotated[CurrentUserDTO, Depends(get_current_user)],
    ) -> CurrentUserDTO:
        if current_user.role not in allowed:
            raise ForbiddenError("No tiene permisos para realizar esta operación.")
        return current_user

    return _dependency
