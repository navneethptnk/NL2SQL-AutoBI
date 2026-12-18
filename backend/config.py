"""Application configuration loaded from environment variables."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_SQLITE_PATH = ROOT_DIR / "olist.db"


class Settings(BaseSettings):
    """Runtime settings for the NL2SQL & Automated BI Copilot."""

    model_config = SettingsConfigDict(
        env_file=str(ROOT_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = Field(
        default=f"sqlite:///{DEFAULT_SQLITE_PATH.as_posix()}",
        alias="DATABASE_URL",
    )
    llm_provider: Literal["gemini", "openai"] = Field(
        default="gemini",
        alias="LLM_PROVIDER",
    )
    gemini_api_key: str | None = Field(default=None, alias="GEMINI_API_KEY")
    gemini_model: str = Field(default="gemini-3.5-flash-lite", alias="GEMINI_MODEL")
    openai_api_key: str | None = Field(default=None, alias="OPENAI_API_KEY")
    openai_model: str = Field(default="gpt-4o-mini", alias="OPENAI_MODEL")

    cors_origins: str = Field(
        default="http://localhost:5173,http://127.0.0.1:5173",
        alias="CORS_ORIGINS",
    )
    max_sql_rows: int = Field(default=500, alias="MAX_SQL_ROWS")
    sql_timeout_seconds: int = Field(default=15, alias="SQL_TIMEOUT_SECONDS")
    max_retry_attempts: int = Field(default=2, alias="MAX_RETRY_ATTEMPTS")
    upload_workspace_schema: str = Field(default="nl2sql_workspace", alias="UPLOAD_WORKSPACE_SCHEMA")
    storage_dir: str = Field(default=str(ROOT_DIR / "backend_storage"), alias="STORAGE_DIR")
    max_upload_mb: int = Field(default=250, alias="MAX_UPLOAD_MB")

    @property
    def resolved_database_url(self) -> str:
        """Resolve relative sqlite path and normalize postgres:// -> postgresql+psycopg://."""
        url = self.database_url.strip()
        if url == "sqlite:///./olist.db":
            return f"sqlite:///{DEFAULT_SQLITE_PATH.as_posix()}"
        if url.startswith("postgres://"):
            return "postgresql+psycopg://" + url[len("postgres://") :]
        if url.startswith("postgresql://"):
            return "postgresql+psycopg://" + url[len("postgresql://") :]
        return url

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def dialect(self) -> Literal["sqlite", "postgresql"]:
        url = self.resolved_database_url.lower()
        if url.startswith("postgres"):
            return "postgresql"
        return "sqlite"


@lru_cache
def get_settings() -> Settings:
    return Settings()
