"""Read-only REST endpoints of the Site & Infrastructure Explorer (``/api/inventory``).

Every figure comes from a database query. Lists are paged, filtered and searched on the server. Nothing here
writes to the database, and no endpoint serves the database file, a source workbook or an import report.
"""
from __future__ import annotations

import math
from collections import Counter
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy import func, inspect, or_, select
from sqlalchemy.orm import Session, selectinload

from app.core.errors import AppError
from app.db import get_db
from app.inventory.models import (
    Asset, AssetCondition, AssetStatus, CoordinateStatus, EquipmentType, ImportBatch, ImportIssue,
    InfrastructureCategory, IssueSeverity, IssueStatus, Operator, Region, Site, SiteStatus, SiteTechnology,
    MAINTENANCE_PROFILE, technology_code,
)

router = APIRouter(prefix="/api/inventory", tags=["Network inventory"])

MAX_PAGE_SIZE = 100
RecordId = Annotated[int, Path(ge=1, le=2**31 - 1)]
Page = Annotated[int, Query(ge=1, le=100000)]
PageSize = Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)]
Text = Annotated[str, Query(max_length=120)]


class InventoryNotFoundError(AppError):
    status_code = 404
    code = "not_found"


class InventoryUnavailableError(AppError):
    status_code = 503
    code = "inventory_unavailable"


def inventory_db(db: Session = Depends(get_db)) -> Session:
    if not inspect(db.get_bind()).has_table("import_issues"):
        raise InventoryUnavailableError("The inventory database has not been set up. Run the database migrations first.")
    return db


Db = Annotated[Session, Depends(inventory_db)]


# ---------------------------------------------------------------------------------------------------------- helpers

def _operator_id(db: Session, code: str) -> int | None:
    if not code.strip():
        return None
    operator_id = db.scalar(select(Operator.id).where(Operator.code == code.strip().upper()))
    if operator_id is None:
        raise InventoryNotFoundError("Unknown operator.")
    return operator_id


def _count(db: Session, stmt) -> int:
    return db.scalar(select(func.count()).select_from(stmt.subquery())) or 0


def _pairs(db: Session, stmt) -> dict[Any, int]:
    return {getattr(key, "value", key): count for key, count in db.execute(stmt)}


def _paged(total: int, page: int, page_size: int) -> dict[str, int]:
    pages = max(1, math.ceil(total / page_size))
    return {"matching": total, "page": min(page, pages), "pages": pages, "page_size": page_size}


def _like(value: str) -> str:
    escaped = value.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _source(obj: Site | Asset | ImportIssue) -> dict[str, Any]:
    return {"file": obj.source_file, "sheet": obj.source_sheet, "row": obj.source_row}


def _verification(obj: Site | Asset) -> dict[str, Any]:
    return {"is_verified": obj.is_verified, "verified_at": obj.verified_at.isoformat() if obj.verified_at else None}


def _site_ref(site: Site | None) -> dict[str, Any] | None:
    return None if site is None else {"id": site.id, "site_id": site.site_code, "name": site.name}


ACTUAL = Asset.is_synthetic.is_(False)


def _sites(operator_id: int | None):
    return select(Site.id).where(Site.operator_id == operator_id) if operator_id else select(Site.id)


def _assets(operator_id: int | None):
    stmt = select(Asset.id).where(ACTUAL)  # generated demonstration assets are not inventory
    return stmt.join(Site).where(Site.operator_id == operator_id) if operator_id else stmt


def _issues(operator_id: int | None):
    stmt = select(ImportIssue.id)
    if operator_id:
        stmt = stmt.join(ImportBatch, ImportIssue.batch_id == ImportBatch.id).where(ImportBatch.operator_id == operator_id)
    return stmt


def _open_issue_counts(db: Session, operator_id: int | None, *where) -> dict[str, int]:
    ids = _issues(operator_id).where(ImportIssue.status == IssueStatus.OPEN, *where)
    found = _pairs(db, select(ImportIssue.severity, func.count()).where(ImportIssue.id.in_(ids)).group_by(ImportIssue.severity))
    return {"review": found.get("review", 0), "notice": found.get("notice", 0)}


