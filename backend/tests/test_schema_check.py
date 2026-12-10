"""Start-up refuses a database that is missing or at another migration revision, and never creates or migrates one."""
from __future__ import annotations

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from app import main
from app.config import BACKEND_DIR, get_settings
from app.db import reset_engine
from app.db.check import main as check_main
from app.db.schema import DatabaseNotReadyError, assert_ready, inspect_database, required_revision


def _migrate(url: str, revision: str) -> None:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", url)
    command.upgrade(cfg, revision)


@pytest.fixture
def database(tmp_path, monkeypatch):
    """Point the application at a file in a temporary folder; returns (path, url)."""
    path = tmp_path / "knot.db"
    url = f"sqlite:///{path.as_posix()}"
    monkeypatch.setenv("KNOT_DATABASE_URL", url)
    get_settings.cache_clear()
    reset_engine()
    yield path, url
    get_settings.cache_clear()
    reset_engine()


def test_a_missing_database_is_reported_and_never_created(database):
    path, _ = database
    report = inspect_database()
    assert report["ready"] is False and report["exists"] is False and "does not exist" in report["problem"]
    with pytest.raises(DatabaseNotReadyError):
        assert_ready()
    assert check_main([]) == 1
    assert not path.exists()  # looking at it did not create it


def test_an_older_revision_is_refused_and_left_as_it_is(database):
    path, url = database
    _migrate(url, "0004")
    before = path.read_bytes()
    report = inspect_database(full=True)
    assert report["revision"] == "0004" and report["required_revision"] == required_revision() == "0005"
    assert report["ready"] is False and "requires 0005" in report["problem"] and report["maintenance_tables_present"] is False
    with pytest.raises(DatabaseNotReadyError, match="revision 0004"):
        assert_ready()
    assert path.read_bytes() == before  # not migrated, not written to


def test_the_required_revision_is_accepted(database):
    _, url = database
    _migrate(url, "head")
    report = inspect_database(full=True)
    assert report["ready"] is True and report["revision"] == "0005" and report["missing_tables"] == []
    assert report["integrity"] == "ok" and report["foreign_key_violations"] == 0 and report["maintenance_tables_present"] is True
    assert assert_ready()["problem"] is None and check_main(["--full"]) == 0


def test_the_application_does_not_start_on_an_older_database(database, monkeypatch):
    path, url = database
    _migrate(url, "0004")
    before = path.read_bytes()
    monkeypatch.setattr(main.settings, "schema_check", True)
    with pytest.raises(DatabaseNotReadyError):
        with TestClient(main.app):
            pass
    assert path.read_bytes() == before
    _migrate(url, "head")
    with TestClient(main.app) as client:
        assert client.get("/api/health").json()["status"] == "ok"


def test_diagnostics_are_off_unless_switched_on_and_never_in_the_api_description(database, monkeypatch):
    _, url = database
    _migrate(url, "head")
    client = TestClient(main.app)
    assert client.get("/api/diagnostics/database").status_code == 404
    assert "/api/diagnostics/database" not in client.get("/openapi.json").json()["paths"]
    assert "path" not in client.get("/api/health").json()
    monkeypatch.setattr(main.settings, "local_diagnostics", True)
    body = client.get("/api/diagnostics/database", params={"full": True}).json()
    assert body["ready"] is True and body["revision"] == body["required_revision"] == "0005" and body["integrity"] == "ok"
