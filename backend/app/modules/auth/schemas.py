from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

UserRole = Literal["OWNER", "ADMIN", "CASHIER", "WAITER", "CUSTOMER"]
StaffRole = Literal["OWNER", "ADMIN", "CASHIER", "WAITER"]


class CurrentUserDTO(BaseModel):
    model_config = ConfigDict(from_attributes=True, frozen=True)

    id: UUID
    username: str
    full_name: str
    role: UserRole
    is_active: bool


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=50)
    password: str = Field(min_length=1, max_length=255)
    device_label: str = Field(default="Navegador PWA", min_length=1, max_length=150)

    @field_validator("username", "device_label")
    @classmethod
    def strip_whitespace(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("El campo no puede estar vacío.")
        return cleaned


class AuthUserSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    username: str
    full_name: str
    role: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
    user: AuthUserSummary


class SessionItemResponse(BaseModel):
    id: UUID
    device_label: str
    ip_address: str | None
    created_at: datetime
    expires_at: datetime
    is_current: bool


class WsTicketResponse(BaseModel):
    ticket: str
    expires_in: int


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    username: str
    full_name: str
    role: str
    is_active: bool
    created_at: datetime


class UserCreateRequest(BaseModel):
    username: str = Field(min_length=2, max_length=50)
    password: str = Field(min_length=8, max_length=128)
    full_name: str = Field(min_length=1, max_length=120)
    role: StaffRole

    @field_validator("username", "full_name")
    @classmethod
    def validate_trimmed(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("El campo no puede estar vacío.")
        return cleaned


class UserUpdateRequest(BaseModel):
    full_name: str | None = Field(default=None, min_length=1, max_length=120)
    role: StaffRole | None = None
    password: str | None = Field(default=None, min_length=8, max_length=128)
    is_active: bool | None = None

    @field_validator("full_name")
    @classmethod
    def validate_optional_full_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("El nombre completo no puede estar vacío.")
        return cleaned


class McpTokenCreateRequest(BaseModel):
    label: str = Field(min_length=1, max_length=100)
    expires_in_days: int | None = Field(default=None, ge=1, le=3650)
    user_id: UUID | None = None

    @field_validator("label")
    @classmethod
    def validate_label(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("La etiqueta no puede estar vacía.")
        return cleaned


class McpTokenCreatedResponse(BaseModel):
    id: UUID
    user_id: UUID
    label: str
    token_prefix: str
    plain_token: str
    expires_at: datetime | None
    created_at: datetime


class McpTokenItemResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    label: str
    token_prefix: str
    last_used_at: datetime | None
    expires_at: datetime | None
    revoked_at: datetime | None
    created_at: datetime
