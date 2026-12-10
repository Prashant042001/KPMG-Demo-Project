"""Prepare a migrated database for the unified application.

    python -m app.maintenance.consolidate            # report what would be written, change nothing
    python -m app.maintenance.consolidate --apply    # write it

Two things are written, both only by adding rows:

* Users: one per maintenance technician and manager, and one administrator, so that work can be assigned,
  submitted and approved by somebody. They are demonstration users unless the technician or manager is not.
* Duplicate-resolution records for equipment (``asset_match_candidates``). Every demonstration asset is compared with
  the source inventory records of the same site and equipment type, and source records that look alike are compared
  with each other. Nothing is merged or relinked: an outcome is a statement for a person to review.

  possible_duplicate         a demonstration asset and a source record of the same site and equipment type. Sharing
                             a site and a type does not show they are the same equipment.
  insufficient_information   a demonstration asset with no source record of that equipment type at its site.
  confirmed_distinct         source records alike in every stored value that come from one source row: the row
                             itself states several units.

Running it again adds only what is missing. No site, asset or maintenance record is changed.
"""
from __future__ import annotations

import argparse
import sys
from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import describe_database, session_scope
from app.inventory.models import Asset
from app.maintenance.models import AppUser, AssetMatchCandidate, Manager, Technician

ADMINISTRATOR = "Platform Administrator"
SAME_SITE_AND_TYPE = "same_site_and_equipment_type"
NO_COMPARABLE_RECORD = "no_comparable_record"
SAME_SOURCE_ROW = "same_source_row_states_several_units"


def plan_users(session: Session) -> list[AppUser]:
    have_technicians = set(session.scalars(select(AppUser.technician_id).where(AppUser.technician_id.is_not(None))))
    have_managers = set(session.scalars(select(AppUser.manager_id).where(AppUser.manager_id.is_not(None))))
    users: list[AppUser] = []
    if not session.scalar(select(AppUser.id).where(AppUser.role == "administrator").limit(1)):
        users.append(AppUser(name=ADMINISTRATOR, role="administrator", is_synthetic=True))
    for manager in session.scalars(select(Manager).order_by(Manager.id)):
        if manager.id not in have_managers:
            users.append(AppUser(name=manager.name, role="manager", manager_id=manager.id,
                                 operator_id=manager.operator_id, is_synthetic=manager.is_synthetic))
    for technician in session.scalars(select(Technician).order_by(Technician.id)):
        if technician.id not in have_technicians:
            users.append(AppUser(name=technician.name, role="technician", technician_id=technician.id,
                                 operator_id=technician.operator_id, is_synthetic=technician.is_synthetic))
    return users


def plan_matches(session: Session) -> list[dict]:
    existing = {(a, c) for a, c in session.execute(select(AssetMatchCandidate.asset_id, AssetMatchCandidate.candidate_asset_id))}
    rows = session.execute(select(
        Asset.id, Asset.site_id, Asset.equipment_type_id, Asset.is_synthetic, Asset.manufacturer, Asset.model,
        Asset.serial_number, Asset.specs, Asset.source_file, Asset.source_sheet, Asset.source_row).order_by(Asset.id)).all()
    actual: dict[tuple[int, int], list] = defaultdict(list)
    for row in rows:
        if not row.is_synthetic:
            actual[(row.site_id, row.equipment_type_id)].append(row)

    planned: list[dict] = []

    def add(asset_id: int, candidate_id: int | None, rule: str, outcome: str, basis: str) -> None:
        if (asset_id, candidate_id) not in existing:
            existing.add((asset_id, candidate_id))
            planned.append({"asset_id": asset_id, "candidate_asset_id": candidate_id, "rule": rule, "outcome": outcome, "basis": basis})

    for row in rows:
        if not row.is_synthetic:
            continue
        candidates = actual.get((row.site_id, row.equipment_type_id), [])
        if not candidates:
            add(row.id, None, NO_COMPARABLE_RECORD, "insufficient_information",
                "No source inventory record of this equipment type exists at the site, so there is nothing to compare with.")
        for candidate in candidates:
            add(row.id, candidate.id, SAME_SITE_AND_TYPE, "possible_duplicate",
                "Same site and equipment type. No identifier, serial number or source reference is shared, so the "
                "records are not shown to be the same equipment.")

    # Source records of one site and type that are alike in every stored value.
    for group in actual.values():
        alike: dict[tuple, list] = defaultdict(list)
        for row in group:
            alike[(row.manufacturer, row.model, row.serial_number, repr(sorted((row.specs or {}).items())))].append(row)
        for same in alike.values():
            for i, first in enumerate(same):
                for second in same[i + 1:]:
                    one_row = (first.source_file, first.source_sheet, first.source_row) == (second.source_file, second.source_sheet, second.source_row) and first.source_row is not None
                    if one_row:
                        add(first.id, second.id, SAME_SOURCE_ROW, "confirmed_distinct",
                            "Both records come from the same source row, which states more than one unit.")
                    else:
                        add(first.id, second.id, SAME_SITE_AND_TYPE, "possible_duplicate",
                            "Same site, equipment type and stored values, from different source rows.")
    return planned


def summarise(users: list[AppUser], matches: list[dict]) -> dict[str, dict[str, int]]:
    by_role: dict[str, int] = defaultdict(int)
    by_outcome: dict[str, int] = defaultdict(int)
    for user in users:
        by_role[user.role] += 1
    for match in matches:
        by_outcome[match["outcome"]] += 1
    return {"users": dict(by_role), "match_records": dict(by_outcome)}


def run(session: Session, *, apply: bool) -> dict[str, dict[str, int]]:
    users, matches = plan_users(session), plan_matches(session)
    if apply:
        session.add_all(users)
        for start in range(0, len(matches), 2000):
            session.bulk_insert_mappings(AssetMatchCandidate, matches[start:start + 2000])
        session.flush()
    return summarise(users, matches)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.maintenance.consolidate", description=__doc__.splitlines()[0])
    parser.add_argument("--apply", action="store_true", help="Write the rows. Without it, only report.")
    args = parser.parse_args(argv)
    print(f"Database: {describe_database()}")
    with session_scope() as session:
        result = run(session, apply=args.apply)
        if not args.apply:
            session.rollback()
    print("Written:" if args.apply else "Would write (nothing was changed):")
    for group, counts in result.items():
        print(f"  {group}: {sum(counts.values())}")
        for name, count in sorted(counts.items()):
            print(f"    {name}: {count}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
