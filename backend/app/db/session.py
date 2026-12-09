"""Database engine and session management.

The database is configured with ``KNOT_DATABASE_URL`` (see ``app.config.Settings.database_url``). Without it, a local
SQLite file is used. The engine is created on first use, never at import, and tables are created only by Alembic
migrations (``python -m alembic upgrade head`` from the ``backend`` folder).
"""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import BACKEND_DIR, get_settings

# backend/data/ is ignored by Git and is not served by the API.
DEFAULT_SQLITE_PATH = BACKEND_DIR / "data" / "knot.db"
SQLITE_BUSY_TIMEOUT_MS = 5000


def _is_memory(url: URL) -> bool:
    return url.database in (None, "", ":memory:")


def _parse(raw: URL | str) -> URL:
    if isinstance(raw, URL):
        return raw
    try:
        return make_url(raw)
    except ArgumentError:
        # The value may hold credentials, so it is not echoed.
        raise ValueError("KNOT_DATABASE_URL is not a valid SQLAlchemy database URL.") from None


def _normalise(url: URL) -> URL:
    """Resolve a relative SQLite path against the backend folder, so it does not depend on the working directory."""
    if url.get_backend_name() != "sqlite" or _is_memory(url) or url.database.startswith("file:"):
        return url
    path = Path(url.database)
    return url if path.is_absolute() else url.set(database=(BACKEND_DIR / path).as_posix())


def database_url() -> URL:
    """The configured database URL: ``KNOT_DATABASE_URL``, or the default local SQLite file."""
    raw = get_settings().database_url.strip()
    if not raw:
        return URL.create("sqlite", database=DEFAULT_SQLITE_PATH.as_posix())
    return _normalise(_parse(raw))


def describe_database() -> str:
    """The configured database URL with any password hidden, for logs."""
    return database_url().render_as_string(hide_password=True)


def _sqlite_pragmas(dbapi_connection, _record) -> None:
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")  # SQLite does not enforce foreign keys unless asked, per connection
    cursor.execute(f"PRAGMA busy_timeout={SQLITE_BUSY_TIMEOUT_MS}")
    cursor.close()


def create_db_engine(url: URL | str | None = None) -> Engine:
    """Create an engine for ``url`` (default: the configured database). The caller disposes of it."""
    url = database_url() if url is None else _normalise(_parse(url))
    if url.get_backend_name() != "sqlite":
        return create_engine(url, pool_pre_ping=True)

    # Requests and background jobs run on worker threads, so a connection may be used outside the thread that opened it.
    options: dict = {"connect_args": {"check_same_thread": False}}
    if _is_memory(url):
        options["poolclass"] = StaticPool  # one shared connection; otherwise every connection is a separate empty database
    elif not url.database.startswith("file:"):
        Path(url.database).parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(url, **options)
    event.listen(engine, "connect", _sqlite_pragmas)
    return engine


@lru_cache
def get_engine() -> Engine:
    """The application's engine, created on first use."""
    return create_db_engine()


@lru_cache
def _session_factory() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), expire_on_commit=False)


def get_db() -> Iterator[Session]:
    """FastAPI dependency: one session per request, rolled back on error and always closed.

    Nothing is committed implicitly; an endpoint that writes calls ``db.commit()``.
    """
    session = _session_factory()()
    try:
        yield session
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


@contextmanager
def session_scope() -> Iterator[Session]:
    """Session for code outside a request (scripts, background jobs): commits on success, rolls back on error."""
    session = _session_factory()()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def reset_engine() -> None:
    """Close all connections and forget the engine, so the next use reads the configuration again."""
    if get_engine.cache_info().currsize:
        get_engine().dispose()
    get_engine.cache_clear()
    _session_factory.cache_clear()
