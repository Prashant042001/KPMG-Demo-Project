"""Command line of the inventory import.

    python -m app.inventory.importer --source-dir "C:\\path\\to\\workbooks" --profile config/import/<operator>.json
    python -m app.inventory.importer --source-dir "..." --dry-run                      trial run: reports only
    python -m app.inventory.importer --source-dir "..." --force                        repeat an import already done

``--source-dir``, ``--profile`` and the report folder default to ``KNOT_SOURCE_DIR``, ``KNOT_IMPORT_PROFILE`` and
``KNOT_REPORT_DIR`` (see ``.env.example``). Run from the backend folder after ``python -m alembic upgrade head`` and ``python -m app.inventory.seed``.
The source workbooks are only read. Record contents are never printed: only counts.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from sqlalchemy import inspect
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_engine
from app.inventory.importer.report import database_counts, write_reports
from app.inventory.importer.service import RepeatImportError, record_failure, run_import
from app.inventory.importer.workbooks import InventoryImportError, load_profile


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.inventory.importer", description="Import inventory workbooks.")
    settings = get_settings()
    parser.add_argument("--source-dir", type=Path, default=settings.source_dir,
                        help="Folder that holds the source workbooks. Default: KNOT_SOURCE_DIR.")
    parser.add_argument("--profile", type=Path, default=settings.import_profile,
                        help="Import profile. Default: KNOT_IMPORT_PROFILE, else config/import/example_inventory.json.")
    parser.add_argument("--report-dir", type=Path, help="Folder for the reports (default: KNOT_REPORT_DIR).")
    parser.add_argument("--dry-run", action="store_true", help="Write the reports but save nothing to the database.")
    parser.add_argument("--force", action="store_true", help="Repeat the import even if these files were imported before.")
    args = parser.parse_args(argv)
    if args.source_dir is None:
        parser.error("--source-dir is required (or set KNOT_SOURCE_DIR).")

    profile = load_profile(args.profile)
    engine = get_engine()
    if not inspect(engine).has_table("import_batches"):
        print("The database is not up to date. Run 'python -m alembic upgrade head' first.", file=sys.stderr)
        return 2
    with Session(engine) as session:
        try:
            batch = run_import(session, args.source_dir, profile, force=args.force)
            folder = write_reports(session, batch, args.report_dir, trial=args.dry_run)
            totals, batch_id = database_counts(session, batch.operator_id), batch.id
            if args.dry_run:
                session.rollback()
            else:
                session.commit()
        except RepeatImportError as exc:
            session.rollback()
            print(str(exc))
            return 3
        except Exception as exc:
            session.rollback()
            if not args.dry_run:
                record_failure(session, profile, exc)
                session.commit()
            if isinstance(exc, InventoryImportError):
                print(f"Import failed: {exc}", file=sys.stderr)
                return 1
            raise
    print("Trial run: nothing was saved." if args.dry_run else f"Import batch {batch_id} completed.")
    for key in ("sites", "site_technologies", "assets", "import_batches", "open_issues"):
        print(f"  {key.replace('_', ' ')}: {totals[key]}")
    print(f"Reports: {folder}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
