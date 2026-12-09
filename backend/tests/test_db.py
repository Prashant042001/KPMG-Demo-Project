"""Database foundation: configuration, engine, session lifecycle and Alembic migrations."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import inspect, text
from sqlalchemy.orm import Session

from app import db
from app.config import BACKEND_DIR, get_settings


def _configure(monkeypatch, url: str) -> None:
    monkeypatch.setenv("KNOT_DATABASE_URL", url)
    get_settings.cache_clear()
    db.reset_engine()


@pytest.fixture(autouse=True)
def _restore_configuration():
    yield
    db.reset_engine()
    get_settings.cache_clear()


@pytest.fixture
def db_file(tmp_path, monkeypatch) -> Path:
    """The application configured to use a SQLite file in a temporary folder (not created yet)."""
    path = tmp_path / "data" / "knot_test.db"
    _configure(monkeypatch, f"sqlite:///{path.as_posix()}")
    return path


def _alembic_config(url: str | None = None) -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.attributes["configure_logging"] = False
    if url:
        cfg.set_main_option("sqlalchemy.url", url)
    return cfg


# --------------------------------------------------------------------------------------------------- configuration

def test_default_database_is_a_local_sqlite_file_in_the_data_folder(monkeypatch):
    _configure(monkeypatch, "")
    url = db.database_url()
    assert url.get_backend_name() == "sqlite"
    assert Path(url.database) == BACKEND_DIR / "data" / "knot.db" == db.DEFAULT_SQLITE_PATH


def test_default_database_file_is_ignored_by_git():
    git = shutil.which("git")
    if git is None or not (BACKEND_DIR.parent / ".git").exists():
        pytest.skip("not a Git checkout")
    for name in ("knot.db", "knot.db-journal", "knot.db-wal"):
        target = db.DEFAULT_SQLITE_PATH.with_name(name)
        res = subprocess.run([git, "check-ignore", "-q", str(target)], cwd=BACKEND_DIR.parent)
        assert res.returncode == 0, name


def test_relative_sqlite_path_is_resolved_against_the_backend_folder(monkeypatch):
    _configure(monkeypatch, "sqlite:///data/other.db")
    assert Path(db.database_url().database) == BACKEND_DIR / "data" / "other.db"


def test_postgresql_url_is_accepted_and_its_password_is_never_described(monkeypatch):
    _configure(monkeypatch, "postgresql+psycopg://knot:s3cret@db.example:5432/knot")
    url = db.database_url()
    assert (url.get_backend_name(), url.host, url.database) == ("postgresql", "db.example", "knot")
    assert "s3cret" not in db.describe_database()


def test_invalid_url_is_rejected_without_echoing_it(monkeypatch):
    _configure(monkeypatch, "not a url with s3cret")
    with pytest.raises(ValueError) as exc:
        db.database_url()
    assert "s3cret" not in str(exc.value)


# ---------------------------------------------------------------------------------------------- engine and sessions

def test_engine_is_created_lazily_and_connects(db_file):
    assert not db_file.exists()
    with db.get_engine().connect() as conn:
        assert conn.execute(text("SELECT 1")).scalar() == 1
    assert db_file.exists()
    assert db.get_engine() is db.get_engine()


def test_sqlite_connections_enforce_foreign_keys(db_file):
    with db.get_engine().connect() as conn:
        assert conn.execute(text("PRAGMA foreign_keys")).scalar() == 1


def test_in_memory_sqlite_shares_one_database_between_connections():
    engine = db.create_db_engine("sqlite://")
    try:
        with engine.begin() as conn:
            conn.execute(text("CREATE TABLE t (v INTEGER)"))
            conn.execute(text("INSERT INTO t VALUES (7)"))
        with engine.connect() as conn:
            assert conn.execute(text("SELECT v FROM t")).scalar() == 7
    finally:
        engine.dispose()


def test_data_persists_after_the_engine_is_closed(db_file):
    with db.session_scope() as session:
        session.execute(text("CREATE TABLE note (id INTEGER PRIMARY KEY, body TEXT NOT NULL)"))
        session.execute(text("INSERT INTO note (body) VALUES ('kept')"))
    db.reset_engine()
    with db.session_scope() as session:
        assert session.execute(text("SELECT body FROM note")).scalars().all() == ["kept"]


def test_session_scope_rolls_back_on_error(db_file):
    with db.session_scope() as session:
        session.execute(text("CREATE TABLE note (id INTEGER PRIMARY KEY, body TEXT NOT NULL)"))
    with pytest.raises(RuntimeError):
        with db.session_scope() as session:
            session.execute(text("INSERT INTO note (body) VALUES ('lost')"))
            raise RuntimeError("boom")
    with db.session_scope() as session:
        assert session.execute(text("SELECT COUNT(*) FROM note")).scalar() == 0
    assert db.get_engine().pool.checkedout() == 0


def _session_app() -> FastAPI:
    api = FastAPI()

    @api.post("/notes")
    def add(body: str, fail: bool = False, session: Session = Depends(db.get_db)):
        session.execute(text("INSERT INTO note (body) VALUES (:b)"), {"b": body})
        in_use = db.get_engine().pool.checkedout()
        if fail:
            raise RuntimeError("boom")
        session.commit()
        return {"connections_in_use": in_use}

    @api.get("/notes")
    def notes(session: Session = Depends(db.get_db)):
        return session.execute(text("SELECT body FROM note ORDER BY id")).scalars().all()

    return api


def test_request_session_is_closed_after_each_request_and_rolled_back_on_error(db_file):
    with db.session_scope() as session:
        session.execute(text("CREATE TABLE note (id INTEGER PRIMARY KEY, body TEXT NOT NULL)"))
    client = TestClient(_session_app(), raise_server_exceptions=False)

    ok = client.post("/notes", params={"body": "saved"})
    assert ok.status_code == 200 and ok.json() == {"connections_in_use": 1}
    assert db.get_engine().pool.checkedout() == 0

    assert client.post("/notes", params={"body": "discarded", "fail": True}).status_code == 500
    assert db.get_engine().pool.checkedout() == 0

    assert client.get("/notes").json() == ["saved"]
    assert db.get_engine().pool.checkedout() == 0


# ------------------------------------------------------------------------------------------------------- migrations

def test_migrations_have_a_single_head():
    assert len(ScriptDirectory.from_config(_alembic_config()).get_heads()) == 1


def test_migration_upgrade_and_downgrade(db_file):
    cfg = _alembic_config()  # no explicit URL: env.py must use the application's configuration
    head = ScriptDirectory.from_config(cfg).get_current_head()

    command.upgrade(cfg, "head")
    assert db_file.exists()
    with db.get_engine().connect() as conn:
        assert conn.execute(text("SELECT version_num FROM alembic_version")).scalars().all() == [head]

    command.upgrade(cfg, "head")  # repeatable
    command.downgrade(cfg, "base")
    with db.get_engine().connect() as conn:
        assert conn.execute(text("SELECT version_num FROM alembic_version")).scalars().all() == []
        assert set(inspect(conn).get_table_names()) == {"alembic_version"}

    command.upgrade(cfg, "head")
    with db.get_engine().connect() as conn:
        assert conn.execute(text("SELECT version_num FROM alembic_version")).scalars().all() == [head]


def test_migration_accepts_an_explicit_url(tmp_path):
    path = tmp_path / "explicit.db"
    command.upgrade(_alembic_config(f"sqlite:///{path.as_posix()}"), "head")
    assert path.exists()


# ------------------------------------------------------------------------------------------------------ application

def test_application_start_and_existing_endpoints_do_not_touch_the_database(db_file):
    from app.main import app

    client = TestClient(app)
    assert client.get("/api/health").json()["status"] == "ok"
    assert client.get("/api/config").status_code == 200
    assert not db_file.exists() and not db_file.parent.exists()
    assert db.get_engine.cache_info().currsize == 0
