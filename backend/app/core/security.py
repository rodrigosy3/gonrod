import hashlib
import secrets
from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import jwt
from pwdlib import PasswordHash

from app.core.config import Settings, get_settings
from app.core.exceptions import UnauthorizedError
from app.core.time_utils import utc_now

_password_hasher = PasswordHash.recommended()

PAT_PREFIX_BASE = "gonrod_pat_"


def hash_password(plain_password: str) -> str:
    """Hash a plain-text password with Argon2id."""
    return _password_hasher.hash(plain_password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Verify a plain-text password against a stored Argon2id hash."""
    try:
        return _password_hasher.verify(plain_password, password_hash)
    except Exception:
        return False


def hash_opaque_token(plain_token: str) -> str:
    """Return 64-character SHA-256 hex digest of an opaque token."""
    return hashlib.sha256(plain_token.encode("utf-8")).hexdigest()


def generate_refresh_token() -> tuple[str, str]:
    """Generate a high-entropy opaque refresh token and its SHA-256 hash."""
    plain = secrets.token_urlsafe(48)
    return plain, hash_opaque_token(plain)


def generate_mcp_pat() -> tuple[str, str, str]:
    """Generate an MCP Personal Access Token: (plain_token, token_prefix, token_hash)."""
    # 32 random bytes -> exactly 43 URL-safe base64 characters without padding
    secret_body = secrets.token_urlsafe(32)
    plain_token = f"{PAT_PREFIX_BASE}{secret_body}"
    token_prefix = f"{PAT_PREFIX_BASE}{secret_body[:4]}"
    token_hash = hash_opaque_token(plain_token)
    return plain_token, token_prefix, token_hash


def create_access_token(
    *,
    user_id: UUID,
    username: str,
    role: str,
    settings: Settings | None = None,
) -> tuple[str, int]:
    """Create a 60-minute JWT access token and return (encoded_jwt, expires_in_seconds)."""
    cfg = settings or get_settings()
    now = utc_now()
    expires_delta = timedelta(minutes=cfg.access_token_expire_minutes)
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "username": username,
        "role": role,
        "type": "access",
        "jti": str(uuid4()),
        "iat": int(now.timestamp()),
        "exp": int((now + expires_delta).timestamp()),
    }
    encoded = jwt.encode(payload, cfg.jwt_secret_key, algorithm=cfg.jwt_algorithm)
    return encoded, int(expires_delta.total_seconds())


def decode_access_token(
    token: str,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Decode and validate a JWT access token, raising UnauthorizedError on failure."""
    cfg = settings or get_settings()
    try:
        payload = jwt.decode(
            token,
            cfg.jwt_secret_key,
            algorithms=[cfg.jwt_algorithm],
            options={"require": ["sub", "exp", "iat", "type"]},
        )
    except jwt.PyJWTError as exc:
        raise UnauthorizedError("Token de acceso inválido o expirado.") from exc

    if payload.get("type") != "access":
        raise UnauthorizedError("Tipo de token no válido para este canal.")
    return payload
