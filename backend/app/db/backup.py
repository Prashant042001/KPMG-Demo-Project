"""Verified copy of the SQLite database, for a backup or a rehearsal.

    python -m app.db.backup                       backup in KNOT_BACKUP_DIR
    python -m app.db.backup --label pre-0004      the label becomes part of the file name
    python -m app.db.backup --rehearsal           working copy in KNOT_REHEARSAL_DIR, to rehearse a migration or import

Run from the backend folder. The database is only read. The copy is checked (integrity, foreign keys, row counts
against the original) and its SHA-256 is written beside it. An existing file is never overwritten. To rehearse, point
``KNOT_DATABASE_URL`` at the rehearsal copy for that command only; to roll back, stop the application and copy a backup
over the database file.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import re
import sqlite3
import sys
from pathlib import Path

from app.config import get_settings
from app.db.session import database_url


class BackupError(Exception):
    pass


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest().upper()


def _read_only(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)


def inspect_database(path: Path) -> dict:
    """Integrity, foreign-key violations, migration version and row count per table, read without changing the file."""
    con = _read_only(path)
    try:
        tables = [r[0] for r in con.execute("select name from sqlite_master where type='table' and name not like 'sqlite_%' order by 1")]
        version = con.execute("select version_num from alembic_version").fetchone() if "alembic_version" in tables else None
        return {
            "integrity": con.execute("pragma integrity_check").fetchone()[0],
            "foreign_key_violations": len(con.execute("pragma foreign_key_check").fetchall()),
            "version": version[0] if version else None,
            "counts": {t: con.execute(f'select count(*) from "{t}"').fetchone()[0] for t in tables},
        }
    finally:
        con.close()


def sqlite_database_path() -> Path:
    url = database_url()
    if url.get_backend_name() != "sqlite" or url.database in (None, "", ":memory:") or url.database.startswith("file:"):
        raise BackupError("Only a SQLite database file can be copied with this command.")
    path = Path(url.database)
    if not path.is_file():
        raise BackupError(f"The database file does not exist: {path}")
    return path


def create_copy(source: Path, folder: Path, *, label: str = "backup", now: dt.datetime | None = None) -> tuple[Path, dict]:
    """Copy ``source`` into ``folder`` with SQLite's online backup, verify the copy and write its checksum file."""
    if not re.fullmatch(r"[A-Za-z0-9._-]+", label):
        raise BackupError("The label may hold only letters, digits, '.', '_' and '-'.")
    before = inspect_database(source)
    stamp = (now or dt.datetime.now()).strftime("%Y%m%d_%H%M%S")
    target = Path(folder) / f"{source.stem}_{label}_{stamp}_v{before['version'] or 'none'}{source.suffix or '.db'}"
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        raise BackupError(f"Refusing to overwrite an existing file: {target}")

    src, dst = _read_only(source), sqlite3.connect(target)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()

    after = inspect_database(target)
    if after["integrity"] != "ok" or after["foreign_key_violations"] or after != before:
        raise BackupError(f"The copy failed verification and must not be used: {target}")
    Path(f"{target}.sha256").write_text(f"{sha256(target)}  {target.name}\n", encoding="ascii")
    return target, after


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.db.backup", description="Make a verified copy of the database.")
    parser.add_argument("--rehearsal", action="store_true", help="Write to KNOT_REHEARSAL_DIR instead of KNOT_BACKUP_DIR.")
    parser.add_argument("--label", help="Text for the file name (default: 'backup' or 'rehearsal').")
    parser.add_argument("--output-dir", type=Path, help="Folder to write to instead of the configured one.")
    args = parser.parse_args(argv)

    settings = get_settings()
    folder = args.output_dir or (settings.rehearsal_dir if args.rehearsal else settings.backup_dir)
    try:
        source = sqlite_database_path()
        target, info = create_copy(source, folder, label=args.label or ("rehearsal" if args.rehearsal else "backup"))
    except BackupError as exc:
        print(f"Copy failed: {exc}", file=sys.stderr)
        return 1
    print(f"Database: {source}")
    print(f"Copy:     {target}")
    print(f"SHA-256:  {sha256(target)}")
    print(f"Verified: integrity ok, foreign keys ok, migration {info['version']}, "
          f"{sum(info['counts'].values())} rows in {len(info['counts'])} tables match the original.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
