"""Local diagnostic: which database the backend is configured to use and whether it can start on it.

    python -m app.db.check            path, revision, required revision, tables (fast)
    python -m app.db.check --full     also the SQLite integrity and foreign-key checks (reads the whole file)
    python -m app.db.check --json     the same report as JSON

Read-only: nothing is created, migrated or changed. Exit code 0 when the backend can start, 1 otherwise.
"""
from __future__ import annotations

import argparse
import json
import sys

from app.db.schema import inspect_database


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.db.check", description="Read-only check of the configured database.")
    parser.add_argument("--full", action="store_true", help="also run the integrity and foreign-key checks")
    parser.add_argument("--json", action="store_true", help="print the report as JSON")
    args = parser.parse_args(argv)
    report = inspect_database(full=args.full)
    if args.json:
        print(json.dumps(report, indent=2))
        return 0 if report["ready"] else 1
    lines = [
        ("Database", report["database"]),
        ("File", report["path"] or "not a local file"),
        ("File exists", "yes" if report["exists"] else "NO"),
        ("Migration revision", report["revision"] or "none"),
        ("Required revision", report["required_revision"]),
        ("Maintenance tables", "present" if report["maintenance_tables_present"] else "MISSING"),
    ]
    if args.full:
        lines += [("Integrity", report.get("integrity", "not checked")), ("Foreign-key violations", report.get("foreign_key_violations", "not checked"))]
    for label, value in lines:
        print(f"  {label + ':':<24}{value}")
    print(f"  {'Result:':<24}{'READY' if report['ready'] else 'NOT READY'}")
    if report["problem"]:
        print(f"\n  {report['problem']}", file=sys.stderr)
    return 0 if report["ready"] else 1


if __name__ == "__main__":
    sys.exit(main())
