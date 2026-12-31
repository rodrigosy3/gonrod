from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # APP
    app_name: str = "gonrod"
    app_env: str = "development"
    app_debug: bool = False
    app_cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]
    log_level: str = "INFO"

    # DATABASE
    database_url: str = "postgresql+asyncpg://gonrod:change_me_db_password@localhost:5432/gonrod"

    # SECURITY
    jwt_secret_key: str = "change_me_to_at_least_32_bytes_random_secret_key"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60
    refresh_token_expire_days: int = 30
    refresh_cookie_name: str = "gonrod_refresh_token"
    refresh_cookie_secure: bool = False
    ws_ticket_ttl_seconds: int = 30

    # BOOTSTRAP_OWNER
    bootstrap_owner_username: str | None = None
    bootstrap_owner_password: str | None = None
    bootstrap_owner_full_name: str = "Propietario Principal"

    # DECOLECTA
    decolecta_api_base_url: str = "https://api.decolecta.com/v1"
    decolecta_api_token: str | None = None
    decolecta_timeout_seconds: float = 3.5
    document_cache_ttl_days: int = 90

    # TELEGRAM
    telegram_bot_token: str | None = None
    telegram_chat_id: str | None = None
    telegram_timeout_seconds: float = 10.0

    @property
    def is_production(self) -> bool:
        return self.app_env.lower() == "production"

    @property
    def effective_cookie_secure(self) -> bool:
        return self.refresh_cookie_secure or self.is_production

    @property
    def refresh_cookie_max_age(self) -> int:
        return self.refresh_token_expire_days * 86400


@lru_cache
def get_settings() -> Settings:
    return Settings()
