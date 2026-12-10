"""Load an end-to-end maintenance dataset (a SQLite file) into the KNOT database.

    python -m app.maintenance.importer --source "C:\\path\\to\\dataset.sqlite" --dry-run     trial run: reports only
    python -m app.maintenance.importer --source "C:\\path\\to\\dataset.sqlite"               load
    python -m app.maintenance.importer --source "..." --force                                repeat a load already done

Run from the backend folder after ``python -m alembic upgrade head``. Back the database up first
(``python -m app.db.backup``). ``--source`` defaults to ``KNOT_MAINTENANCE_SOURCE`` and the reports go to
``KNOT_REPORT_DIR`` unless ``--report-dir`` is given.

Rules
-----
* The source file is opened read-only and is never changed.
* Sites are matched on the canonical Site ID. No site, region or site technology is created or changed.
* Source assets flagged synthetic become separate asset rows with ``is_synthetic``; they are never matched to or
  merged with stored assets. Their illustrative manufacturer, model family and installation date stay in
  ``source_values`` and do not fill the asset's own columns.
* Every record keeps its source identifier, its source status as written and its synthetic flag.
* A record whose site, asset or parent record cannot be resolved is rejected with a reason; nothing is skipped silently.
* The load is one transaction: any error leaves the database as it was. Records already present (same source
  identifier) are left as stored, so repeating a load adds nothing.
* Record contents are never printed: only counts.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import json
import logging
import sqlite3
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable

from sqlalchemy import func, inspect, select, text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.inventory.models import (
    MAINTENANCE_PROFILE, Asset, EquipmentType, ImportBatch, ImportStatus, Operator, Region, Site, SiteTechnology,
    site_key,
)
from app.maintenance import models as m

log = logging.getLogger("app")

CHUNK = 5000

# Equipment ids of the checklist library -> KNOT equipment type codes. Ids not listed have no KNOT type yet.
EQUIPMENT_TYPES = {
    "ACT-001": "bts_bbu", "ACT-002": "bts_bbu", "ACT-003": "rru_rrh", "ACT-004": "sector_antenna",
    "ACT-005": "microwave_odu", "ACT-006": "router_switch", "PAS-001": "tower", "PAS-008": "earthing_system",
    "PWR-001": "rectifier", "PWR-002": "battery_bank", "PWR-005": "diesel_generator", "CIV-002": "hvac",
}

# Tables and columns the loader reads. A source without them is refused before anything is written.
REQUIRED = {
    "operator_master": ["operator_id"],
    "site_master": ["site_id", "operator_id", "site_name"],
    "equipment_asset_register": ["asset_id", "site_id", "equipment_type_id", "equipment_name", "synthetic"],
    "checklist_library": ["checklist_id", "equipment_id", "equipment_name", "verification_parameter"],
    "maintenance_policies": ["policy_id", "equipment_type_id", "equipment_name", "policy_status", "synthetic"],
    "technician_master": ["technician_id", "name", "synthetic"],
    "manager_master": ["manager_id", "name", "synthetic"],
    "maintenance_schedule": ["schedule_id", "site_id", "asset_id", "due_date", "schedule_status", "synthetic"],
    "work_orders": ["work_order_id", "schedule_id", "site_id", "asset_id", "status", "synthetic"],
    "inspection_runs": ["inspection_run_id", "work_order_id", "site_id", "asset_id", "status", "synthetic"],
    "inspection_results": ["inspection_result_id", "inspection_run_id", "checklist_id", "result", "synthetic"],
    "defect_register": ["defect_id", "site_id", "asset_id", "inspection_run_id", "status", "synthetic"],
    "corrective_actions": ["corrective_action_id", "defect_id", "status", "synthetic"],
    "evidence_register": ["evidence_id", "inspection_run_id", "evidence_type", "synthetic"],
    "approval_history": ["approval_id", "inspection_run_id", "manager_id", "decision", "synthetic"],
    "maintenance_reports": ["maintenance_report_id", "work_order_id", "inspection_run_id", "site_id", "report_status", "synthetic"],
    "manual_maintenance_entries": ["manual_entry_id", "site_id", "review_status", "synthetic"],
}
IDENTIFIERS = {
    "site_master": "site_id", "equipment_asset_register": "asset_id", "checklist_library": "checklist_id",
    "maintenance_policies": "policy_id", "technician_master": "technician_id", "manager_master": "manager_id",
    "maintenance_schedule": "schedule_id", "work_orders": "work_order_id", "inspection_runs": "inspection_run_id",
    "inspection_results": "inspection_result_id", "defect_register": "defect_id",
    "corrective_actions": "corrective_action_id", "evidence_register": "evidence_id", "approval_history": "approval_id",
    "maintenance_reports": "maintenance_report_id", "manual_maintenance_entries": "manual_entry_id",
}
# Source tables that are read for information only, and why they are not loaded.
NOT_LOADED = {
    "manufacturer_master": "illustrative catalogue, not facts about installed equipment",
    "product_catalogue": "illustrative catalogue, not facts about installed equipment",
    "equipment_type_master": "mapped to the existing KNOT equipment types; no new types are created",
    "site_technology_mapping": "site technologies are already stored; compared only",
    "import_log": "documentation of how the dataset was built",
    "read_me": "documentation of how the dataset was built",
    "data_quality_provenance": "documentation of how the dataset was built",
    "source_reconciliation": "documentation of how the dataset was built",
}


class MaintenanceImportError(Exception):
    """The dataset cannot be loaded as it stands. The message is safe to show: it holds no record contents."""


class RepeatImportError(MaintenanceImportError):
    pass


@dataclass
class Reject:
    table: str
    source_id: str
    reason: str


@dataclass
class Result:
    batch_id: int | None = None
    source: dict[str, Any] = field(default_factory=dict)
    counts: dict[str, dict[str, int]] = field(default_factory=dict)  # per source table
    rejects: list[Reject] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    site_match: dict[str, int] = field(default_factory=dict)

    @property
    def reject_reasons(self) -> dict[str, dict[str, int]]:
        found: dict[str, Counter] = defaultdict(Counter)
        for r in self.rejects:
            found[r.table][r.reason] += 1
        return {table: dict(reasons) for table, reasons in sorted(found.items())}


# ------------------------------------------------------------------------------------------------------- the source

def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def open_source(path: Path | str) -> sqlite3.Connection:
    """The dataset, read-only. ``immutable`` keeps SQLite from creating journal files beside it."""
    path = Path(path)
    if not path.is_file():
        raise MaintenanceImportError("The source dataset was not found.")
    try:
        con = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro&immutable=1", uri=True)
        con.execute("select count(*) from sqlite_master").fetchone()
    except sqlite3.DatabaseError as exc:
        raise MaintenanceImportError("The source is not a readable SQLite database.") from exc
    con.row_factory = sqlite3.Row
    return con


def validate_source(con: sqlite3.Connection) -> list[str]:
    """Problems that stop the load before anything is written. An empty list means the source is usable."""
    problems: list[str] = []
    if con.execute("pragma integrity_check").fetchone()[0] != "ok":
        return ["The source database fails its integrity check."]
    tables = {r[0] for r in con.execute("select name from sqlite_master where type = 'table'")}
    for table, columns in REQUIRED.items():
        if table not in tables:
            problems.append(f"Table {table} is missing.")
            continue
        present = {r[1] for r in con.execute(f'pragma table_info("{table}")')}
        missing = [c for c in columns if c not in present]
        if missing:
            problems.append(f"Table {table} lacks column(s): {', '.join(missing)}.")
    if problems:
        return problems
    for table, column in IDENTIFIERS.items():
        total, distinct, blank = con.execute(
            f'select count(*), count(distinct "{column}"), sum("{column}" is null or trim("{column}") = \'\') '
            f'from "{table}"').fetchone()
        if blank:
            problems.append(f"{table}: {blank} row(s) have no {column}.")
        if distinct != total - (blank or 0):
            problems.append(f"{table}: {total - (blank or 0) - distinct} duplicate {column} value(s).")
    if con.execute("select count(*) from operator_master").fetchone()[0] != 1:
        problems.append("operator_master must hold exactly one operator.")
    return problems


def _rows(con: sqlite3.Connection, table: str) -> Iterable[sqlite3.Row]:
    return con.execute(f'select rowid as _row, * from "{table}" order by rowid')


def _text(value: Any) -> str | None:
    if value is None:
        return None
    value = str(value).strip()
    return value or None


def _get(row: sqlite3.Row, column: str) -> Any:
    return row[column] if column in row.keys() else None


def _date(value: Any) -> dt.date | None:
    value = _text(value)
    return dt.date.fromisoformat(value[:10]) if value else None


def _datetime(value: Any) -> dt.datetime | None:
    value = _text(value)
    return dt.datetime.fromisoformat(value) if value else None


# --------------------------------------------------------------------------------------------------------- the load

def run_import(session: Session, source_path: Path | str, *, force: bool = False) -> Result:
    """Load the dataset into the session's transaction. The caller commits, or rolls back for a trial run.

    Raises ``RepeatImportError`` when the same file was already loaded, unless ``force`` is set (which adds nothing
    that is already there).
    """
    path = Path(source_path)
    con = open_source(path)
    try:
        return _Load(session, con, path).run(force=force)
    finally:
        con.close()


def record_failure(session: Session, source_path: Path | str, error: BaseException) -> ImportBatch:
    """Keep a failed load in the import history. Only the kind of error is stored, never record contents."""
    batch = ImportBatch(
        profile=MAINTENANCE_PROFILE, fingerprint="", source_files=[{"file": Path(source_path).name}],
        status=ImportStatus.FAILED, finished_at=dt.datetime.now(dt.timezone.utc),
        message=str(error) if isinstance(error, MaintenanceImportError) else type(error).__name__)
    session.add(batch)
    session.flush()
    return batch


class _Load:
    def __init__(self, session: Session, con: sqlite3.Connection, path: Path):
        self.s, self.con, self.path = session, con, path
        self.result = Result()
        self.ids: dict[str, dict[str, int]] = {}  # source table -> source id -> target id
        self.asset_site: dict[int, int] = {}  # target asset id -> site id

    # ------------------------------------------------------------------------------------------------ bookkeeping

    def _count(self, table: str, key: str, n: int = 1) -> None:
        self.result.counts.setdefault(table, {"source": 0, "inserted": 0, "existing": 0, "skipped": 0, "rejected": 0})
        self.result.counts[table][key] += n

    def _reject(self, table: str, source_id: Any, reason: str) -> None:
        self.result.rejects.append(Reject(table, str(source_id), reason))
        self._count(table, "rejected")

    def _store(self, table: str, model: type, rows: list[dict[str, Any]], key: str = "source_id") -> dict[str, int]:
        """Insert the rows that are not there yet (by source identifier) and return source id -> row id for all."""
        column = getattr(model, key)
        wanted = {r[key] for r in rows}
        existing = self._existing(model, column, wanted)
        new = [r for r in rows if r[key] not in existing]
        for start in range(0, len(new), CHUNK):
            self.s.execute(model.__table__.insert(), new[start:start + CHUNK])
        self._count(table, "inserted", len(new))
        self._count(table, "existing", len(rows) - len(new))
        found = self._existing(model, column, wanted) if new else existing
        self.ids[table] = found
        return found

    def _existing(self, model: type, column, wanted: set[str]) -> dict[str, int]:
        stmt = select(column, model.id).where(column.is_not(None))
        if model is Asset:
            stmt = stmt.where(Asset.is_synthetic)
        return {k: v for k, v in self.s.execute(stmt) if k in wanted}

    def _ref(self, table: str, source_id: Any, parent: str, *, required: bool = True) -> tuple[int | None, str | None]:
        """Target id of a referenced record, or the reason the reference cannot be resolved."""
        source_id = _text(source_id)
        if source_id is None:
            return (None, f"no {parent} reference") if required else (None, None)
        found = self.ids[parent].get(source_id)
        return (found, None) if found is not None else (None, f"its {parent} record was not loaded")

    # ------------------------------------------------------------------------------------------------------- steps

    def run(self, *, force: bool) -> Result:
        s, result = self.s, self.result
        problems = validate_source(self.con)
        if problems:
            raise MaintenanceImportError("The source dataset is not usable: " + " ".join(problems))
        if not inspect(s.connection()).has_table(m.WorkOrder.__tablename__):
            raise MaintenanceImportError("The database is not up to date. Run 'python -m alembic upgrade head' first.")

        sha = file_sha256(self.path)
        result.source = {"file": self.path.name, "sha256": sha, "size": self.path.stat().st_size}
        earlier = s.scalar(select(ImportBatch).where(
            ImportBatch.profile == MAINTENANCE_PROFILE, ImportBatch.fingerprint == sha,
            ImportBatch.status == ImportStatus.COMPLETED).order_by(ImportBatch.id))
        if earlier is not None and not force:
            raise RepeatImportError(
                f"This dataset was already loaded (import batch {earlier.id}). Nothing was changed. "
                "Use --force to repeat the load; it will not create duplicates.")

        code = str(self.con.execute("select operator_id from operator_master").fetchone()[0] or "").strip().upper()
        self.operator = s.scalar(select(Operator).where(Operator.code == code))
        if self.operator is None:
            raise MaintenanceImportError(
                "The dataset's operator is not in the inventory. Import the operator's site inventory first.")
        self.batch = ImportBatch(operator=self.operator, profile=MAINTENANCE_PROFILE, fingerprint=sha,
                                 source_files=[result.source])
        s.add(self.batch)
        s.flush()
        result.batch_id = self.batch.id
        self.types = {t.code: t.id for t in s.scalars(select(EquipmentType))}

        self._sites()
        self._people()
        self._checklists()
        self._policies()
        self._assets()
        self._schedules()
        self._work_orders()
        self._runs()
        self._results()
        self._defects()
        self._simple_children()
        self._reports()
        self._manual_entries()
        self._not_loaded()

        counts = result.counts
        self.batch.counts = {"tables": counts, "rejected_by_reason": result.reject_reasons, "sites": result.site_match}
        self.batch.message = (
            f"Maintenance dataset: {sum(c['inserted'] for c in counts.values())} records added, "
            f"{sum(c['existing'] for c in counts.values())} already present, {len(result.rejects)} rejected.")
        self.batch.status, self.batch.finished_at = ImportStatus.COMPLETED, dt.datetime.now(dt.timezone.utc)
        s.flush()
        log.info("Maintenance import batch %s: %s", self.batch.id, self.batch.message)
        return result

    def _base(self, row: sqlite3.Row, id_column: str) -> dict[str, Any]:
        return {"source_id": str(row[id_column]).strip(), "is_synthetic": bool(_get(row, "synthetic")),
                "batch_id": self.batch.id}

    def _sites(self) -> None:
        """Match source sites to stored sites on the Site ID. Nothing is written to sites."""
        stored = {key: (site_id, name) for key, site_id, name in self.s.execute(
            select(Site.site_key, Site.id, Site.name).where(Site.operator_id == self.operator.id))}
        by_key: dict[str, list[sqlite3.Row]] = defaultdict(list)
        for row in _rows(self.con, "site_master"):
            self._count("site_master", "source")
            by_key[site_key(row["site_id"])].append(row)
        sites: dict[str, int] = {}
        match = Counter()
        for key, rows in by_key.items():
            for row in rows:
                if len(rows) > 1:
                    match["ambiguous"] += 1
                    self._reject("site_master", row["site_id"], "several source sites share this Site ID")
                elif key not in stored:
                    match["unmatched"] += 1
                    self._reject("site_master", row["site_id"], "no site with this Site ID is in the inventory")
                else:
                    match["matched"] += 1
                    sites[str(row["site_id"]).strip()] = stored[key][0]
                    self._count("site_master", "existing")
                    same = "".join(str(row["site_name"] or "").split()).casefold() == "".join(str(stored[key][1] or "").split()).casefold()
                    match["name_agrees" if same else "name_differs"] += 1
        self.ids["site"] = sites
        self.result.site_match = {k: match.get(k, 0) for k in ("matched", "unmatched", "ambiguous", "name_agrees", "name_differs")}
        if match["name_differs"]:
            self.result.notes.append(f"{match['name_differs']} matched site(s) carry a different name in the dataset. "
                                     "Stored site details were kept.")
        if "site_technology_mapping" in self._tables():
            source = {(sites.get(str(a).strip()), str(b).strip().upper()) for a, b in self.con.execute(
                "select site_id, technology from site_technology_mapping")}
            target = set(self.s.execute(select(SiteTechnology.site_id, SiteTechnology.technology).join(Site).where(
                Site.operator_id == self.operator.id)).tuples())
            if source != target:
                self.result.notes.append(f"Site technologies differ from the stored ones in {len(source ^ target)} "
                                         "pair(s). Stored technologies were kept.")

    def _tables(self) -> set[str]:
        return {r[0] for r in self.con.execute("select name from sqlite_master where type = 'table'")}

    def _people(self) -> None:
        rows = []
        for row in _rows(self.con, "technician_master"):
            self._count("technician_master", "source")
            rows.append({**self._base(row, "technician_id"), "operator_id": self.operator.id, "name": _text(row["name"]) or "",
                         "region_name": _text(_get(row, "region")), "authorisation_status": _text(_get(row, "authorisation_status"))})
        self._store("technician_master", m.Technician, rows)
        rows = []
        for row in _rows(self.con, "manager_master"):
            self._count("manager_master", "source")
            rows.append({**self._base(row, "manager_id"), "operator_id": self.operator.id, "name": _text(row["name"]) or "",
                         "approval_role": _text(_get(row, "approval_role"))})
        self._store("manager_master", m.Manager, rows)

    def _checklists(self) -> None:
        templates: dict[str, dict[str, Any]] = {}
        library = list(_rows(self.con, "checklist_library"))
        for row in library:
            equipment = str(row["equipment_id"]).strip()
            templates.setdefault(equipment, {
                "source_id": equipment, "is_synthetic": False, "batch_id": self.batch.id,
                "equipment_type_id": self.types.get(EQUIPMENT_TYPES.get(equipment, "")),
                "equipment_name": _text(row["equipment_name"]) or equipment,
                "category": _text(_get(row, "infrastructure_category")), "sub_category": _text(_get(row, "sub_category")),
                "routine_frequency": _text(_get(row, "routine_pv_frequency")),
                "detailed_frequency": _text(_get(row, "detailed_inspection_frequency")),
                "frequency_basis": _text(_get(row, "frequency_basis")), "is_active": True,
            })
        self._count("checklist_library (templates)", "source", len(templates))
        template_ids = self._store("checklist_library (templates)", m.ChecklistTemplate, list(templates.values()))
        self.ids["template"] = template_ids
        position: Counter = Counter()
        rows = []
        for row in library:
            self._count("checklist_library", "source")
            equipment = str(row["equipment_id"]).strip()
            position[equipment] += 1
            rows.append({
                "source_id": str(row["checklist_id"]).strip(), "is_synthetic": False, "batch_id": self.batch.id,
                "template_id": template_ids[equipment], "position": position[equipment],
                "parameter": _text(row["verification_parameter"]) or "", "method": _text(_get(row, "verification_method")),
                "acceptance_criteria": _text(_get(row, "acceptance_criteria")),
                "evidence_required": _text(_get(row, "evidence_required")), "risk_severity": _text(_get(row, "risk_severity")),
                "corrective_action": _text(_get(row, "recommended_corrective_action")),
                "reference_ids": _text(_get(row, "reference_ids")), "applicability": _text(_get(row, "applicability")),
                "safety_note": _text(_get(row, "safety_note")),
            })
        self._store("checklist_library", m.ChecklistItem, rows)

    def _policies(self) -> None:
        criticality = {}
        if "equipment_type_master" in self._tables():
            criticality = {str(r["equipment_id"]).strip(): _text(_get(r, "criticality")) for r in _rows(self.con, "equipment_type_master")}
        rows = []
        for row in _rows(self.con, "maintenance_policies"):
            self._count("maintenance_policies", "source")
            equipment = str(row["equipment_type_id"]).strip()
            rows.append({
                **self._base(row, "policy_id"), "operator_id": self.operator.id,
                "template_id": self.ids["template"].get(equipment),
                "equipment_type_id": self.types.get(EQUIPMENT_TYPES.get(equipment, "")),
                "equipment_name": _text(row["equipment_name"]) or equipment,
                "routine_frequency": _text(_get(row, "routine_frequency")), "detailed_frequency": _text(_get(row, "detailed_frequency")),
                "basis": _text(_get(row, "basis")), "criticality": criticality.get(equipment),
                "override_rule": _text(_get(row, "override_rule")), "status": _text(row["policy_status"]) or "UNKNOWN",
            })
        self._store("maintenance_policies", m.MaintenancePolicy, rows)
        if "frequency_reference" in self._tables():
            rows = []
            for row in _rows(self.con, "frequency_reference"):
                self._count("frequency_reference", "source")
                values = [row[k] for k in row.keys() if k != "_row"]
                equipment = _text(values[0]) or ""
                rows.append({
                    "source_id": "FREQ-" + hashlib.sha256(equipment.encode("utf-8")).hexdigest()[:16], "is_synthetic": False,
                    "batch_id": self.batch.id, "equipment": equipment, "reference_interval": _text(values[1]),
                    "baseline": _text(values[2]), "basis": _text(values[3]), "reference_ids": _text(values[4]),
                })
            self._store("frequency_reference", m.FrequencyReference, rows)

    def _assets(self) -> None:
        table = "equipment_asset_register"
        codes_in_use = {(site_id, code) for site_id, code in self.s.execute(
            select(Asset.site_id, Asset.asset_code).where(Asset.is_synthetic.is_(False)))}
        stored = {code: site_id for code, site_id in self.s.execute(
            select(Asset.asset_code, Asset.site_id).where(Asset.is_synthetic))}
        rows = []
        for row in _rows(self.con, table):
            self._count(table, "source")
            code = str(row["asset_id"]).strip()
            site_id = self.ids["site"].get(str(row["site_id"]).strip())
            equipment = str(row["equipment_type_id"] or "").strip()
            type_id = self.types.get(EQUIPMENT_TYPES.get(equipment, ""))
            if not row["synthetic"]:
                # A record presented as real equipment cannot be matched to stored equipment without a person.
                self._reject(table, code, "not flagged synthetic: matching it to stored equipment needs a decision")
            elif site_id is None:
                self._reject(table, code, "its site was not matched")
            elif type_id is None:
                self._reject(table, code, "no KNOT equipment type corresponds to its equipment id")
            elif (site_id, code) in codes_in_use:
                self._reject(table, code, "an actual asset of the site already uses this asset code")
            elif stored.get(code, site_id) != site_id:
                self._reject(table, code, "already loaded under a different site")
            else:
                demo = {k: row[k] for k in row.keys() if k not in ("_row", "site_id", "operator_id") and row[k] is not None}
                rows.append({
                    "asset_code": code, "site_id": site_id, "equipment_type_id": type_id, "specs": {},
                    "is_synthetic": True, "is_verified": False, "source_file": self.path.name,
                    "source_sheet": table, "source_row": row["_row"],
                    "notes": "Synthetic demonstration asset. Not physically verified; not a record of installed equipment.",
                    "source_values": {"provenance": "synthetic demonstration dataset; illustrative values", **demo},
                })
        self._store(table, Asset, rows, key="asset_code")
        self.asset_site = {asset_id: site_id for asset_id, site_id in self.s.execute(
            select(Asset.id, Asset.site_id).where(Asset.is_synthetic))}
        if "asset_specifications" in self._tables():
            total, filled = self.con.execute(
                "select count(*), sum(specification_value is not null and trim(specification_value) <> '') "
                "from asset_specifications").fetchone()
            self._count("asset_specifications", "source", total)
            self._count("asset_specifications", "skipped", total)
            self.result.notes.append(
                f"asset_specifications: {total - (filled or 0)} row(s) hold no value and {filled or 0} hold an illustrative "
                "value. None is loaded: specifications of synthetic assets are not stated as facts.")

    def _site_and_asset(self, table: str, row: sqlite3.Row, id_column: str, *, asset_required: bool = True
                        ) -> tuple[int, int | None] | None:
        """The stored site and asset of a record, or None after rejecting it."""
        site_id = self.ids["site"].get(str(row["site_id"]).strip())
        if site_id is None:
            self._reject(table, row[id_column], "its site was not matched")
            return None
        asset_id, why = self._ref(table, _get(row, "asset_id"), "equipment_asset_register", required=asset_required)
        if why:
            self._reject(table, row[id_column], why)
            return None
        if asset_id is not None and self.asset_site.get(asset_id) != site_id:
            self._reject(table, row[id_column], "its asset belongs to a different site")
            return None
        return site_id, asset_id

    def _each(self, table: str, id_column: str, build: Callable[[sqlite3.Row], dict[str, Any] | None], model: type) -> None:
        rows = []
        for row in _rows(self.con, table):
            self._count(table, "source")
            try:
                item = build(row)
            except ValueError:
                self._reject(table, row[id_column], "a date in the record is not readable")
                continue
            if item is not None:
                rows.append({**self._base(row, id_column), **item})
        self._store(table, model, rows)

    def _schedules(self) -> None:
        def build(row):
            place = self._site_and_asset("maintenance_schedule", row, "schedule_id")
            return place and {"site_id": place[0], "asset_id": place[1], "due_date": _date(row["due_date"]),
                              "maintenance_type": _text(_get(row, "maintenance_type")),
                              "status": _text(row["schedule_status"]) or "UNKNOWN"}
        self._each("maintenance_schedule", "schedule_id", build, m.MaintenanceSchedule)

    def _work_orders(self) -> None:
        table = "work_orders"

        def build(row):
            place = self._site_and_asset(table, row, "work_order_id")
            if not place:
                return None
            schedule, why = self._ref(table, row["schedule_id"], "maintenance_schedule", required=False)
            technician, why2 = self._ref(table, _get(row, "assigned_technician_id"), "technician_master", required=False)
            if why or why2:
                self._reject(table, row["work_order_id"], why or why2)
                return None
            return {"site_id": place[0], "asset_id": place[1], "schedule_id": schedule, "technician_id": technician,
                    "work_type": _text(_get(row, "work_type")), "priority": _text(_get(row, "priority")),
                    "planned_date": _date(_get(row, "planned_date")), "status": _text(row["status"]) or "UNKNOWN"}
        self._each(table, "work_order_id", build, m.WorkOrder)

    def _runs(self) -> None:
        table = "inspection_runs"

        def build(row):
            place = self._site_and_asset(table, row, "inspection_run_id")
            if not place:
                return None
            order, why = self._ref(table, row["work_order_id"], "work_orders")
            technician, why2 = self._ref(table, _get(row, "technician_id"), "technician_master", required=False)
            if why or why2:
                self._reject(table, row["inspection_run_id"], why or why2)
                return None
            return {"site_id": place[0], "asset_id": place[1], "work_order_id": order, "technician_id": technician,
                    "started_at": _datetime(_get(row, "started_at")), "completed_at": _datetime(_get(row, "completed_at")),
                    "status": _text(row["status"]) or "UNKNOWN", "comments": _text(_get(row, "comments"))}
        self._each(table, "inspection_run_id", build, m.InspectionRun)

    def _results(self) -> None:
        table = "inspection_results"

        def build(row):
            run, why = self._ref(table, row["inspection_run_id"], "inspection_runs")
            item, why2 = self._ref(table, row["checklist_id"], "checklist_library")
            if why or why2:
                self._reject(table, row["inspection_result_id"], why or why2)
                return None
            return {"run_id": run, "checklist_item_id": item, "parameter": _text(_get(row, "parameter")),
                    "result": _text(row["result"]), "measured_value": _text(_get(row, "measured_value")),
                    "comments": _text(_get(row, "comments"))}
        self._each(table, "inspection_result_id", build, m.InspectionResult)

    def _defects(self) -> None:
        table = "defect_register"

        def build(row):
            place = self._site_and_asset(table, row, "defect_id", asset_required=False)
            if not place:
                return None
            run, why = self._ref(table, row["inspection_run_id"], "inspection_runs", required=False)
            if why:
                self._reject(table, row["defect_id"], why)
                return None
            return {"site_id": place[0], "asset_id": place[1], "run_id": run, "severity": _text(_get(row, "severity")),
                    "description": _text(_get(row, "description")), "recommended_action": _text(_get(row, "recommended_action")),
                    "status": _text(row["status"]) or "UNKNOWN"}
        self._each(table, "defect_id", build, m.Defect)

    def _simple_children(self) -> None:
        def action(row):
            defect, why = self._ref("corrective_actions", row["defect_id"], "defect_register")
            technician, why2 = self._ref("corrective_actions", _get(row, "owner_technician_id"), "technician_master", required=False)
            if why or why2:
                self._reject("corrective_actions", row["corrective_action_id"], why or why2)
                return None
            return {"defect_id": defect, "technician_id": technician, "target_date": _date(_get(row, "target_date")),
                    "status": _text(row["status"]) or "UNKNOWN"}
        self._each("corrective_actions", "corrective_action_id", action, m.CorrectiveAction)

        def evidence(row):
            run, why = self._ref("evidence_register", row["inspection_run_id"], "inspection_runs")
            if why:
                self._reject("evidence_register", row["evidence_id"], why)
                return None
            kind, reference = _text(row["evidence_type"]), _text(_get(row, "file_reference"))
            # No file, or a type that says so: this stands for evidence that does not exist.
            return {"run_id": run, "evidence_type": kind, "file_reference": reference,
                    "is_placeholder": reference is None or "PLACEHOLDER" in (kind or "").upper()}
        self._each("evidence_register", "evidence_id", evidence, m.EvidenceRecord)

        def approval(row):
            run, why = self._ref("approval_history", row["inspection_run_id"], "inspection_runs")
            manager, why2 = self._ref("approval_history", row["manager_id"], "manager_master", required=False)
            if why or why2:
                self._reject("approval_history", row["approval_id"], why or why2)
                return None
            return {"run_id": run, "manager_id": manager, "decision": _text(row["decision"]) or "UNKNOWN"}
        self._each("approval_history", "approval_id", approval, m.ManagerApproval)

    def _reports(self) -> None:
        table = "maintenance_reports"

        def build(row):
            place = self._site_and_asset(table, row, "maintenance_report_id", asset_required=False)
            if not place:
                return None
            order, why = self._ref(table, row["work_order_id"], "work_orders", required=False)
            run, why2 = self._ref(table, row["inspection_run_id"], "inspection_runs", required=False)
            if why or why2:
                self._reject(table, row["maintenance_report_id"], why or why2)
                return None
            return {"site_id": place[0], "asset_id": place[1], "work_order_id": order, "run_id": run,
                    "generated_on": _date(_get(row, "generated_date")), "summary": _text(_get(row, "summary")),
                    "status": _text(row["report_status"]) or "UNKNOWN"}
        self._each(table, "maintenance_report_id", build, m.MaintenanceReport)

    def _manual_entries(self) -> None:
        table = "manual_maintenance_entries"

        def build(row):
            place = self._site_and_asset(table, row, "manual_entry_id", asset_required=False)
            if not place:
                return None
            entered_by = _text(_get(row, "entered_by"))
            return {"site_id": place[0], "asset_id": place[1], "entered_by": entered_by,
                    "technician_id": self.ids["technician_master"].get(entered_by or ""),
                    "entry_date": _date(_get(row, "entry_date")), "activity": _text(_get(row, "activity")),
                    "details": _text(_get(row, "details")), "status": _text(row["review_status"]) or "UNKNOWN"}
        self._each(table, "manual_entry_id", build, m.ManualMaintenanceEntry)

    def _not_loaded(self) -> None:
        tables = self._tables()
        for table, reason in NOT_LOADED.items():
            if table in tables:
                n = self.con.execute(f'select count(*) from "{table}"').fetchone()[0]
                self._count(table, "source", n)
                self._count(table, "skipped", n)
                self.result.notes.append(f"{table}: {n} row(s) not loaded ({reason}).")
        unknown = sorted(tables - set(REQUIRED) - set(NOT_LOADED) - {"asset_specifications", "frequency_reference"})
        for table in unknown:
            n = self.con.execute(f'select count(*) from "{table}"').fetchone()[0]
            self._count(table, "source", n)
            self._count(table, "skipped", n)
            self.result.notes.append(f"{table}: {n} row(s) not loaded (the loader does not know this table).")


# ------------------------------------------------------------------------------------------------------- validation

ENTITIES: dict[str, Any] = {
    "Sites": Site, "Regions": Region, "Site technologies": SiteTechnology, "Equipment assets": Asset,
    "Checklist templates": m.ChecklistTemplate, "Checklist parameters": m.ChecklistItem,
    "Maintenance policies": m.MaintenancePolicy, "Maintenance schedules": m.MaintenanceSchedule,
    "Work orders": m.WorkOrder, "Inspection runs": m.InspectionRun, "Inspection results": m.InspectionResult,
    "Defects": m.Defect, "Corrective actions": m.CorrectiveAction, "Evidence records": m.EvidenceRecord,
    "Manager approvals": m.ManagerApproval, "Maintenance reports": m.MaintenanceReport,
    "Manual maintenance entries": m.ManualMaintenanceEntry, "Technicians": m.Technician, "Managers": m.Manager,
    "Frequency references": m.FrequencyReference,
}


def entity_counts(session: Session) -> dict[str, dict[str, int]]:
    """Rows per entity, split into actual and synthetic where the table has the flag. Counted from the tables."""
    present = set(inspect(session.connection()).get_table_names())
    found = {}
    for name, model in ENTITIES.items():
        table = model.__table__
        if table.name not in present:
            found[name] = {"total": 0, "actual": 0, "synthetic": 0}
            continue
        total = session.scalar(select(func.count()).select_from(table)) or 0
        columns = {c["name"] for c in inspect(session.connection()).get_columns(table.name)}
        synthetic = session.scalar(text(f'select count(*) from "{table.name}" where is_synthetic')) or 0 \
            if "is_synthetic" in columns else 0
        found[name] = {"total": total, "actual": total - synthetic, "synthetic": synthetic}
    return found


def inventory_checksum(session: Session) -> dict[str, str]:
    """A checksum of every stored row of the inventory tables (actual assets only), to prove a load left them alone."""
    bind = session.get_bind()
    sums = {}
    for table in ("operators", "regions", "sites", "site_technologies", "assets", "asset_technologies",
                  "equipment_types", "equipment_type_attributes", "infrastructure_categories", "import_issues"):
        columns = [c["name"] for c in inspect(session.connection()).get_columns(table)]
        where = " where not is_synthetic" if table == "assets" and "is_synthetic" in columns else ""
        chosen = ", ".join(f'"{c}"' for c in columns if c != "is_synthetic")
        digest = hashlib.sha256()
        for row in session.execute(text(f'select {chosen} from "{table}"{where} order by id')):
            digest.update(repr(tuple(row)).encode("utf-8"))
        sums[table] = digest.hexdigest()
    return sums


def validate_database(session: Session) -> dict[str, Any]:
    """Integrity of the stored maintenance data: engine checks, orphans, duplicates and synthetic segregation."""
    s = session
    scalar = lambda sql: s.scalar(text(sql)) or 0  # noqa: E731
    checks: dict[str, Any] = {}
    if s.get_bind().dialect.name == "sqlite":
        checks["integrity_check"] = s.scalar(text("pragma integrity_check"))
        checks["foreign_key_violations"] = len(s.execute(text("pragma foreign_key_check")).all())
    orphans = {}
    for model in (Asset, *m.MAINTENANCE_TABLES):
        table = model.__table__
        for fk in table.foreign_keys:
            child, parent, key = fk.parent.name, fk.column.table.name, fk.column.name
            n = scalar(f'select count(*) from "{table.name}" c where c."{child}" is not null and not exists '
                       f'(select 1 from "{parent}" p where p."{key}" = c."{child}")')
            if n:
                orphans[f"{table.name}.{child}"] = n
    checks["orphan_records"] = sum(orphans.values())
    checks["orphans_by_reference"] = orphans
    duplicates = {}
    for model in m.MAINTENANCE_TABLES:
        n = scalar(f'select count(*) from (select source_id from "{model.__tablename__}" where source_id is not null '
                   "group by source_id having count(*) > 1)")
        if n:
            duplicates[model.__tablename__] = n
    n = scalar("select count(*) from (select site_id, asset_code from assets group by site_id, asset_code having count(*) > 1)")
    if n:
        duplicates["assets"] = n
    n = scalar("select count(*) from (select operator_id, site_key from sites group by operator_id, site_key having count(*) > 1)")
    if n:
        duplicates["sites"] = n
    checks["duplicate_records"] = sum(duplicates.values())
    checks["duplicates_by_table"] = duplicates
    # Demonstration history must hang on demonstration assets only, and stay on its own site.
    on_actual, site_differs = {}, {}
    for model in (m.MaintenanceSchedule, m.WorkOrder, m.InspectionRun, m.Defect, m.MaintenanceReport, m.ManualMaintenanceEntry):
        name = model.__tablename__
        on_actual[name] = scalar(f'select count(*) from "{name}" r join assets a on a.id = r.asset_id '
                                 "where r.is_synthetic and not a.is_synthetic")
        site_differs[name] = scalar(f'select count(*) from "{name}" r join assets a on a.id = r.asset_id where a.site_id <> r.site_id')
    checks["synthetic_records_on_actual_assets"] = sum(on_actual.values())
    checks["records_whose_asset_is_at_another_site"] = sum(site_differs.values())
    checks["work_orders_off_their_schedule"] = scalar(
        "select count(*) from work_orders w join maintenance_schedules x on x.id = w.schedule_id "
        "where w.site_id <> x.site_id or w.asset_id is not x.asset_id")
    checks["inspection_runs_off_their_work_order"] = scalar(
        "select count(*) from inspection_runs r join work_orders w on w.id = r.work_order_id "
        "where r.site_id <> w.site_id or r.asset_id is not w.asset_id")
    checks["results_whose_checklist_is_for_other_equipment"] = scalar(
        "select count(*) from inspection_results x join inspection_runs r on r.id = x.run_id "
        "join assets a on a.id = r.asset_id join checklist_items i on i.id = x.checklist_item_id "
        "join checklist_templates t on t.id = i.template_id "
        "where t.equipment_type_id is not null and t.equipment_type_id <> a.equipment_type_id")
    checks["synthetic_assets_with_manufacturer_model_or_install_date"] = scalar(
        "select count(*) from assets where is_synthetic and (manufacturer is not null or model is not null "
        "or serial_number is not null or installed_on is not null or is_verified)")
    checks["synthetic_approvals_marked_approved"] = scalar(
        "select count(*) from manager_approvals where is_synthetic and upper(decision) in ('APPROVED', 'REJECTED')")
    checks["synthetic_evidence_with_a_file"] = scalar(
        "select count(*) from evidence_records where is_synthetic and (file_reference is not null or not is_placeholder)")
    return checks


# ----------------------------------------------------------------------------------------------------------- report

def write_report(result: Result, before: dict, after: dict, checks: dict, folder: Path | None, *, trial: bool,
                 inventory_unchanged: bool | None = None) -> Path:
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    out = (folder or get_settings().report_dir) / f"maintenance_{'trial' if trial else f'batch_{result.batch_id:04d}'}_{stamp}"
    out.mkdir(parents=True, exist_ok=True)
    summary = {
        "trial_run": trial, "batch_id": None if trial else result.batch_id, "source": result.source,
        "site_match": result.site_match, "source_tables": result.counts, "rejected_by_reason": result.reject_reasons,
        "notes": result.notes, "entities_before": before, "entities_after": after, "validation": checks,
        "inventory_rows_unchanged": inventory_unchanged,
    }
    (out / "maintenance_import_summary.json").write_text(json.dumps(summary, indent=2, default=str), encoding="utf-8")
    with (out / "rejected_records.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["source_table", "source_id", "reason"])
        writer.writerows((r.table, r.source_id, r.reason) for r in result.rejects)
    lines = [f"# Maintenance dataset {'trial run' if trial else f'import batch {result.batch_id}'}", "",
             f"Source: {result.source.get('file')} (sha256 {result.source.get('sha256')})", "",
             "## Source tables", "", "| Source table | Source rows | Inserted | Already present | Skipped | Rejected |",
             "|---|---:|---:|---:|---:|---:|"]
    lines += [f"| {t} | {c['source']} | {c['inserted']} | {c['existing']} | {c['skipped']} | {c['rejected']} |"
              for t, c in result.counts.items()]
    lines += ["", "## Entities", "", "| Entity | Before | After | Actual | Synthetic |", "|---|---:|---:|---:|---:|"]
    lines += [f"| {name} | {before.get(name, {}).get('total', 0)} | {c['total']} | {c['actual']} | {c['synthetic']} |"
              for name, c in after.items()]
    lines += ["", "## Validation", ""] + [f"- {k}: {v}" for k, v in checks.items()]
    lines += [f"- inventory_rows_unchanged: {inventory_unchanged}", "", "## Notes", ""] + [f"- {n}" for n in result.notes]
    (out / "maintenance_import_summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out


# ------------------------------------------------------------------------------------------------------ command line

def main(argv: list[str] | None = None) -> int:
    from app.db import get_engine

    parser = argparse.ArgumentParser(prog="python -m app.maintenance.importer", description="Load a maintenance dataset.")
    parser.add_argument("--source", type=Path, default=get_settings().maintenance_source,
                        help="The dataset (a SQLite file). It is only read. Default: KNOT_MAINTENANCE_SOURCE.")
    parser.add_argument("--report-dir", type=Path, help="Folder for the reports (default: KNOT_REPORT_DIR).")
    parser.add_argument("--dry-run", action="store_true", help="Write the reports but save nothing to the database.")
    parser.add_argument("--force", action="store_true", help="Repeat the load even if this file was loaded before.")
    args = parser.parse_args(argv)
    if args.source is None:
        parser.error("--source is required (or set KNOT_MAINTENANCE_SOURCE).")

    engine = get_engine()
    if not inspect(engine).has_table(m.WorkOrder.__tablename__):
        print("The database is not up to date. Run 'python -m alembic upgrade head' first.", file=sys.stderr)
        return 2
    with Session(engine) as session:
        try:
            before, checksum = entity_counts(session), inventory_checksum(session)
            result = run_import(session, args.source, force=args.force)
            after, checks = entity_counts(session), validate_database(session)
            unchanged = inventory_checksum(session) == checksum
            failed = [k for k in ("orphan_records", "duplicate_records", "foreign_key_violations",
                                  "synthetic_records_on_actual_assets") if checks.get(k)]
            if failed or not unchanged or checks.get("integrity_check", "ok") != "ok":
                raise MaintenanceImportError(
                    "Post-import validation failed (" + ", ".join(failed or ["inventory rows changed or integrity"]) + "). Nothing was saved.")
            folder = write_report(result, before, after, checks, args.report_dir, trial=args.dry_run, inventory_unchanged=unchanged)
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
                record_failure(session, args.source, exc)
                session.commit()
            if isinstance(exc, MaintenanceImportError):
                print(f"Import failed: {exc}", file=sys.stderr)
                return 1
            raise
    print("Trial run: nothing was saved." if args.dry_run else f"Import batch {result.batch_id} completed.")
    for table, c in result.counts.items():
        print(f"  {table}: source {c['source']}, inserted {c['inserted']}, already present {c['existing']}, "
              f"skipped {c['skipped']}, rejected {c['rejected']}")
    print(f"Inventory rows unchanged: {unchanged}")
    print(f"Reports: {folder}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
