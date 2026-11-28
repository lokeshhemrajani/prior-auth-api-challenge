from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "prior-auth-api"
    app_version: str = "0.1.0"
    environment: str = "local"
    database_url: str = "postgresql+psycopg://prior_auth:prior_auth@localhost:5433/prior_auth"
    log_level: str = "INFO"

    # Fake identity service shared secret. Replace in any shared environment.
    auth_secret: str = "dev-only-change-me"
    auth_token_ttl_seconds: int = 86_400

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def dev_endpoints_enabled(self) -> bool:
        """Development token/user helpers are never exposed in real environments."""
        return self.environment.lower() not in {"production", "staging"}


@lru_cache
def get_settings() -> Settings:
    return Settings()
