from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response, status

from app.core.config import Settings, get_settings
from app.modules.auth.dependencies import get_auth_service, get_current_user, require_roles
from app.modules.auth.schemas import (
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
from app.modules.auth.service import AuthService

router = APIRouter(prefix="/api/v1", tags=["auth"])

REFRESH_COOKIE_PATH = "/api/v1/auth"


def _set_refresh_cookie(response: Response, plain_token: str, settings: Settings) -> None:
    response.set_cookie(
        key=settings.refresh_cookie_name,
        value=plain_token,
        max_age=settings.refresh_cookie_max_age,
        path=REFRESH_COOKIE_PATH,
        httponly=True,
        secure=settings.effective_cookie_secure,
        samesite="lax",
    )


def _clear_refresh_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        key=settings.refresh_cookie_name,
        path=REFRESH_COOKIE_PATH,
        httponly=True,
        secure=settings.effective_cookie_secure,
        samesite="lax",
    )


def _extract_client_ip(request: Request) -> str | None:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()[:45]
    if request.client and request.client.host:
        return request.client.host[:45]
    return None


@router.post("/auth/login", response_model=TokenResponse, status_code=status.HTTP_200_OK)
async def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    auth_service: Annotated[AuthService, Depends(get_auth_service)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> TokenResponse:
    token_response, plain_refresh = await auth_service.login(
        payload,
        ip_address=_extract_client_ip(request),
    )
    _set_refresh_cookie(response, plain_refresh, settings)
    return token_response


@router.post("/auth/refresh", response_model=TokenResponse, status_code=status.HTTP_200_OK)
async def refresh(
    request: Request,
    response: Response,
    auth_service: Annotated[AuthService, Depends(get_auth_service)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> TokenResponse:
    raw_cookie = request.cookies.get(settings.refresh_cookie_name)
    token_response, plain_refresh = await auth_service.refresh_session(
        raw_cookie,
        ip_address=_extract_client_ip(request),
    )
    _set_refresh_cookie(response, plain_refresh, settings)
    return token_response


@router.post("/auth/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    request: Request,
    response: Response,
    auth_service: Annotated[AuthService, Depends(get_auth_service)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> Response:
    raw_cookie = request.cookies.get(settings.refresh_cookie_name)
    await auth_service.logout(raw_cookie)
    response.status_code = status.HTTP_204_NO_CONTENT
    _clear_refresh_cookie(response, settings)
    return response


@router.get(
    "/auth/sessions",
    response_model=list[SessionItemResponse],
    status_code=status.HTTP_200_OK,
)
async def list_sessions(
    request: Request,
    current_user: Annotated[CurrentUserDTO, Depends(get_current_user)],
    auth_service: Annotated[AuthService, Depends(get_auth_service)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> list[SessionItemResponse]:
    raw_cookie = request.cookies.get(settings.refresh_cookie_name)
    return await auth_service.list_sessions(current_user, current_refresh_token=raw_cookie)


@router.delete("/auth/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_session(
    session_id: UUID,
    current_user: Annotated[CurrentUserDTO, Depends(get_current_user)],
    auth_service: Annotated[AuthService, Depends(get_auth_service)],
) -> None:
    await auth_service.revoke_session(current_user, session_id)


@router.post(
    "/auth/ws-ticket",
    response_model=WsTicketResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_ws_ticket(
    current_user: Annotated[CurrentUserDTO, Depends(get_current_user)],
    auth_service: Annotated[AuthService, Depends(get_auth_service)],
) -> WsTicketResponse:
    return auth_service.issue_ws_ticket(current_user)


@router.get("/users", response_model=list[UserResponse], status_code=status.HTTP_200_OK)
async def list_users(
    _actor: Annotated[CurrentUserDTO, Depends(require_roles("OWNER", "ADMIN"))],
    auth_service: Annotated[AuthService, Depends(get_auth_service)],
) -> list[UserResponse]:
    return await auth_service.list_users()


@router.post("/users", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
async def create_user(
    payload: UserCreateRequest,
    actor: Annotated[CurrentUserDTO, Depends(require_roles("OWNER", "ADMIN"))],
    auth_service: Annotated[AuthService, Depends(get_auth_service)],
) -> UserResponse:
    return await auth_service.create_user(actor, payload)


@router.patch(
    "/users/{user_id}",
    response_model=UserResponse,
    status_code=status.HTTP_200_OK,
)
async def update_user(
    user_id: UUID,
    payload: UserUpdateRequest,
    actor: Annotated[CurrentUserDTO, Depends(require_roles("OWNER", "ADMIN"))],
    auth_service: Annotated[AuthService, Depends(get_auth_service)],
) -> UserResponse:
    return await auth_service.update_user(actor, user_id, payload)


@router.delete("/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_user(
    user_id: UUID,
    actor: Annotated[CurrentUserDTO, Depends(require_roles("OWNER"))],
    auth_service: Annotated[AuthService, Depends(get_auth_service)],
) -> None:
    await auth_service.delete_user(actor, user_id)


@router.get(
    "/mcp-tokens",
    response_model=list[McpTokenItemResponse],
    status_code=status.HTTP_200_OK,
)
async def list_mcp_tokens(
    actor: Annotated[CurrentUserDTO, Depends(require_roles("OWNER", "ADMIN"))],
    auth_service: Annotated[AuthService, Depends(get_auth_service)],
) -> list[McpTokenItemResponse]:
    return await auth_service.list_mcp_tokens(actor)


@router.post(
    "/mcp-tokens",
    response_model=McpTokenCreatedResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_mcp_token(
    payload: McpTokenCreateRequest,
    actor: Annotated[CurrentUserDTO, Depends(require_roles("OWNER", "ADMIN"))],
    auth_service: Annotated[AuthService, Depends(get_auth_service)],
) -> McpTokenCreatedResponse:
    return await auth_service.create_mcp_token(actor, payload)


@router.delete("/mcp-tokens/{token_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_mcp_token(
    token_id: UUID,
    actor: Annotated[CurrentUserDTO, Depends(require_roles("OWNER", "ADMIN"))],
    auth_service: Annotated[AuthService, Depends(get_auth_service)],
) -> None:
    await auth_service.revoke_mcp_token(actor, token_id)