def _assets_by_type(db: Session, operator_id: int | None, *where) -> dict[int, int]:
    return _pairs(db, select(Asset.equipment_type_id, func.count()).where(Asset.id.in_(_assets(operator_id)), *where)
                  .group_by(Asset.equipment_type_id))


def _reference(db: Session) -> tuple[list[InfrastructureCategory], list[EquipmentType]]:
    categories = list(db.scalars(select(InfrastructureCategory).order_by(InfrastructureCategory.sort_order)))
    types = list(db.scalars(select(EquipmentType).options(selectinload(EquipmentType.attributes))
                            .order_by(EquipmentType.sort_order)))
    return categories, types


def _coordinates(site: Site) -> dict[str, Any]:
    return {
        "latitude": site.latitude, "longitude": site.longitude,
        "status": site.coordinate_status.value if site.coordinate_status else None,
        "source_latitude": site.source_latitude, "source_longitude": site.source_longitude,
    }


# --------------------------------------------------------------------------------------------------------- overview

@router.get("/overview", summary="Network totals and distributions")
def overview(db: Db, operator: Text = "") -> dict[str, Any]:
    op = _operator_id(db, operator)
    site_ids, asset_ids = _sites(op), _assets(op)
    sites = _count(db, site_ids)
    assets = _count(db, asset_ids)
    with_equipment = db.scalar(select(func.count(func.distinct(Asset.site_id))).where(Asset.id.in_(asset_ids))) or 0
    verified_sites = _count(db, site_ids.where(Site.is_verified))
    verified_assets = _count(db, asset_ids.where(Asset.is_verified))
    technologies = _pairs(db, select(SiteTechnology.technology, func.count()).where(SiteTechnology.site_id.in_(site_ids))
                          .group_by(SiteTechnology.technology).order_by(SiteTechnology.technology))
    coordinates = _pairs(db, select(Site.coordinate_status, func.count()).where(Site.id.in_(site_ids)).group_by(Site.coordinate_status))
    by_type = _assets_by_type(db, op)
    categories, types = _reference(db)
    last = db.scalars(select(ImportBatch).where(ImportBatch.profile != MAINTENANCE_PROFILE, *([ImportBatch.operator_id == op] if op else []))
                      .order_by(ImportBatch.id.desc()).limit(1)).first()
    operators = db.scalars(select(Operator).order_by(Operator.name))
    return {
        "operators": [{"code": o.code, "name": o.name} for o in operators],
        "sites": {
            "total": sites, "with_equipment": with_equipment, "without_equipment": sites - with_equipment,
            "verified": verified_sites, "unverified": sites - verified_sites,
            "with_coordinates": _count(db, site_ids.where(Site.latitude.is_not(None))),
            "regions": _count(db, select(Region.id).where(*([Region.operator_id == op] if op else []))),
        },
        "assets": {"total": assets, "verified": verified_assets, "unverified": assets - verified_assets},
        "technologies": [{"technology": t, "sites": n} for t, n in technologies.items()],
        "categories": [
            {"code": c.code, "name": c.name, "assets": sum(by_type.get(t.id, 0) for t in types if t.category_id == c.id)}
            for c in categories],
        "equipment_types": [
            {"code": t.code, "name": t.name, "category": t.category.code, "assets": by_type.get(t.id, 0)} for t in types],
        "coordinates": {"original": coordinates.get("original", 0), "corrected": coordinates.get("corrected", 0),
                        "needs_confirmation": coordinates.get("needs_confirmation", 0), "none": coordinates.get(None, 0)},
        "issues": _open_issue_counts(db, op),
        "last_import": None if last is None else {
            "id": last.id, "status": last.status.value,
            "finished_at": last.finished_at.isoformat() if last.finished_at else None},
    }


