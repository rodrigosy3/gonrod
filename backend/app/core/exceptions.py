import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger(__name__)

SENSITIVE_KEYS = {"password", "plain_token", "token", "refresh_token", "ticket", "authorization"}


class AppError(Exception):
    """Base structured application error."""

    def __init__(
        self,
        *,
        status_code: int,
        code: str,
        message: str,
        details: Any = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details


class UnauthorizedError(AppError):
    def __init__(
        self,
        message: str = "No autenticado o credenciales inválidas.",
        details: Any = None,
    ) -> None:
        super().__init__(status_code=401, code="UNAUTHORIZED", message=message, details=details)


class ForbiddenError(AppError):
    def __init__(
        self,
        message: str = "No tiene permisos para realizar esta acción.",
        details: Any = None,
    ) -> None:
        super().__init__(status_code=403, code="FORBIDDEN", message=message, details=details)


class NotFoundError(AppError):
    def __init__(
        self,
        message: str = "El recurso solicitado no existe.",
        details: Any = None,
    ) -> None:
        super().__init__(status_code=404, code="NOT_FOUND", message=message, details=details)


class ConflictError(AppError):
    def __init__(
        self,
        message: str = "Conflicto con el estado actual del recurso.",
        details: Any = None,
    ) -> None:
        super().__init__(status_code=409, code="CONFLICT", message=message, details=details)


class ValidationAppError(AppError):
    def __init__(
        self,
        message: str = "Datos de entrada inválidos.",
        details: Any = None,
    ) -> None:
        super().__init__(status_code=422, code="VALIDATION_ERROR", message=message, details=details)


class ServiceUnavailableError(AppError):
    def __init__(
        self,
        message: str = "Servicio temporalmente no disponible.",
        details: Any = None,
    ) -> None:
        super().__init__(status_code=503, code="INTERNAL_ERROR", message=message, details=details)


def _error_payload(code: str, message: str, details: Any = None) -> dict[str, Any]:
    return {
        "error": {
            "code": code,
            "message": message,
            "details": details,
        }
    }


def _map_http_status_to_code(status_code: int) -> str:
    mapping = {
        400: "VALIDATION_ERROR",
        401: "UNAUTHORIZED",
        403: "FORBIDDEN",
        404: "NOT_FOUND",
        409: "CONFLICT",
        422: "VALIDATION_ERROR",
    }
    return mapping.get(status_code, "INTERNAL_ERROR")


def _sanitize_validation_errors(errors: list[Any]) -> list[dict[str, Any]]:
    sanitized: list[dict[str, Any]] = []
    for err in errors:
        item: dict[str, Any] = {
            "loc": list(err.get("loc", ())),
            "msg": str(err.get("msg", "Valor inválido")),
            "type": str(err.get("type", "value_error")),
        }
        loc_parts = {str(part).lower() for part in item["loc"]}
        if not (loc_parts & SENSITIVE_KEYS) and "input" in err:
            raw_input = err["input"]
            if isinstance(raw_input, (str, int, float, bool)) or raw_input is None:
                item["input"] = raw_input
        sanitized.append(item)
    return sanitized


def register_exception_handlers(app: FastAPI) -> None:
    """Attach global exception handlers enforcing the standard JSON error envelope."""

    @app.exception_handler(AppError)
    async def handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        if exc.status_code >= 500:
            logger.error(
                "AppError [%s] on %s %s: %s",
                exc.code,
                request.method,
                request.url.path,
                exc.message,
                exc_info=True,
            )
        else:
            logger.warning(
                "AppError [%s] (%s) on %s %s: %s",
                exc.code,
                exc.status_code,
                request.method,
                request.url.path,
                exc.message,
            )
        return JSONResponse(
            status_code=exc.status_code,
            content=_error_payload(exc.code, exc.message, exc.details),
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request,
        exc: RequestValidationError,
    ) -> JSONResponse:
        details = _sanitize_validation_errors(list(exc.errors()))
        logger.warning(
            "Validation error on %s %s: %d field error(s)",
            request.method,
            request.url.path,
            len(details),
        )
        return JSONResponse(
            status_code=422,
            content=_error_payload(
                "VALIDATION_ERROR",
                "Datos de entrada inválidos.",
                details,
            ),
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(
        request: Request,
        exc: StarletteHTTPException,
    ) -> JSONResponse:
        code = _map_http_status_to_code(exc.status_code)
        message = (
            exc.detail
            if isinstance(exc.detail, str) and exc.status_code < 500
            else "Error al procesar la solicitud."
        )
        if exc.status_code >= 500:
            logger.error(
                "HTTPException (%s) on %s %s",
                exc.status_code,
                request.method,
                request.url.path,
                exc_info=True,
            )
        else:
            logger.warning(
                "HTTPException (%s) on %s %s: %s",
                exc.status_code,
                request.method,
                request.url.path,
                message,
            )
        return JSONResponse(
            status_code=exc.status_code,
            content=_error_payload(code, message, None),
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_exception(request: Request, exc: Exception) -> JSONResponse:
        logger.exception(
            "Unhandled exception on %s %s: %s",
            request.method,
            request.url.path,
            type(exc).__name__,
        )
        return JSONResponse(
            status_code=500,
            content=_error_payload(
                "INTERNAL_ERROR",
                "Error interno del servidor.",
                None,
            ),
        )
