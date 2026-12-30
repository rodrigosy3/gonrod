from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.lookup.models import DocumentLookup


class LookupRepository:
    """Data access layer for document_lookups (Decolecta cache)."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_valid(
        self,
        document_type: str,
        document_number: str,
        *,
        now: datetime,
    ) -> DocumentLookup | None:
        stmt = select(DocumentLookup).where(
            DocumentLookup.document_type == document_type,
            DocumentLookup.document_number == document_number,
            DocumentLookup.expires_at > now,
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def upsert(
        self,
        *,
        document_type: str,
        document_number: str,
        display_name: str,
        raw_payload: dict[str, Any],
        fetched_at: datetime,
        expires_at: datetime,
    ) -> None:
        stmt = pg_insert(DocumentLookup).values(
            document_type=document_type,
            document_number=document_number,
            display_name=display_name,
            raw_payload=raw_payload,
            fetched_at=fetched_at,
            expires_at=expires_at,
        )
        stmt = stmt.on_conflict_do_update(
            constraint="uq_document_lookups_type_number",
            set_={
                "display_name": stmt.excluded.display_name,
                "raw_payload": stmt.excluded.raw_payload,
                "fetched_at": stmt.excluded.fetched_at,
                "expires_at": stmt.excluded.expires_at,
            },
        )
        await self._session.execute(stmt)