@router.get("/options", summary="Values available for the site and issue filters")
def options(db: Db, operator: Text = "") -> dict[str, Any]:
    op = _operator_id(db, operator)
    site_ids = _sites(op)
    distinct = lambda column: [v for v in db.scalars(  # noqa: E731
        select(column).where(Site.id.in_(site_ids), column.is_not(None)).distinct().order_by(column))]
    categories, types = _reference(db)
    return {
        "regions": [r for r in db.scalars(select(Region.name).where(*([Region.operator_id == op] if op else []))
                                          .distinct().order_by(Region.name))],
        "technologies": [t for t in db.scalars(select(SiteTechnology.technology).where(SiteTechnology.site_id.in_(site_ids))
                                               .distinct().order_by(SiteTechnology.technology))],
        "site_types": distinct(Site.site_type),
        "structure_types": distinct(Site.structure_type),
        "coordinate_statuses": [s.value for s in CoordinateStatus],
        "categories": [{"code": c.code, "name": c.name} for c in categories],
        "equipment_types": [{"code": t.code, "name": t.name, "category": t.category.code} for t in types],
        "issue_codes": [
            {"code": code, "severity": severity.value, "category": category}
            for code, severity, category in db.execute(
                select(ImportIssue.code, ImportIssue.severity, ImportIssue.category)
                .where(ImportIssue.id.in_(_issues(op))).distinct().order_by(ImportIssue.code))],
    }


# ------------------------------------------------------------------------------------------------------------ sites

@router.get("/sites", summary="Search, filter and page through the sites")
def list_sites(
    db: Db, operator: Text = "", q: Text = "", region: Text = "", technology: Text = "", site_type: Text = "",
    structure_type: Text = "", has_equipment: bool | None = None, verified: bool | None = None,
    coordinate_status: Literal["", "original", "corrected", "needs_confirmation", "none"] = "",
    sort: Literal["site_id", "name", "region", "assets"] = "site_id", order: Literal["asc", "desc"] = "asc",
    page: Page = 1, page_size: PageSize = 25,
) -> dict[str, Any]:
    op = _operator_id(db, operator)
    asset_count = select(func.count(Asset.id)).where(Asset.site_id == Site.id, ACTUAL).correlate(Site).scalar_subquery()
    where = [Site.operator_id == op] if op else []
    total = _count(db, select(Site.id).where(*where))
    if q.strip():
        where.append(or_(Site.site_code.ilike(_like(q), escape="\\"), Site.name.ilike(_like(q), escape="\\")))
    if region.strip():
        where.append(Site.region_id.in_(select(Region.id).where(Region.name == region.strip())))
    if technology.strip():
        where.append(Site.id.in_(select(SiteTechnology.site_id).where(SiteTechnology.technology == technology_code(technology))))
    if site_type.strip():
        where.append(Site.site_type == site_type.strip())
    if structure_type.strip():
        where.append(Site.structure_type == structure_type.strip())
    if has_equipment is not None:
        where.append(asset_count > 0 if has_equipment else asset_count == 0)
    if verified is not None:
        where.append(Site.is_verified.is_(verified))
    if coordinate_status == "none":
        where.append(Site.coordinate_status.is_(None))
    elif coordinate_status:
        where.append(Site.coordinate_status == CoordinateStatus(coordinate_status))

    matching = _count(db, select(Site.id).where(*where))
    paging = _paged(matching, page, page_size)
    keys = {
        "site_id": [func.length(Site.site_key), Site.site_key],
        "name": [func.lower(Site.name)],
        "region": [select(Region.name).where(Region.id == Site.region_id).correlate(Site).scalar_subquery()],
        "assets": [asset_count],
    }[sort]
    ordering = [key.desc() if order == "desc" else key.asc() for key in keys] + [Site.id]
    rows = db.execute(
        select(Site, asset_count.label("asset_count")).where(*where).order_by(*ordering)
        .options(selectinload(Site.technologies), selectinload(Site.region))
        .limit(page_size).offset((paging["page"] - 1) * page_size)).all()
    return {
        "total": total, **paging,
        "items": [{
            "id": site.id, "site_id": site.site_code, "name": site.name,
            "region": site.region.name if site.region else None, "locality": site.locality,
            "site_type": site.site_type, "structure_type": site.structure_type,
            "technologies": site.technology_codes, "latitude": site.latitude, "longitude": site.longitude,
            "coordinate_status": site.coordinate_status.value if site.coordinate_status else None,
            "asset_count": count, "is_verified": site.is_verified,
        } for site, count in rows],
    }


