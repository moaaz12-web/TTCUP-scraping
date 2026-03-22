from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.database_url import build_database_url, render_driver_specific_url


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
    )

    app_name: str = Field(default="ttcup-backend", validation_alias="APP_NAME")
    app_env: Literal["development", "test", "production"] = Field(
        default="development",
        validation_alias="APP_ENV",
    )
    postgres_db: str = Field(default="ttcup", validation_alias="POSTGRES_DB")
    postgres_user: str | None = Field(default=None, validation_alias="POSTGRES_USER")
    postgres_password: str | None = Field(default=None, validation_alias="POSTGRES_PASSWORD")
    postgres_host: str = Field(default="postgres", validation_alias="POSTGRES_HOST")
    postgres_port: int = Field(default=5432, validation_alias="POSTGRES_PORT")
    postgres_ssl: str | None = Field(default=None, validation_alias="POSTGRES_SSL")
    database_url: str | None = Field(default=None, validation_alias="DATABASE_URL")
    ttcup_data_dir: Path = Field(
        default=Path("data/ttcup"),
        validation_alias="TTCUP_DATA_DIR",
    )
    ttcup_storage_state_path: Path | None = Field(
        default=None,
        validation_alias="TTCUP_STORAGE_STATE_PATH",
    )
    ttcup_bootstrap_url: str = Field(
        default="https://ttcup.com/",
        validation_alias="TTCUP_BOOTSTRAP_URL",
    )
    ttcup_min_delay_seconds: float = Field(
        default=3.0,
        validation_alias="TTCUP_MIN_DELAY_SECONDS",
    )
    ttcup_max_delay_seconds: float = Field(
        default=6.0,
        validation_alias="TTCUP_MAX_DELAY_SECONDS",
    )
    ttcup_match_render_wait_seconds: float = Field(
        default=8.0,
        validation_alias="TTCUP_MATCH_RENDER_WAIT_SECONDS",
    )

    @property
    def component_sqlalchemy_database_uri(self) -> str:
        missing = []
        if not self.postgres_user:
            missing.append("POSTGRES_USER")
        if not self.postgres_password:
            missing.append("POSTGRES_PASSWORD")

        if missing:
            missing_settings = ", ".join(missing)
            raise ValueError(
                "Database configuration is incomplete. "
                f"Set DATABASE_URL or provide {missing_settings}."
            )

        return build_database_url(
            drivername="postgresql+asyncpg",
            username=self.postgres_user,
            password=self.postgres_password,
            host=self.postgres_host,
            port=self.postgres_port,
            database=self.postgres_db,
            ssl=self.postgres_ssl,
        )

    @property
    def sqlalchemy_database_uri(self) -> str:
        if self.database_url:
            return render_driver_specific_url(
                self.database_url, "postgresql+asyncpg"
            )

        return self.component_sqlalchemy_database_uri

    @property
    def alembic_database_uri(self) -> str:
        return render_driver_specific_url(
            self.sqlalchemy_database_uri, "postgresql+psycopg"
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
