"""Test fixtures: a dedicated PostgreSQL schema per test session.

The suite runs against PostgreSQL 16 (no SQLite fallback): the module relies
on JSONB, partial unique indexes and `gen_random_uuid()`, all served by the
target database. DATABASE_URL and PODCAST_DB_SCHEMA are read from the
environment; credentials never live in the repository.
"""
from __future__ import annotations

import os
import uuid

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import text

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def pytest_configure(config: pytest.Config) -> None:
    if not os.environ.get("DATABASE_URL"):
        raise pytest.UsageError(
            "DATABASE_URL 未设置：请先在环境变量中提供 PostgreSQL 16 连接串再运行测试"
        )
    if not os.environ.get("PODCAST_PLAY_SIGNING_KEY"):
        os.environ["PODCAST_PLAY_SIGNING_KEY"] = "test-signing-key-not-a-secret"
    os.environ.setdefault("PODCAST_AUDIO_CDN_BASE", "https://media.example.test")


@pytest.fixture(scope="session")
def schema_name() -> str:
    return f"podcast_test_{uuid.uuid4().hex[:10]}"


@pytest.fixture(scope="session", autouse=True)
def migrated_database(schema_name: str):
    """Run alembic upgrade head inside a throwaway schema, drop it afterwards."""
    os.environ["PODCAST_DB_SCHEMA"] = schema_name

    from app.config import reset_settings_cache
    from app.db import get_engine, get_session_factory

    reset_settings_cache()

    cfg = Config(os.path.join(REPO_ROOT, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(REPO_ROOT, "alembic"))
    command.upgrade(cfg, "head")

    yield schema_name

    engine = get_engine()
    engine.dispose()
    from sqlalchemy import create_engine

    admin = create_engine(os.environ["DATABASE_URL"], future=True)
    with admin.begin() as connection:
        connection.execute(text(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE'))
    admin.dispose()


@pytest.fixture()
def db(migrated_database: str):
    """Session bound to the test schema, truncated before each test."""
    from app.db import get_engine, get_session_factory

    engine = get_engine()
    with engine.begin() as connection:
        connection.execute(
            text(
                "TRUNCATE TABLE audit_logs, podcast_audio_assets, podcast_distributions, "
                "podcast_episodes, podcast_settings RESTART IDENTITY CASCADE"
            )
        )
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


@pytest.fixture()
def cache():
    from app.cache import MemoryModeCache

    return MemoryModeCache()


@pytest.fixture()
def client(db, cache, migrated_database: str):
    """TestClient with the db session and mode cache overridden."""
    from app.cache import get_mode_cache
    from app.db import get_session
    from app.main import create_app

    app = create_app()
    app.dependency_overrides[get_session] = lambda: db
    app.dependency_overrides[get_mode_cache] = lambda: cache
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture()
def ids():
    return {"org_id": uuid.uuid4(), "site_id": uuid.uuid4()}


def admin_headers(org_id: uuid.UUID, actor_id: str = "actor-0001") -> dict[str, str]:
    return {
        "X-Actor-Id": actor_id,
        "X-Actor-Roles": "podcast_admin",
        "X-Org-Id": str(org_id),
    }


def viewer_headers(org_id: uuid.UUID, actor_id: str = "actor-0002") -> dict[str, str]:
    return {
        "X-Actor-Id": actor_id,
        "X-Actor-Roles": "member",
        "X-Org-Id": str(org_id),
    }