def _site(db: Session, site_id: int) -> Site:
    site = db.get(Site, site_id)
    if site is None:
        raise InventoryNotFoundError("The site was not found.")
    return site


@router.get("/sites/{site_id}", summary="One site: details, technologies, coordinates, category summary, source and data quality")
def site_details(db: Db, site_id: RecordId) -> dict[str, Any]:
    site = _site(db, site_id)
    by_type = _pairs(db, select(Asset.equipment_type_id, func.count()).where(Asset.site_id == site.id, ACTUAL).group_by(Asset.equipment_type_id))
    categories, types = _reference(db)
    names = {t.code: t.name for t in types}
    attributes = dict(site.attributes or {})
    absent = attributes.pop("reported_absent", [])
    fields = {"name": site.name, "region": site.region_id, "locality": site.locality, "site_type": site.site_type,
              "structure_type": site.structure_type, "address": site.address, "coordinates": site.latitude}
    return {
        "id": site.id, "site_id": site.site_code, "name": site.name,
        "operator": {"code": site.operator.code, "name": site.operator.name},
        "region": site.region.name if site.region else None, "locality": site.locality, "address": site.address,
        "site_type": site.site_type, "structure_type": site.structure_type,
        "status": None if site.status is SiteStatus.UNKNOWN else site.status.value,
        "antenna_count": site.antenna_count,
        "technologies": site.technology_codes,
        "coordinates": _coordinates(site),
        "external_ids": site.external_ids or {},
        "attributes": attributes,
        "reported_absent": [{"code": code, "name": names.get(code, code)} for code in absent],
        "asset_count": sum(by_type.values()),
        "categories": [
            {"code": c.code, "name": c.name, "assets": sum(by_type.get(t.id, 0) for t in types if t.category_id == c.id)}
            for c in categories],
        "source": {**_source(site), "values": site.source_values or {}},
        "verification": _verification(site),
        "data_quality": {
            "missing_fields": [name for name, value in fields.items() if value in (None, "")],
            "open_issues": _open_issue_counts(db, None, ImportIssue.site_id == site.id),
        },
    }


def _asset_row(asset: Asset) -> dict[str, Any]:
    kind = asset.equipment_type
    return {
        "id": asset.id, "asset_code": asset.asset_code,
        "equipment_type": {"code": kind.code, "name": kind.name},
        "category": {"code": kind.category.code, "name": kind.category.name},
        "manufacturer": asset.manufacturer, "model": asset.model, "serial_number": asset.serial_number,
        "installed_on": asset.installed_on.isoformat() if asset.installed_on else None,
        "status": None if asset.status is AssetStatus.UNKNOWN else asset.status.value,
        "condition": None if asset.condition is AssetCondition.UNKNOWN else asset.condition.value,
        "specifications_recorded": len(asset.specs or {}), "specifications_defined": len(kind.attributes),
        "is_verified": asset.is_verified,
    }


@router.get("/sites/{site_id}/assets", summary="A site's equipment, optionally for one infrastructure category")
def site_assets(db: Db, site_id: RecordId, category: Text = "", page: Page = 1, page_size: PageSize = 50) -> dict[str, Any]:
    site = _site(db, site_id)
    where = [Asset.site_id == site.id, ACTUAL]
    selected = None
    if category.strip():
        selected = db.scalar(select(InfrastructureCategory).where(InfrastructureCategory.code == category.strip().lower()))
        if selected is None:
            raise InventoryNotFoundError("Unknown infrastructure category.")
        where.append(Asset.equipment_type_id.in_(select(EquipmentType.id).where(EquipmentType.category_id == selected.id)))
    matching = _count(db, select(Asset.id).where(*where))
    paging = _paged(matching, page, page_size)
    assets = db.scalars(
        select(Asset).where(*where).join(EquipmentType).order_by(EquipmentType.sort_order, Asset.asset_code)
        .options(selectinload(Asset.equipment_type).selectinload(EquipmentType.attributes),
                 selectinload(Asset.equipment_type).selectinload(EquipmentType.category))
        .limit(page_size).offset((paging["page"] - 1) * page_size))
    return {
        "site": _site_ref(site),
        "category": None if selected is None else {"code": selected.code, "name": selected.name},
        **paging, "items": [_asset_row(a) for a in assets],
    }


