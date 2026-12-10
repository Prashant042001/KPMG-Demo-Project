"""Storage locations (database, reports, backups, rehearsal, import sources) and the verified database copy."""
from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from app import db
from app.config import BACKEND_DIR, Settings, get_settings
from app.db import backup
from app.inventory.importer.__main__ import main as inventory_command
from app.maintenance import importer as maintenance

NAMES = ("KNOT_REPORT_DIR", "KNOT_BACKUP_DIR", "KNOT_REHEARSAL_DIR", "KNOT_SOURCE_DIR", "KNOT_IMPORT_PROFILE",
         "KNOT_MAINTENANCE_SOURCE")


@pytest.fixture(autouse=True)
def _restore_configuration():
    yield
    db.reset_engine()
    get_settings.cache_clear()


def _settings(monkeypatch, **values) -> Settings:
    for name in NAMES:
        monkeypatch.setenv(name, values.get(name, ""))
    get_settings.cache_clear()
    return get_settings()


def test_the_test_run_is_sandboxed_away_from_the_configured_database():
    get_settings.cache_clear()
    assert "knot_tests_" in db.database_url().database
    assert "knot_tests_" in str(get_settings().report_dir)


def test_storage_defaults_stay_inside_the_ignored_data_folder(monkeypatch):
    s = _settings(monkeypatch)
    assert s.report_dir == BACKEND_DIR / "data" / "import_reports"
    assert s.backup_dir == BACKEND_DIR / "data" / "backups"
    assert s.rehearsal_dir == BACKEND_DIR / "data" / "rehearsal"
    assert s.source_dir is None and s.import_profile is None and s.maintenance_source is None


def test_storage_paths_come_from_the_environment(monkeypatch, tmp_path):
    s = _settings(monkeypatch, KNOT_REPORT_DIR=str(tmp_path / "r"), KNOT_BACKUP_DIR=str(tmp_path / "b"),
                  KNOT_REHEARSAL_DIR="data/try", KNOT_SOURCE_DIR=str(tmp_path / "Source Files"),
                  KNOT_IMPORT_PROFILE="config/import/example_inventory.json",
                  KNOT_MAINTENANCE_SOURCE=str(tmp_path / "set.sqlite"))
    assert (s.report_dir, s.backup_dir) == (tmp_path / "r", tmp_path / "b")
    assert s.rehearsal_dir == BACKEND_DIR / "data" / "try"  # relative: against the backend folder
    assert s.source_dir == tmp_path / "Source Files" and s.maintenance_source == tmp_path / "set.sqlite"
    assert s.import_profile == BACKEND_DIR / "config" / "import" / "example_inventory.json"


def test_importers_need_a_source_when_none_is_configured(monkeypatch, capsys):
    _settings(monkeypatch)
    for command in (inventory_command, maintenance.main):
        with pytest.raises(SystemExit) as exc:
            command([])
        assert exc.value.code == 2
    assert "KNOT_SOURCE_DIR" in capsys.readouterr().err


def _database(path: Path) -> Path:
    con = sqlite3.connect(path)
    con.executescript("create table alembic_version (version_num text); insert into alembic_version values ('0003');"
                      "create table sites (id integer primary key, name text);"
                      "insert into sites (name) values ('a'), ('b'), ('c');")
    con.commit()
    con.close()
    return path


def test_backup_is_verified_checksummed_and_never_overwrites(monkeypatch, tmp_path, capsys):
    source = _database(tmp_path / "knot.db")
    original = backup.sha256(source)
    _settings(monkeypatch, KNOT_BACKUP_DIR=str(tmp_path / "backups"), KNOT_REHEARSAL_DIR=str(tmp_path / "rehearsal"))
    monkeypatch.setenv("KNOT_DATABASE_URL", f"sqlite:///{source.as_posix()}")
    get_settings.cache_clear()

    assert backup.main(["--label", "pre-0004"]) == 0
    assert backup.main(["--rehearsal"]) == 0
    (copy,) = (tmp_path / "backups").glob("*.db")
    (trial,) = (tmp_path / "rehearsal").glob("*.db")
    assert copy.name.startswith("knot_pre-0004_") and copy.name.endswith("_v0003.db") and "_rehearsal_" in trial.name
    assert Path(f"{copy}.sha256").read_text().split() == [backup.sha256(copy), copy.name]
    assert backup.inspect_database(copy) == backup.inspect_database(source)
    assert backup.inspect_database(copy)["counts"]["sites"] == 3
    assert backup.sha256(source) == original  # the database itself is only read
    assert "SHA-256" in capsys.readouterr().out

    import datetime as dt
    now = dt.datetime(2026, 1, 2, 3, 4, 5)
    backup.create_copy(source, tmp_path / "backups", now=now)
    with pytest.raises(backup.BackupError, match="overwrite"):
        backup.create_copy(source, tmp_path / "backups", now=now)
    with pytest.raises(backup.BackupError, match="label"):
        backup.create_copy(source, tmp_path / "backups", label="../escape")


def test_backup_refuses_a_missing_or_non_sqlite_database(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("KNOT_DATABASE_URL", f"sqlite:///{(tmp_path / 'absent.db').as_posix()}")
    get_settings.cache_clear()
    assert backup.main(["--output-dir", str(tmp_path / "out")]) == 1
    assert not (tmp_path / "absent.db").exists() and not (tmp_path / "out").exists()
    monkeypatch.setenv("KNOT_DATABASE_URL", "postgresql+psycopg://knot:s3cret@db.example:5432/knot")
    get_settings.cache_clear()
    assert backup.main([]) == 1
    assert "s3cret" not in capsys.readouterr().err


def test_demonstration_reference_date_is_configurable(monkeypatch):
    import datetime as dt

    monkeypatch.delenv("KNOT_DEMO_REFERENCE_DATE", raising=False)
    assert Settings(_env_file=None).demo_reference_date == dt.date(2026, 12, 10)  # not the machine's current date
    monkeypatch.setenv("KNOT_DEMO_REFERENCE_DATE", "2027-01-15")
    assert Settings(_env_file=None).demo_reference_date == dt.date(2027, 1, 15)
    monkeypatch.setenv("KNOT_DEMO_REFERENCE_DATE", "next week")
    with pytest.raises(ValueError):
        Settings(_env_file=None)
