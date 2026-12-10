"""Import summary, reconciliation report and exception report, written as files for review.

The files contain operator records. They are written to the configured report folder (``KNOT_REPORT_DIR``;
default ``backend/data/import_reports``, which Git ignores) and must not be committed.
"""
from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.inventory.models import (
    Asset, EquipmentType, ImportBatch, ImportIssue, InfrastructureCategory, IssueStatus, Region, Site, SiteTechnology,
)

RECONCILIATION = ("site_reconciliation", "equipment_reconciliation")
ISSUE_COLUMNS = ("issue_id", "category", "code", "severity", "status", "source_file", "source_sheet", "source_row",
                 "site_name_in_source", "linked_site_id", "message", "details")


def database_counts(session: Session, operator_id: int | None) -> dict[str, Any]:
    """What the database holds for the operator, counted from the tables themselves."""
    s = session
    of_operator = Site.operator_id == operator_id
    actual = Asset.is_synthetic.is_(False)  # generated demonstration assets are not inventory
    count = lambda stmt: s.scalar(stmt) or 0  # noqa: E731
    pairs = lambda stmt: {str(getattr(k, "value", k)): n for k, n in s.execute(stmt)}  # noqa: E731
    issues = select(ImportIssue.id).join(ImportBatch, ImportIssue.batch_id == ImportBatch.id).where(
        ImportBatch.operator_id == operator_id)
    open_issues = issues.where(ImportIssue.status == IssueStatus.OPEN).subquery()
    by = lambda column: pairs(  # noqa: E731
        select(column, func.count()).where(ImportIssue.id.in_(select(open_issues.c.id))).group_by(column).order_by(column))
    return {
        "sites": count(select(func.count()).select_from(Site).where(of_operator)),
        "regions": count(select(func.count()).select_from(Region).where(Region.operator_id == operator_id)),
        "site_technologies": count(select(func.count()).select_from(SiteTechnology).join(Site).where(of_operator)),
        "site_technologies_by_technology": pairs(
            select(SiteTechnology.technology, func.count()).join(Site).where(of_operator)
            .group_by(SiteTechnology.technology).order_by(SiteTechnology.technology)),
        "coordinates_by_status": pairs(
            select(func.coalesce(Site.coordinate_status, "none"), func.count()).where(of_operator)
            .group_by(Site.coordinate_status)),
        "sites_with_usable_coordinates": count(
            select(func.count()).select_from(Site).where(of_operator, Site.latitude.is_not(None))),
        "assets": count(select(func.count()).select_from(Asset).join(Site).where(of_operator, actual)),
        "assets_by_category": pairs(
            select(InfrastructureCategory.name, func.count()).select_from(Asset).join(Site).join(EquipmentType)
            .join(InfrastructureCategory).where(of_operator, actual).group_by(InfrastructureCategory.name)
            .order_by(InfrastructureCategory.name)),
        "assets_by_type": pairs(
            select(EquipmentType.name, func.count()).select_from(Asset).join(Site).join(EquipmentType)
            .where(of_operator, actual).group_by(EquipmentType.name).order_by(EquipmentType.name)),
        "sites_with_assets": count(select(func.count(func.distinct(Asset.site_id))).join(Site).where(of_operator, actual)),
        "import_batches": count(select(func.count()).select_from(ImportBatch).where(ImportBatch.operator_id == operator_id)),
        "import_batches_by_status": pairs(
            select(ImportBatch.status, func.count()).where(ImportBatch.operator_id == operator_id).group_by(ImportBatch.status)),
        "issues": count(select(func.count()).select_from(issues.subquery())),
        "open_issues": count(select(func.count()).select_from(open_issues)),
        "open_issues_by_severity": by(ImportIssue.severity),
        "open_issues_by_category": by(ImportIssue.category),
        "open_issues_by_code": by(ImportIssue.code),
    }


def _safe(value: Any) -> Any:
    """Text that a spreadsheet would run as a formula is written as plain text."""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