# ----------------------------------------------------------------------------------------------------------- assets

@router.get("/assets/{asset_id}", summary="One equipment asset with the specifications its equipment type defines")
def asset_details(db: Db, asset_id: RecordId) -> dict[str, Any]:
    asset = db.get(Asset, asset_id)
    if asset is None or asset.is_synthetic:
        raise InventoryNotFoundError("The equipment asset was not found.")
    row = _asset_row(asset)
    specs = asset.specs or {}
    core = {"manufacturer": asset.manufacturer, "model": asset.model, "serial_number": asset.serial_number,
            "installed_on": asset.installed_on, "status": row["status"], "condition": row["condition"]}
    return {
        **row,
        "notes": asset.notes,
        "technologies": asset.technology_codes,
        "site": {**_site_ref(asset.site), "region": asset.site.region.name if asset.site.region else None},
        # Every attribute the equipment type defines, in order; value is null when the source does not state it.
        "specifications": [
            {"key": a.key, "label": a.label, "unit": a.unit, "data_type": a.data_type.value, "value": specs.get(a.key)}
            for a in asset.equipment_type.attributes],
        "missing_fields": [name for name, value in core.items() if value in (None, "")],
        "source": {**_source(asset), "values": asset.source_values or {}},
        "verification": _verification(asset),
    }


# ----------------------------------------------------------------------------------------------------- data quality

def _issue_row(issue: ImportIssue) -> dict[str, Any]:
    return {
        "id": issue.id, "severity": issue.severity.value, "status": issue.status.value, "category": issue.category,
        "code": issue.code, "subject": issue.subject, "message": issue.message, "site": _site_ref(issue.site),
        "source": _source(issue), "details": issue.details or {}, "resolution": issue.resolution,
    }


@router.get("/issues", summary="Import issues: rows held for a decision (review) or rules that were applied (notice)")
def list_issues(
    db: Db, operator: Text = "", severity: Literal["", "review", "notice"] = "",
    status: Literal["open", "resolved", "ignored", "all"] = "open", category: Text = "", code: Text = "",
    site_id: Annotated[int | None, Query(ge=1, le=2**31 - 1)] = None, q: Text = "",
    page: Page = 1, page_size: PageSize = 25,
) -> dict[str, Any]:
    op = _operator_id(db, operator)
    where = [ImportIssue.id.in_(_issues(op))] if op else []
    if status != "all":
        where.append(ImportIssue.status == IssueStatus(status))
    if site_id is not None:
        where.append(ImportIssue.site_id == site_id)
    scope = list(where)  # the counts below ignore the severity, code and text filters
    if severity:
        where.append(ImportIssue.severity == IssueSeverity(severity))
    codes = db.execute(select(ImportIssue.code, ImportIssue.category, func.count()).where(*where)
                       .group_by(ImportIssue.code, ImportIssue.category).order_by(func.count().desc(), ImportIssue.code)).all()
    if category.strip():
        where.append(ImportIssue.category == category.strip())
    if code.strip():
        where.append(ImportIssue.code == code.strip())
    if q.strip():
        where.append(or_(ImportIssue.subject.ilike(_like(q), escape="\\"), ImportIssue.message.ilike(_like(q), escape="\\")))
    matching = _count(db, select(ImportIssue.id).where(*where))
    paging = _paged(matching, page, page_size)
    by_severity = _pairs(db, select(ImportIssue.severity, func.count()).where(*scope).group_by(ImportIssue.severity))
    issues = db.scalars(
        select(ImportIssue).where(*where).options(selectinload(ImportIssue.site))
        .order_by(ImportIssue.category, ImportIssue.code, ImportIssue.source_file, ImportIssue.source_sheet,
                  ImportIssue.source_row, ImportIssue.id)
        .limit(page_size).offset((paging["page"] - 1) * page_size))
    return {
        "counts": {"review": by_severity.get("review", 0), "notice": by_severity.get("notice", 0)},
        "codes": [{"code": c, "category": cat, "count": n} for c, cat, n in codes],
        **paging, "items": [_issue_row(i) for i in issues],
    }


