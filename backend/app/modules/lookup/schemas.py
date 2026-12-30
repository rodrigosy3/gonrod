from typing import Literal

from pydantic import BaseModel

DocumentType = Literal["DNI", "RUC"]
LookupSource = Literal["CACHE", "DECOLECTA", "FALLBACK_MANUAL"]


class DocumentLookupResult(BaseModel):
    document_type: DocumentType
    document_number: str
    display_name: str | None
    source: LookupSource
