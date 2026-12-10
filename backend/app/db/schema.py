"""Read-only check that the configured database is the one this code needs.

The application never creates or migrates its database at start-up. ``assert_ready`` stops a start against a database
that is missing or at another migration revision, so the code is never served on a schema it does not match (for
example an older production copy). Nothing here writes: a SQLite file is opened read-only and is never created.
"""
from __future__ import annotations

import sqlite3
from functools import lru_cache
from pathlib import Path
from typing import Any

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import inspect, text

from app.config import BACKEND_DIR
from app.db.base import Base
from app.db.session import _is_memory, create_db_engine, database_url, describe_database


class DatabaseNotReadyError(RuntimeError):
    """The configured database is missing, or is not at the revision this code requires."""


@lru_cache
def required_revision() -> str:
    """The newest migration of this code base: the revision the database must be at."""
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    return ScriptDirectory.from_config(config).get_current_head()


def _required_tables() -> list[str]:
    import app.inventory.models  # noqa: F401  (registers the tables)
    import app.maintenance.models  # noqa: F401

    return sorted(Base.metadata.tables)


def _sqlite_file() -> Path | None:
    url = database_url()
    if url.get_backend_name() != "sqlite" or _is_memory(url) or url.database.startswith("file:"):
        return None
    return Path(url.database)


def _read_sqlite(path: Path, full: bool) -> dict[str, Any]:
    connection = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    try:
        tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        revision = None
        if "alembic_version" in tables:
            row = connection.execute("SELECT version_num FROM alembic_version").fetchone()
            revision = row[0] if row else None
        found: dict[str, Any] = {"revision": revision, "tables": tables}
        if full:
            found["integrity"] = connection.execute("PRAGMA integrity_check").fetchone()[0]
            found["foreign_key_violations"] = len(connection.execute("PRAGMA foreign_key_check").fetchall())
        return found
    finally:
        connection.close()


def _read_other(full: bool) -> dict[str, Any]:
    engine = create_db_engine()
    try:
        with engine.connect() as connection:
            tables = set(inspect(connection).get_table_names())
            revision = connection.execute(text("SELECT version_num FROM alembic_version")).scalar() if "alembic_version" in tables else None
        return {"revision": revision, "tables": tables, **({"integrity": "not checked for this database type"} if full else {})}
    finally:
        engine.dispose()


def inspect_database(full: bool = False) -> dict[str, Any]:
    """What the configured database is and whether this code can run on it. ``full`` adds the integrity checks,
    which read the whole file. Read-only; a missing SQLite file is reported, never created."""
    required = required_revision()
    report: dict[str, Any] = {
        "database": describe_database(), "path": None, "exists": True, "revision": None, "required_revision": required,
        "missing_tables": [], "maintenance_tables_present": False, "ready": False, "problem": None,
    }
    path = _sqlite_file()
    if path is not None:
        report["path"] = str(path)
        if not path.is_file():
            report.update(exists=False, problem=f"The database file does not exist: {path}. It is not created automatically.")
            return report
    try:
        found = _read_sqlite(path, full) if path is not None else _read_other(full)
    except Exception as exc:  # unreadable file, refused connection
        report["problem"] = f"The database could not be read ({type(exc).__name__})."
        return report
    tables = found.pop("tables")
    report.update(found)
    report["missing_tables"] = [name for name in _required_tables() if name not in tables]
    report["maintenance_tables_present"] = not any(name.startswith("maintenance_") or name == "app_users" for name in report["missing_tables"])
    if report["revision"] != required:
        report["problem"] = (
            f"The database is at migration revision {report['revision'] or 'none'}, but this code requires {required}. "
            "The application does not migrate a database at start-up. Point KNOT_DATABASE_URL at a database of the "
            "required revision, or migrate this one deliberately after a verified backup.")
    elif report["missing_tables"]:
        report["problem"] = f"The database is at revision {required} but lacks tables: {', '.join(report['missing_tables'][:6])}."
    elif full and report.get("integrity") not in (None, "ok", "not checked for this database type"):
        report["problem"] = "The SQLite integrity check reports damage."
    report["ready"] = report["problem"] is None
    return report


def assert_ready() -> dict[str, Any]:
    """Return the report of a usable database, or raise ``DatabaseNotReadyError`` saying what is wrong."""
    report = inspect_database()
    if not report["ready"]:
        raise DatabaseNotReadyError(f"{report['problem']} (configured database: {report['database']})")
    return report