@router.get("/data-quality", summary="Completeness, verification, coordinates and source limitations")
def data_quality(db: Db, operator: Text = "") -> dict[str, Any]:
    op = _operator_id(db, operator)
    site_ids, asset_ids = _sites(op), _assets(op)
    sites, assets = _count(db, site_ids), _count(db, asset_ids)
    categories, types = _reference(db)
    totals = _assets_by_type(db, op)
    without = {
        "manufacturer": _assets_by_type(db, op, Asset.manufacturer.is_(None)),
        "model": _assets_by_type(db, op, Asset.model.is_(None)),
        "serial_number": _assets_by_type(db, op, Asset.serial_number.is_(None)),
        "installed_on": _assets_by_type(db, op, Asset.installed_on.is_(None)),
        "status": _assets_by_type(db, op, Asset.status == AssetStatus.UNKNOWN),
        "condition": _assets_by_type(db, op, Asset.condition == AssetCondition.UNKNOWN),
    }
    recorded: dict[int, Counter] = {}
    for type_id, specs in db.execute(select(Asset.equipment_type_id, Asset.specs).where(Asset.id.in_(asset_ids))):
        recorded.setdefault(type_id, Counter()).update((specs or {}).keys())
    coordinates = _pairs(db, select(Site.coordinate_status, func.count()).where(Site.id.in_(site_ids)).group_by(Site.coordinate_status))
    with_equipment = db.scalar(select(func.count(func.distinct(Asset.site_id))).where(Asset.id.in_(asset_ids))) or 0
    held = _pairs(db, select(ImportIssue.category, func.count()).where(
        ImportIssue.id.in_(_issues(op)), ImportIssue.status == IssueStatus.OPEN, ImportIssue.severity == IssueSeverity.REVIEW,
    ).group_by(ImportIssue.category))
    verified_sites, verified_assets = _count(db, site_ids.where(Site.is_verified)), _count(db, asset_ids.where(Asset.is_verified))
    return {
        "issues": _open_issue_counts(db, op),
        "unverified": {"sites": sites - verified_sites, "sites_total": sites,
                       "assets": assets - verified_assets, "assets_total": assets},
        "coordinates": {"original": coordinates.get("original", 0), "corrected": coordinates.get("corrected", 0),
                        "needs_confirmation": coordinates.get("needs_confirmation", 0), "none": coordinates.get(None, 0)},
        "equipment": [{
            "code": t.code, "name": t.name, "category": t.category.name, "assets": totals.get(t.id, 0),
            "missing": {name: counts.get(t.id, 0) for name, counts in without.items()},
            "specifications": [
                {"key": a.key, "label": a.label, "unit": a.unit, "recorded": recorded.get(t.id, Counter()).get(a.key, 0)}
                for a in t.attributes],
        } for t in types],
        "limitations": {
            "equipment_types_without_records": [t.name for t in types if not totals.get(t.id)],
            "sites_without_equipment": sites - with_equipment,
            "sites_without_usable_coordinates": _count(db, site_ids.where(Site.latitude.is_(None))),
            "sites_with_unknown_status": _count(db, site_ids.where(Site.status == SiteStatus.UNKNOWN)),
            "site_rows_held": held.get("site_reconciliation", 0),
            "equipment_rows_held": held.get("equipment_reconciliation", 0),
        },
    }