def _write_csv(path: Path, header: tuple[str, ...], rows: list[tuple]) -> None:
    with path.open("w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.writer(fh)
        writer.writerow(header)
        writer.writerows([_safe(v) for v in row] for row in rows)


def _issue_row(issue: ImportIssue) -> tuple:
    return (issue.id, issue.category, issue.code, issue.severity.value, issue.status.value, issue.source_file,
            issue.source_sheet, issue.source_row, issue.subject, issue.site.site_code if issue.site else None,
            issue.message, json.dumps(issue.details, ensure_ascii=False, sort_keys=True) if issue.details else "")


def _when(moment: Any) -> str:
    return moment.strftime("%Y-%m-%d %H:%M:%S") if moment else "-"


def _table(title: str, values: dict[str, Any]) -> list[str]:
    lines = [f"### {title}", "", "| Item | Count |", "| --- | ---: |"]
    lines += [f"| {key} | {value} |" for key, value in values.items()] or ["| (none) | 0 |"]
    return lines + [""]


def write_reports(session: Session, batch: ImportBatch, folder: Path | str | None = None, *, trial: bool = False) -> Path:
    """Write the reports of an import run and return the folder they are in."""
    stamp = (batch.finished_at or batch.started_at).strftime("%Y%m%d_%H%M%S") if (batch.finished_at or batch.started_at) else "run"
    out = Path(folder or get_settings().report_dir) / (f"trial_{stamp}" if trial else f"batch_{batch.id:04d}_{stamp}")
    out.mkdir(parents=True, exist_ok=True)
    session.flush()

    issues = list(session.scalars(
        select(ImportIssue).join(ImportBatch, ImportIssue.batch_id == ImportBatch.id)
        .where(ImportBatch.operator_id == batch.operator_id)
        .order_by(ImportIssue.category, ImportIssue.code, ImportIssue.source_file, ImportIssue.source_sheet,
                  ImportIssue.source_row)))
    _write_csv(out / "site_reconciliation.csv", ISSUE_COLUMNS,
               [_issue_row(i) for i in issues if i.category in RECONCILIATION])
    _write_csv(out / "data_quality_exceptions.csv", ISSUE_COLUMNS,
               [_issue_row(i) for i in issues if i.category not in RECONCILIATION])

    sites = session.scalars(select(Site).where(Site.operator_id == batch.operator_id).order_by(Site.site_key))
    _write_csv(out / "gps_validation.csv",
               ("site_id", "site_name", "source_file", "source_sheet", "source_row", "source_latitude",
                "source_longitude", "latitude_used", "longitude_used", "coordinate_status"),
               [(x.site_code, x.name, x.source_file, x.source_sheet, x.source_row, x.source_latitude, x.source_longitude,
                 x.latitude, x.longitude, x.coordinate_status.value if x.coordinate_status else None) for x in sites])

    totals = database_counts(session, batch.operator_id)
    run = batch.counts or {}
    lines = [
        f"# Inventory import {'trial run (nothing saved)' if trial else f'batch {batch.id}'}", "",
        f"- Profile: {batch.profile}",
        f"- Status: {batch.status.value}",
        f"- Started (UTC): {_when(batch.started_at)}", f"- Finished (UTC): {_when(batch.finished_at)}", "",
        "## Source files", "", "| File | SHA-256 | Bytes |", "| --- | --- | ---: |",
        *[f"| {f['file']} | {f['sha256']} | {f['size']} |" for f in batch.source_files], "",
        "## This run", "",
    ]
    for group, title in (("source_rows", "Source rows read"), ("sites", "Sites"), ("regions", "Regions"),
                         ("site_technologies", "Site technologies"), ("coordinates", "Coordinate validation"),
                         ("equipment_rows", "Equipment and generator rows"), ("assets", "Assets"),
                         ("assets_created_by_type", "Assets created, by equipment type code"),
                         ("issues", "Issues"), ("open_issues_by_code", "Open issues raised by this run, by code")):
        lines += _table(title, run.get(group, {}))
    lines += ["## Database totals after this run", ""]
    lines += _table("Records", {k: v for k, v in totals.items() if not isinstance(v, dict)})
    for key, title in (("site_technologies_by_technology", "Site technologies"), ("coordinates_by_status", "Coordinates"),
                       ("assets_by_category", "Assets by infrastructure category"), ("assets_by_type", "Assets by equipment type"),
                       ("import_batches_by_status", "Import batches"), ("open_issues_by_severity", "Open issues by severity"),
                       ("open_issues_by_category", "Open issues by category"), ("open_issues_by_code", "Open issues by code")):
        lines += _table(title, totals[key])
    lines += [
        "## Files in this folder", "",
        "- `site_reconciliation.csv`: site and equipment rows that were held, with their original values and candidates.",
        "- `data_quality_exceptions.csv`: coordinate corrections and values that were not applied as written.",
        "- `gps_validation.csv`: every loaded site with its source coordinates, the coordinates used and their status.",
        "", "These files contain operator records. Keep them out of Git.", "",
    ]
    (out / "import_summary.md").write_text("\n".join(lines), encoding="utf-8")
    (out / "import_summary.json").write_text(json.dumps({"run": run, "database": totals}, indent=2), encoding="utf-8")
    return out
