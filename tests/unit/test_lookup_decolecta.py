import logging
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from app.core.config import Settings
from app.core.exceptions import ValidationAppError
from app.modules.lookup.models import DocumentLookup
from app.modules.lookup.service import LookupService, extract_display_name

NOW = datetime(2026, 12, 28, 21, 0, tzinfo=UTC)


def _settings(token: str | None = "secret-token") -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        decolecta_api_token=token,
        decolecta_api_base_url="https://decolecta.test/v1",
        decolecta_timeout_seconds=3.5,
        document_cache_ttl_days=90,
    )


class _Recorder:
    def __init__(self, handler) -> None:
        self.handler = handler
        self.requests: list[httpx.Request] = []
        self.timeouts: list[float] = []

    def factory(self, timeout_seconds: float) -> httpx.AsyncClient:
        self.timeouts.append(timeout_seconds)

        def _handle(request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            return self.handler(request)

        return httpx.AsyncClient(transport=httpx.MockTransport(_handle), timeout=timeout_seconds)


def _make_service(
    handler=None,
    *,
    token: str | None = "secret-token",
    cached: DocumentLookup | None = None,
) -> tuple[LookupService, _Recorder, MagicMock]:
    recorder = _Recorder(handler or (lambda request: httpx.Response(500)))
    session = MagicMock()
    session.commit = AsyncMock()

    @asynccontextmanager
    async def _nested():
        yield

    session.begin_nested = _nested
    service = LookupService(
        session,
        settings=_settings(token),
        clock=lambda: NOW,
        client_factory=recorder.factory,
    )
    repo = MagicMock()
    repo.get_valid = AsyncMock(return_value=cached)
    repo.upsert = AsyncMock()
    service._repo = repo
    return service, recorder, repo


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("doc_type", "number"),
    [("DNI", "1234567"), ("DNI", "123456789"), ("DNI", "1234567a"), ("RUC", "2060103001"), ("RUC", "abcdefghijk"), ("CE", "12345678")],
)
async def test_invalid_document_format_raises_422_validation_error(doc_type: str, number: str) -> None:
    service, recorder, repo = _make_service()

    with pytest.raises(ValidationAppError) as exc_info:
        await service.resolve_document(doc_type, number)

    assert exc_info.value.status_code == 422
    assert exc_info.value.code == "VALIDATION_ERROR"
    assert recorder.requests == []
    repo.get_valid.assert_not_awaited()


@pytest.mark.asyncio
async def test_valid_cache_entry_short_circuits_http_call() -> None:
    cached = DocumentLookup(
        document_type="DNI",
        document_number="12345678",
        display_name="JUAN PEREZ",
        raw_payload={},
        fetched_at=NOW,
        expires_at=NOW + timedelta(days=1),
    )
    service, recorder, _ = _make_service(cached=cached)

    result = await service.resolve_document("dni", "12345678")

    assert result.source == "CACHE"
    assert result.display_name == "JUAN PEREZ"
    assert recorder.requests == []


@pytest.mark.asyncio
async def test_decolecta_success_upserts_cache_with_ttl_and_uses_bearer_token() -> None:
    payload = {"full_name": "JUAN PEREZ GARCIA", "document_number": "12345678"}
    service, recorder, repo = _make_service(lambda request: httpx.Response(200, json=payload))

    result = await service.resolve_document("DNI", "12345678", commit=True)

    assert result.source == "DECOLECTA"
    assert result.display_name == "JUAN PEREZ GARCIA"
    request = recorder.requests[0]
    assert request.url.path == "/v1/reniec/dni"
    assert request.url.params["numero"] == "12345678"
    assert request.headers["Authorization"] == "Bearer secret-token"
    assert recorder.timeouts == [3.5]
    kwargs = repo.upsert.await_args.kwargs
    assert kwargs["document_type"] == "DNI"
    assert kwargs["expires_at"] == NOW + timedelta(days=90)
    assert kwargs["raw_payload"] == payload
    service._session.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_ruc_lookup_uses_sunat_endpoint_and_razon_social() -> None:
    payload = {"razon_social": "EMPRESA EJEMPLO S.A.C.", "numero_documento": "20601030013"}
    service, recorder, _ = _make_service(lambda request: httpx.Response(200, json=payload))

    result = await service.resolve_document("RUC", "20601030013")

    assert result.display_name == "EMPRESA EJEMPLO S.A.C."
    assert recorder.requests[0].url.path == "/v1/sunat/ruc"
    service._session.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_timeout_logs_error_and_returns_manual_fallback_without_raising(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def _raise_timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    service, _, repo = _make_service(_raise_timeout)

    with caplog.at_level(logging.ERROR, logger="app.modules.lookup.service"):
        result = await service.resolve_document("DNI", "12345678")

    assert result.source == "FALLBACK_MANUAL"
    assert result.display_name is None
    assert any("timed out" in record.getMessage() for record in caplog.records)
    repo.upsert.assert_not_awaited()


@pytest.mark.asyncio
async def test_http_error_status_returns_manual_fallback_and_logs() -> None:
    service, _, repo = _make_service(lambda request: httpx.Response(503))

    result = await service.resolve_document("RUC", "20601030013")

    assert result.source == "FALLBACK_MANUAL"
    repo.upsert.assert_not_awaited()


@pytest.mark.asyncio
async def test_missing_token_skips_http_and_returns_manual_fallback() -> None:
    service, recorder, _ = _make_service(token=None)

    result = await service.resolve_document("DNI", "12345678")

    assert result.source == "FALLBACK_MANUAL"
    assert recorder.requests == []


@pytest.mark.asyncio
async def test_malformed_body_returns_manual_fallback() -> None:
    service, _, repo = _make_service(lambda request: httpx.Response(200, content=b"not-json"))

    result = await service.resolve_document("DNI", "12345678")

    assert result.source == "FALLBACK_MANUAL"
    repo.upsert.assert_not_awaited()


@pytest.mark.asyncio
async def test_cache_write_failure_does_not_break_successful_lookup() -> None:
    service, _, repo = _make_service(
        lambda request: httpx.Response(200, json={"full_name": "ANA TORRES"})
    )
    repo.upsert = AsyncMock(side_effect=RuntimeError("db down"))

    result = await service.resolve_document("DNI", "87654321", commit=True)

    assert result.source == "DECOLECTA"
    assert result.display_name == "ANA TORRES"
    service._session.commit.assert_not_awaited()


def test_extract_display_name_composes_dni_parts_when_full_name_missing() -> None:
    name = extract_display_name(
        "DNI",
        {"first_name": "JUAN", "first_last_name": "PEREZ", "second_last_name": "GARCIA"},
    )
    assert name == "PEREZ GARCIA JUAN"
    assert extract_display_name("DNI", {}) is None
