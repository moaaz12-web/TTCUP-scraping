from __future__ import annotations

import os
import subprocess
import sys
import uuid
from pathlib import Path

import psycopg
import pytest
from psycopg import sql
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.database_url import render_driver_specific_url
from app.core.config import get_settings
from app.db.session import reset_db_state


@pytest.fixture(scope="session")
def repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session")
def migrated_database_urls(repo_root: Path) -> dict[str, str]:
    admin_database_url = os.getenv("TEST_ADMIN_DATABASE_URL")
    if not admin_database_url:
        pytest.skip("TEST_ADMIN_DATABASE_URL is not set.")

    base_url = make_url(admin_database_url)
    if not base_url.database:
        base_url = base_url.set(database="postgres")

    admin_psycopg_url = render_driver_specific_url(admin_database_url, "postgresql")
    db_name = f"ttcup_test_{uuid.uuid4().hex[:8]}"
    database_url = base_url.set(database=db_name).render_as_string(hide_password=False)
    sync_url = render_driver_specific_url(
        database_url, "postgresql+psycopg"
    )
    async_url = render_driver_specific_url(
        database_url, "postgresql+asyncpg"
    )

    with psycopg.connect(admin_psycopg_url, autocommit=True) as connection:
        connection.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(db_name)))

    env = os.environ.copy()
    env["DATABASE_URL"] = async_url
    migration = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=repo_root,
        env=env,
        capture_output=True,
        text=True,
    )
    if migration.returncode != 0:
        with psycopg.connect(admin_psycopg_url, autocommit=True) as connection:
            connection.execute(
                "SELECT pg_terminate_backend(pid) "
                "FROM pg_stat_activity "
                "WHERE datname = %s AND pid <> pg_backend_pid()",
                (db_name,),
            )
            connection.execute(sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(db_name)))
        raise RuntimeError(migration.stderr or migration.stdout)

    try:
        yield {"async": async_url, "sync": sync_url}
    finally:
        with psycopg.connect(admin_psycopg_url, autocommit=True) as connection:
            connection.execute(
                "SELECT pg_terminate_backend(pid) "
                "FROM pg_stat_activity "
                "WHERE datname = %s AND pid <> pg_backend_pid()",
                (db_name,),
            )
            connection.execute(sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(db_name)))


@pytest.fixture
async def async_engine(migrated_database_urls: dict[str, str]):
    engine = create_async_engine(migrated_database_urls["async"])
    try:
        yield engine
    finally:
        await engine.dispose()


@pytest.fixture
async def db_sessionmaker(migrated_database_urls: dict[str, str]):
    engine = create_async_engine(migrated_database_urls["async"])
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        yield session_factory
    finally:
        await engine.dispose()


@pytest.fixture
def configured_database(monkeypatch: pytest.MonkeyPatch, migrated_database_urls: dict[str, str]):
    monkeypatch.setenv("DATABASE_URL", migrated_database_urls["async"])
    monkeypatch.setenv("APP_NAME", "ttcup-backend")
    monkeypatch.setenv("APP_ENV", "test")
    get_settings.cache_clear()
    reset_db_state()

    try:
        yield migrated_database_urls
    finally:
        get_settings.cache_clear()
        reset_db_state()
