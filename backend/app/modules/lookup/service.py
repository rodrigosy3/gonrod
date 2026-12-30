import logging
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.exceptions import ValidationAppError
from app.core.time_utils import utc_now
from app.modules.lookup.repository import LookupRepository
from app.modules.lookup.schemas import DocumentLookupResult

logger = logging.getLogger(__name__)

DOCUMENT_LENGTHS = {"DNI": 8, "RUC": 11}
DECOLECTA_PATHS = {"DNI": "/reniec/dni", "RUC": "/sunat/ruc"}

HttpClientFactory = Callable[[float], httpx.AsyncClient]


def _default_client_factory(timeout_seconds: float) -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=timeout_seconds)


def extract_display_name(document_type: str, payload: dict[str, Any]) -> str | None:
    """Extract the holder name from a Decolecta payload (DNI: person, RUC: business name)."""
    if document_type == "RUC":
        candidate = payload.get("razon_social") or payload.get("full_name")
    else:
        candidate = payload.get("full_name")
        if not candidate:
            parts = [
                payload.get("first_last_name"),
                payload.get("second_last_name"),
                payload.get("first_name"),
            ]
            candidate = " ".join(str(part).strip() for part in parts if part)
    if not isinstance(candidate, str):
        return None
    cleaned = candidate.strip()
    return cleaned or None


class LookupService:
    """Decolecta proxy with PostgreSQL cache, shared by REST, services and gonrod-mcp."""

    def __init__(
        self,
        session: AsyncSession,
        *,
        settings: Settings | None = None,
        clock: Callable[[], datetime] = utc_now,
        client_factory: HttpClientFactory = _default_client_factory,
    ) -> None:
        self._session = session
        self._repo = LookupRepository(session)
        self._settings = settings or get_settings()
        self._clock = clock
        self._client_factory = client_factory

    @staticmethod
    def validate_document(document_type: str, document_number: str) -> tuple[str, str]:
        normalized_type = (document_type or "").strip().upper()
        normalized_number = (document_number or "").strip()
        expected_length = DOCUMENT_LENGTHS.get(normalized_type)
        if expected_length is None:
            raise ValidationAppError(
                "Tipo de documento no soportado.",
                details={"document_type": "Valores permitidos: DNI, RUC."},
            )
        is_valid = (
            len(normalized_number) == expected_length
            and normalized_number.isascii()
            and normalized_number.isdigit()
        )
        if not is_valid:
            raise ValidationAppError(
                f"El {normalized_type} debe tener {expected_length} dígitos numéricos.",
                details={"document_number": f"Se esperaban {expected_length} dígitos."},
            )
        return normalized_type, normalized_number

    async def resolve_document(
        self,
        document_type: str,
        document_number: str,
        *,
        commit: bool = False,
    ) -> DocumentLookupResult:
        """Resolve a DNI/RUC via cache, then Decolecta, then manual fallback (never raises)."""
        doc_type, doc_number = self.validate_document(document_type, document_number)
        now = self._clock()

        cached = await self._repo.get_valid(doc_type, doc_number, now=now)
        if cached is not None:
            return DocumentLookupResult(
                document_type=doc_type,  # type: ignore[arg-type]
                document_number=doc_number,
                display_name=cached.display_name,
                source="CACHE",
            )

        token = (self._settings.decolecta_api_token or "").strip()
        if not token:
            logger.warning(
                "Decolecta lookup skipped for %s: DECOLECTA_API_TOKEN is not configured.",
                doc_type,
            )
            return self._fallback(doc_type, doc_number)

        payload = await self._fetch_from_decolecta(doc_type, doc_number, token)
        display_name = extract_display_name(doc_type, payload) if payload is not None else None
        if payload is None or display_name is None:
            if payload is not None:
                logger.error("Decolecta payload for %s lacks a holder name.", doc_type)
            return self._fallback(doc_type, doc_number)

        await self._store_cache(
            doc_type,
            doc_number,
            display_name=display_name,
            payload=payload,
            now=now,
            commit=commit,
        )
        return DocumentLookupResult(
            document_type=doc_type,  # type: ignore[arg-type]
            document_number=doc_number,
            display_name=display_name,
            source="DECOLECTA",
        )

    @staticmethod
    def _fallback(document_type: str, document_number: str) -> DocumentLookupResult:
        return DocumentLookupResult(
            document_type=document_type,  # type: ignore[arg-type]
            document_number=document_number,
            display_name=None,
            source="FALLBACK_MANUAL",
        )

    async def _fetch_from_decolecta(
        self,
        document_type: str,
        document_number: str,
        token: str,
    ) -> dict[str, Any] | None:
        url = self._settings.decolecta_api_base_url.rstrip("/") + DECOLECTA_PATHS[document_type]
        headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
        try:
            async with self._client_factory(self._settings.decolecta_timeout_seconds) as client:
                response = await client.get(
                    url,
                    params={"numero": document_number},
                    headers=headers,
                )
            if response.status_code != 200:
                logger.error(
                    "Decolecta responded HTTP %s for %s lookup.",
                    response.status_code,
                    document_type,
                )
                return None
            body = response.json()
            if not isinstance(body, dict):
                logger.error("Decolecta returned a non-object JSON body for %s.", document_type)
                return None
            return body
        except httpx.TimeoutException:
            logger.exception(
                "Decolecta %s lookup timed out after %ss.",
                document_type,
                self._settings.decolecta_timeout_seconds,
            )
        except (httpx.HTTPError, ValueError):
            logger.exception("Decolecta %s lookup failed.", document_type)
        return None

    async def _store_cache(
        self,
        document_type: str,
        document_number: str,
        *,
        display_name: str,
        payload: dict[str, Any],
        now: datetime,
        commit: bool,
    ) -> None:
        # Cache is derived data: a failed upsert must not break the lookup nor the caller's tx
        try:
            async with self._session.begin_nested():
                await self._repo.upsert(
                    document_type=document_type,
                    document_number=document_number,
                    display_name=display_name,
                    raw_payload=payload,
                    fetched_at=now,
                    expires_at=now + timedelta(days=self._settings.document_cache_ttl_days),
                )
            if commit:
                await self._session.commit()
        except Exception:
            logger.exception("Failed to persist document_lookups cache entry.")
