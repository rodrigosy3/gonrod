import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated
from uuid import UUID

from fastapi import Depends, FastAPI, WebSocket, status
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.routing import Route

from app.core.config import get_settings
from app.core.database import (
    check_database_connection,
    dispose_engine,
    get_db_session,
    get_session_factory,
)
from app.core.exceptions import ServiceUnavailableError, register_exception_handlers
from app.core.logging import configure_logging
from app.mcp_server.server import create_mcp_asgi_app
from app.modules.audit.router import router as audit_router
from app.modules.auth.router import router as auth_router
from app.modules.auth.service import AuthService
from app.modules.billing_reminders.router import router as billing_reminders_router
from app.modules.cash.router import router as cash_router
from app.modules.catalog.router import router as catalog_router
from app.modules.inventory.router import router as inventory_router
from app.modules.lookup.router import router as lookup_router
from app.modules.orders.router import resellables_router
from app.modules.orders.router import router as orders_router
from app.modules.reporting.router import router as reporting_router
from app.modules.reporting.scheduler import ReportingScheduler
from app.modules.store.router import router as store_router
from app.realtime.ws_manager import handle_websocket_connection

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    configure_logging(settings.log_level)

    if (
        not getattr(application.state, "skip_bootstrap", False)
        and (settings.bootstrap_owner_username or "").strip()
        and settings.bootstrap_owner_password
    ):
        factory = get_session_factory()
        try:
            async with factory() as session:
                auth_service = AuthService(session, settings=settings)
                await auth_service.bootstrap_initial_owner()
        except Exception:
            logger.exception("Failed to execute initial OWNER bootstrap during startup.")
            raise

    scheduler: ReportingScheduler | None = None
    if not getattr(application.state, "skip_scheduler", False):
        scheduler = ReportingScheduler(get_session_factory(), app_settings=settings)
        scheduler.start()
        application.state.reporting_scheduler = scheduler

    mcp_http_app = getattr(application.state, "mcp_http_app", None)
    try:
        if mcp_http_app is not None:
            async with mcp_http_app.lifespan(mcp_http_app):
                yield
        else:
            yield
    finally:
        if scheduler is not None:
            await scheduler.stop()
        await dispose_engine()


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)

    application = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        lifespan=lifespan,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.app_cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    register_exception_handlers(application)

    @application.get("/api/v1/health", status_code=status.HTTP_200_OK, tags=["health"])
    async def health_check(
        session: Annotated[AsyncSession, Depends(get_db_session)],
    ) -> dict[str, str]:
        try:
            is_ok = await check_database_connection(session)
        except Exception as exc:
            logger.exception("Database connectivity probe (SELECT 1) failed.")
            raise ServiceUnavailableError(
                "No se pudo conectar con la base de datos.",
                details={"db": "disconnected"},
            ) from exc

        if not is_ok:
            raise ServiceUnavailableError(
                "Respuesta inesperada de la base de datos.",
                details={"db": "disconnected"},
            )
        return {"status": "ok", "db": "connected"}

    @application.websocket("/ws")
    async def websocket_endpoint(websocket: WebSocket) -> None:
        checker = getattr(application.state, "ws_user_active_checker", None)
        if checker is None:
            factory = get_session_factory()

            async def _db_user_checker(user_id: UUID) -> bool:
                async with factory() as session:
                    service = AuthService(session)
                    return await service.is_user_active_for_ws(user_id)

            checker = _db_user_checker

        await handle_websocket_connection(websocket, is_user_active=checker)

    application.include_router(auth_router)
    application.include_router(store_router)
    application.include_router(audit_router)
    application.include_router(catalog_router)
    application.include_router(inventory_router)
    application.include_router(lookup_router)
    application.include_router(orders_router)
    application.include_router(resellables_router)
    application.include_router(cash_router)
    application.include_router(billing_reminders_router)
    application.include_router(reporting_router)

    mcp_protected_app, mcp_http_app = create_mcp_asgi_app(application)
    application.state.mcp_http_app = mcp_http_app
    application.router.routes.append(
        Route("/mcp", endpoint=mcp_protected_app, include_in_schema=False)
    )
    application.mount("/mcp", mcp_protected_app)

    return application


app = create_app()
