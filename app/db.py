"""Database engine and session wiring (SQLAlchemy 2.x + psycopg 3)."""
from __future__ import annotations

from collections.abc import Iterator

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings


class Base(DeclarativeBase):
    """Declarative base for all business tables."""


_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None


def get_engine() -> Engine:
    global _engine
    if _engine is None:
        settings = get_settings()
        engine = create_engine(settings.database_url, pool_pre_ping=True, future=True)
        schema = settings.db_schema
        if schema and schema != "public":

            @event.listens_for(engine, "connect")
            def _apply_search_path(dbapi_connection, _record) -> None:
                cursor = dbapi_connection.cursor()
                try:
                    cursor.execute(f'SET search_path TO "{schema}"')
                finally:
                    cursor.close()

        _engine = engine
    return _engine


def get_session_factory() -> sessionmaker[Session]:
    global _session_factory
    if _session_factory is None:
        _session_factory = sessionmaker(
            bind=get_engine(), expire_on_commit=False, future=True, autoflush=False
        )
    return _session_factory


def get_session() -> Iterator[Session]:
    """FastAPI dependency yielding a scoped session."""
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()

