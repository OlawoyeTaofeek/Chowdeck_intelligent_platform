"""PostgreSQL connection settings for the Chowdeck data platform.

Values come from environment variables or a ``.env`` file in the working directory.
The connection variables use the same ``POSTGRES_*`` names as docker-compose, so the
database credentials live in exactly one place.

    POSTGRES_HOST, POSTGRES_PORT, POSTGRES_DB, POSTGRES_USER, POSTGRES_PASSWORD
    POSTGRES_SSLMODE, POSTGRES_CONNECT_TIMEOUT, POSTGRES_APPLICATION_NAME, POSTGRES_SCHEMA_NAME
    DB_POOL_MIN_SIZE, DB_POOL_MAX_SIZE, DB_POOL_TIMEOUT, DB_POOL_MAX_LIFETIME, DB_POOL_MAX_IDLE

Usage:
    from database import get_database_settings

    db = get_database_settings()
    pool = AsyncConnectionPool(
        db.dsn,
        min_size=db.pool.min_size,
        max_size=db.pool.max_size,
        timeout=db.pool.timeout,
    )
    logger.info("Connecting to %s", db.safe_dsn)   # never log db.dsn
"""

import re
from functools import lru_cache
from typing import Literal
from urllib.parse import quote, urlencode

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

SSLMode = Literal["disable", "allow", "prefer", "require", "verify-ca", "verify-full"]
_CFG = dict(env_file=".env", env_file_encoding="utf-8", extra="ignore", frozen=True)


class PoolSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="DB_POOL_", **_CFG)

    min_size: int = Field(2, ge=0)
    max_size: int = Field(10, ge=1)
    timeout: float = Field(30.0, gt=0)
    max_lifetime: float = Field(3600.0, gt=0)
    max_idle: float = Field(600.0, gt=0)

    @model_validator(mode="after")
    def _check_sizes(self) -> "PoolSettings":
        if self.min_size > self.max_size:
            raise ValueError(
                f"min_size ({self.min_size}) cannot exceed max_size ({self.max_size})"
            )
        return self


class DatabaseSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="POSTGRES_", **_CFG)

    host: str = Field("127.0.0.1", min_length=1)  # not "localhost": avoids a 10 s IPv6 fallback on Windows
    port: int = Field(5432, ge=1, le=65535)
    db: str = Field("chowdeck", min_length=1)
    user: str = Field("chowdeck", min_length=1)
    password: SecretStr
    sslmode: SSLMode = "prefer"
    connect_timeout: int = Field(10, gt=0)
    application_name: str = Field("chowdeck-platform", min_length=1)
    schema_name: str = Field("app", min_length=1)
    pool: PoolSettings = Field(default_factory=PoolSettings)

    @field_validator("password")
    @classmethod
    def _password_not_blank(cls, v: SecretStr) -> SecretStr:
        if not v.get_secret_value().strip():
            raise ValueError("POSTGRES_PASSWORD must not be blank")
        return v

    @field_validator("schema_name")
    @classmethod
    def _valid_schema(cls, v: str) -> str:
        if not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]*", v):
            raise ValueError("POSTGRES_SCHEMA_NAME must be a valid PostgreSQL identifier")
        return v

    @field_validator("host", "user", "db", "application_name")
    @classmethod
    def _not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("Database connection settings cannot be blank")
        return v

    def _build_dsn(self, pwd: str) -> str:
        q = urlencode(
            {
                "sslmode": self.sslmode,
                "connect_timeout": self.connect_timeout,
                "application_name": self.application_name,
                "options": f"-csearch_path={self.schema_name},public",
            },
            quote_via=quote,
        )
        return (
            f"postgresql://{quote(self.user, safe='')}:{pwd}"
            f"@{quote(self.host, safe='')}:{self.port}/{quote(self.db, safe='')}?{q}"
        )

    @property
    def dsn(self) -> str:
        return self._build_dsn(quote(self.password.get_secret_value(), safe=""))

    @property
    def safe_dsn(self) -> str:
        return self._build_dsn("***")


@lru_cache(maxsize=1)
def get_database_settings() -> DatabaseSettings:
    return DatabaseSettings()