"""Read-only REST endpoints of the Site & Infrastructure Explorer (``/api/inventory``).

Every figure comes from a database query. Lists are paged, filtered and searched on the server. Nothing here
writes to the database, and no endpoint serves the database file, a source workbook or an import report.

Demonstration assets (``Asset.is_synthetic``) are generated records used to show maintenance workflows. They are
listed in the equipment register and under their site, always marked ``provenance: demonstration``, and they are
never counted: every total, distribution, map figure and data-quality figure is of source inventory records only.
"""
from __future__ import annotations

import math
from collections import Counter
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy import String, cast, func, inspect, or_, select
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

# How a record came to be in the database. Demonstration assets are generated, never verified equipment.
SOURCE_INVENTORY, DEMONSTRATION = "source_inventory", "demonstration"
DEMONSTRATION_LABEL = "Demonstration – Not Verified"


def asset_provenance(asset: Asset) -> str:
    return DEMONSTRATION if asset.is_synthetic else SOURCE_INVENTORY


def asset_reference(asset: Asset) -> str:
    """Identifier of the asset that is unique across the platform: operator, Site ID and the asset's code within
    its site. A demonstration asset's code is already unique and says what it is, so it stands on its own."""
    if asset.is_synthetic:
        return asset.asset_code
    return f"{asset.site.operator.code}-{asset.site.site_code}-{asset.asset_code}"

# Keys of Site.attributes that the repository can filter on. Compared without regard to case.
SITE_ATTRIBUTES = ("power_source", "maintenance_zone")


def _attribute(key: str):
    return func.lower(Site.attributes[key].as_string())


def _asset_count():
    """Number of actual assets of the site in the enclosing query (demonstration assets are never counted)."""
    return select(func.count(Asset.id)).where(Asset.site_id == Site.id, ACTUAL).correlate(Site).scalar_subquery()


def _record_count():
    """Number of equipment records of the site in the enclosing query, whatever their origin. A count of records, not
    of verified inventory: ``_asset_count`` stays the inventory figure."""
    return select(func.count(Asset.id)).where(Asset.site_id == Site.id).correlate(Site).scalar_subquery()


def _grouped(values) -> list[tuple[str | None, int]]:
    """Count text values without regard to case, labelled as most often written; most frequent first, blanks last."""
    spellings: dict[str | None, Counter] = {}
    for value in values:
        text = value.strip() if isinstance(value, str) else None
        spellings.setdefault(text.casefold() if text else None, Counter())[text or None] += 1
    rows = [(found.most_common(1)[0][0], sum(found.values())) for found in spellings.values()]
    return sorted(rows, key=lambda row: (row[0] is None, -row[1], row[0] or ""))


def site_filters(
    operator: Text = "", q: Text = "", region: Text = "", technology: Text = "", site_type: Text = "",
    structure_type: Text = "", power_source: Text = "", maintenance_zone: Text = "",
    has_equipment: bool | None = None, verified: bool | None = None,
    coordinate_status: Literal["", "original", "corrected", "needs_confirmation", "none"] = "",
) -> dict[str, Any]:
    """The filters of the site list, which the map shares."""
    return dict(locals())


SiteFilters = Annotated[dict, Depends(site_filters)]


def _site_where(f: dict[str, Any], operator_id: int | None) -> list:
    where = [Site.operator_id == operator_id] if operator_id else []
    if f["q"].strip():
        where.append(or_(Site.site_code.ilike(_like(f["q"]), escape="\\"), Site.name.ilike(_like(f["q"]), escape="\\")))
    if f["region"].strip():
        where.append(Site.region_id.in_(select(Region.id).where(Region.name == f["region"].strip())))
    if f["technology"].strip():
        where.append(Site.id.in_(select(SiteTechnology.site_id).where(SiteTechnology.technology == technology_code(f["technology"]))))
    if f["site_type"].strip():
        where.append(Site.site_type == f["site_type"].strip())
    if f["structure_type"].strip():
        where.append(Site.structure_type == f["structure_type"].strip())
    for key in SITE_ATTRIBUTES:
        if f[key].strip():
            where.append(_attribute(key) == f[key].strip().lower())
    if f["has_equipment"] is not None:
        where.append(_asset_count() > 0 if f["has_equipment"] else _asset_count() == 0)
    if f["verified"] is not None:
        where.append(Site.is_verified.is_(f["verified"]))
    if f["coordinate_status"] == "none":
        where.append(Site.coordinate_status.is_(None))
    elif f["coordinate_status"]:
        where.append(Site.coordinate_status == CoordinateStatus(f["coordinate_status"]))
    return where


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
    # Distributions of what is stored. Sites are few enough to group in memory; assets are grouped by the database.
    site_rows = db.execute(select(Site.region_id, Site.site_type, Site.antenna_count, Site.attributes).where(Site.id.in_(site_ids))).all()
    region_names = dict(db.execute(select(Region.id, Region.name)).all())
    region_sites = Counter(region_names.get(r.region_id) for r in site_rows)
    region_assets = Counter({region_names.get(region_id): n for region_id, n in db.execute(
        select(Site.region_id, func.count(Asset.id)).join(Asset, Asset.site_id == Site.id)
        .where(Asset.id.in_(asset_ids)).group_by(Site.region_id))})
    makes = _grouped(m for m, n in db.execute(
        select(Asset.manufacturer, func.count()).where(Asset.id.in_(asset_ids), Asset.manufacturer.is_not(None))
        .group_by(Asset.manufacturer)) for _ in range(n))
    sites_by_type = _pairs(db, select(Asset.equipment_type_id, func.count(func.distinct(Asset.site_id)))
                           .where(Asset.id.in_(asset_ids)).group_by(Asset.equipment_type_id))
    antennas = Counter(r.antenna_count for r in site_rows if r.antenna_count is not None)
    return {
        "operators": [{"code": o.code, "name": o.name} for o in operators],
        "regions": [{"region": name, "sites": n, "assets": region_assets.get(name, 0)}
                    for name, n in sorted(region_sites.items(), key=lambda row: (row[0] is None, -row[1], row[0] or ""))],
        "manufacturers": {"assets": sum(n for _, n in makes), "distinct": len(makes),
                          "items": [{"manufacturer": m, "assets": n} for m, n in makes]},
        "site_types": [{"site_type": v, "sites": n} for v, n in _grouped(r.site_type for r in site_rows)],
        "power_sources": [{"power_source": v, "sites": n}
                          for v, n in _grouped((r.attributes or {}).get("power_source") for r in site_rows)],
        "maintenance_zones": [{"maintenance_zone": v, "sites": n}
                              for v, n in _grouped((r.attributes or {}).get("maintenance_zone") for r in site_rows)],
        # Antennas as the source reports them per site. There are no antenna equipment records behind the figure.
        "antennas": {"reported": sum(k * n for k, n in antennas.items()), "sites_reporting": sum(antennas.values()),
                     "by_count": [{"antennas": k, "sites": n} for k, n in sorted(antennas.items())]},
        # Sites that hold at least one asset of the equipment type.
        "coverage": [{"code": t.code, "name": t.name, "category": t.category.code, "sites": sites_by_type.get(t.id, 0),
                      "assets": by_type.get(t.id, 0)} for t in types],
        "sites": {
            "total": sites, "with_equipment": with_equipment, "without_equipment": sites - with_equipment,
            "verified": verified_sites, "unverified": sites - verified_sites,
            "with_coordinates": _count(db, site_ids.where(Site.latitude.is_not(None))),
            "regions": _count(db, select(Region.id).where(*([Region.operator_id == op] if op else []))),
        },
        "assets": {"total": assets, "verified": verified_assets, "unverified": assets - verified_assets,
                   # Every equipment record held, whatever its origin; ``total`` stays the source inventory figure.
                   "records": _count(db, select(Asset.id).join(Site).where(Site.operator_id == op) if op else select(Asset.id))},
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
    attributes = [a or {} for a in db.scalars(select(Site.attributes).where(Site.id.in_(site_ids)))]
    return {
        "regions": [r for r in db.scalars(select(Region.name).where(*([Region.operator_id == op] if op else []))
                                          .distinct().order_by(Region.name))],
        "technologies": [t for t in db.scalars(select(SiteTechnology.technology).where(SiteTechnology.site_id.in_(site_ids))
                                               .distinct().order_by(SiteTechnology.technology))],
        "site_types": distinct(Site.site_type),
        "structure_types": distinct(Site.structure_type),
        "power_sources": [v for v, _ in _grouped(a.get("power_source") for a in attributes) if v],
        "maintenance_zones": sorted(v for v, _ in _grouped(a.get("maintenance_zone") for a in attributes) if v),
        "manufacturers": sorted((v for v, _ in _grouped(db.scalars(
            select(Asset.manufacturer).where(Asset.id.in_(_assets(op)), Asset.manufacturer.is_not(None)).distinct()))), key=str.casefold),
        "asset_statuses": [s.value for s in AssetStatus],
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

SITE_SORT = Literal["site_id", "name", "region", "locality", "site_type", "antennas", "assets"]


def _site_order(sort: str, order: str) -> list:
    keys = {
        "site_id": [func.length(Site.site_key), Site.site_key],
        "name": [func.lower(Site.name)],
        "region": [select(Region.name).where(Region.id == Site.region_id).correlate(Site).scalar_subquery()],
        "locality": [func.lower(Site.locality)],
        "site_type": [Site.site_type],
        "antennas": [Site.antenna_count],
        "assets": [_asset_count()],
    }[sort]
    return [key.desc() if order == "desc" else key.asc() for key in keys] + [Site.id]


@router.get("/sites", summary="Search, filter and page through the sites")
def list_sites(
    db: Db, f: SiteFilters, sort: SITE_SORT = "site_id", order: Literal["asc", "desc"] = "asc",
    page: Page = 1, page_size: PageSize = 25,
) -> dict[str, Any]:
    op = _operator_id(db, f["operator"])
    total = _count(db, _sites(op))
    where = _site_where(f, op)
    matching = _count(db, select(Site.id).where(*where))
    paging = _paged(matching, page, page_size)
    rows = db.execute(
        select(Site, _asset_count().label("asset_count"), _record_count().label("equipment_records")).where(*where).order_by(*_site_order(sort, order))
        .options(selectinload(Site.technologies), selectinload(Site.region))
        .limit(page_size).offset((paging["page"] - 1) * page_size)).all()
    return {
        "total": total, **paging,
        "items": [{
            "id": site.id, "site_id": site.site_code, "name": site.name,
            "region": site.region.name if site.region else None, "locality": site.locality,
            "site_type": site.site_type, "structure_type": site.structure_type,
            "technologies": site.technology_codes, "antenna_count": site.antenna_count,
            "power_source": (site.attributes or {}).get("power_source"),
            "maintenance_zone": (site.attributes or {}).get("maintenance_zone"),
            "latitude": site.latitude, "longitude": site.longitude,
            "coordinate_status": site.coordinate_status.value if site.coordinate_status else None,
            "asset_count": count, "equipment_records": records, "is_verified": site.is_verified,
        } for site, count, records in rows],
    }


@router.get("/map", summary="Position of every site that matches the site filters, for the network map")
def site_map(db: Db, f: SiteFilters) -> dict[str, Any]:
    """All matching sites in one response, as light points: a map cannot be paged. Sites without usable coordinates
    are counted, not placed. The asset count is of actual assets only."""
    op = _operator_id(db, f["operator"])
    where = _site_where(f, op)
    matching = _count(db, select(Site.id).where(*where))
    rows = db.execute(
        select(Site, _asset_count().label("asset_count"))
        .where(*where, Site.latitude.is_not(None), Site.longitude.is_not(None))
        .options(selectinload(Site.technologies), selectinload(Site.region)).order_by(Site.id)).all()
    return {
        "total": _count(db, _sites(op)), "matching": matching, "mapped": len(rows), "not_mapped": matching - len(rows),
        "points": [{
            "id": site.id, "site_id": site.site_code, "name": site.name,
            "region": site.region.name if site.region else None,
            "latitude": site.latitude, "longitude": site.longitude,
            "coordinate_status": site.coordinate_status.value if site.coordinate_status else None,
            "technologies": site.technology_codes, "asset_count": count,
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
    all_by_type = _pairs(db, select(Asset.equipment_type_id, func.count()).where(Asset.site_id == site.id).group_by(Asset.equipment_type_id))
    categories, types = _reference(db)
    names = {t.code: t.name for t in types}
    attributes = dict(site.attributes or {})
    absent = attributes.pop("reported_absent", [])
    ordered = list(db.scalars(select(Site.id).where(Site.operator_id == site.operator_id).order_by(*_site_order("site_id", "asc"))))
    at = ordered.index(site.id)
    neighbour = lambda i: _site_ref(db.get(Site, ordered[i])) if 0 <= i < len(ordered) else None  # noqa: E731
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
        "equipment_records": sum(all_by_type.values()),
        "record_categories": [
            {"code": c.code, "name": c.name, "records": sum(all_by_type.get(t.id, 0) for t in types if t.category_id == c.id)}
            for c in categories],
        "record_types": [{"code": t.code, "name": t.name, "records": all_by_type[t.id]} for t in types if all_by_type.get(t.id)],
        "demonstration_assets": _count(db, select(Asset.id).where(Asset.site_id == site.id, Asset.is_synthetic)),
        "categories": [
            {"code": c.code, "name": c.name, "assets": sum(by_type.get(t.id, 0) for t in types if t.category_id == c.id)}
            for c in categories],
        "equipment_types": [{"code": t.code, "name": t.name, "category": t.category.code, "assets": by_type[t.id]}
                            for t in types if by_type.get(t.id)],
        "position": {"index": at + 1, "of": len(ordered), "previous": neighbour(at - 1), "next": neighbour(at + 1)},
        "source": {**_source(site), "values": site.source_values or {}},
        "verification": _verification(site),
        "data_quality": {
            "missing_fields": [name for name, value in fields.items() if value in (None, "")],
            "open_issues": _open_issue_counts(db, None, ImportIssue.site_id == site.id),
        },
    }


RECORD_TYPE = Literal["", "source_inventory", "demonstration"]


def _record_type(record_type: str) -> list:
    return [Asset.is_synthetic.is_(record_type == DEMONSTRATION)] if record_type else []


def _installation_year(asset: Asset) -> int | None:
    """The year of installation: from the date when there is one, otherwise the year the source states on its own."""
    if asset.installed_on:
        return asset.installed_on.year
    year = (asset.specs or {}).get("installation_year")
    return year if isinstance(year, int) and not isinstance(year, bool) else None


def _asset_row(asset: Asset) -> dict[str, Any]:
    kind = asset.equipment_type
    return {
        "id": asset.id, "asset_code": asset.asset_code, "asset_ref": asset_reference(asset),
        "provenance": asset_provenance(asset),
        "equipment_type": {"code": kind.code, "name": kind.name},
        "category": {"code": kind.category.code, "name": kind.category.name},
        "manufacturer": asset.manufacturer, "model": asset.model, "serial_number": asset.serial_number,
        "installed_on": asset.installed_on.isoformat() if asset.installed_on else None,
        "installation_year": _installation_year(asset),
        "status": None if asset.status is AssetStatus.UNKNOWN else asset.status.value,
        "condition": None if asset.condition is AssetCondition.UNKNOWN else asset.condition.value,
        "specifications_recorded": len(asset.specs or {}), "specifications_defined": len(kind.attributes),
        "is_verified": asset.is_verified,
    }


@router.get("/sites/{site_id}/assets", summary="A site's equipment, optionally for one infrastructure category")
def site_assets(db: Db, site_id: RecordId, category: Text = "", record_type: RECORD_TYPE = "", page: Page = 1, page_size: PageSize = 50) -> dict[str, Any]:
    """Source inventory records first, then the site's demonstration assets; ``record_type`` keeps one kind."""
    site = _site(db, site_id)
    where = [Asset.site_id == site.id] + _record_type(record_type)
    selected = None
    if category.strip():
        selected = db.scalar(select(InfrastructureCategory).where(InfrastructureCategory.code == category.strip().lower()))
        if selected is None:
            raise InventoryNotFoundError("Unknown infrastructure category.")
        where.append(Asset.equipment_type_id.in_(select(EquipmentType.id).where(EquipmentType.category_id == selected.id)))
    matching = _count(db, select(Asset.id).where(*where))
    paging = _paged(matching, page, page_size)
    assets = db.scalars(
        select(Asset).where(*where).join(EquipmentType).order_by(Asset.is_synthetic, EquipmentType.sort_order, Asset.asset_code)
        .options(selectinload(Asset.equipment_type).selectinload(EquipmentType.attributes),
                 selectinload(Asset.equipment_type).selectinload(EquipmentType.category))
        .limit(page_size).offset((paging["page"] - 1) * page_size))
    return {
        "site": _site_ref(site),
        "category": None if selected is None else {"code": selected.code, "name": selected.name},
        "demonstration": _count(db, select(Asset.id).where(*where, Asset.is_synthetic)),
        **paging, "items": [_asset_row(a) for a in assets],
    }


# ----------------------------------------------------------------------------------------------------------- assets


@router.get("/assets", summary="Equipment register: search, filter and page through the assets of every site")
def list_assets(
    db: Db, operator: Text = "", q: Text = "", category: Text = "", equipment_type: Text = "", manufacturer: Text = "",
    region: Text = "", status: Literal["", "planned", "in_service", "standby", "faulty", "out_of_service", "decommissioned", "unknown"] = "",
    has_manufacturer: bool | None = None, has_specifications: bool | None = None, record_type: RECORD_TYPE = "",
    sort: Literal["site_id", "site_name", "region", "equipment_type", "manufacturer", "specifications"] = "site_id",
    order: Literal["asc", "desc"] = "asc", page: Page = 1, page_size: PageSize = 25,
) -> dict[str, Any]:
    """Source inventory records and demonstration assets in one register, each row saying which it is. ``total`` is
    the number of source inventory records; demonstration assets are counted apart in ``demonstration_total``."""
    op = _operator_id(db, operator)
    total = _count(db, _assets(op))
    demonstration = select(Asset.id).where(Asset.is_synthetic)
    demonstration_total = _count(db, demonstration.join(Site).where(Site.operator_id == op) if op else demonstration)
    recorded = cast(Asset.specs, String).not_in(("{}", "null"))
    where = _record_type(record_type) + ([Site.operator_id == op] if op else [])
    if q.strip():
        like = _like(q)
        where.append(or_(*(column.ilike(like, escape="\\") for column in (Site.site_code, Site.name, Asset.manufacturer, Asset.model, Asset.asset_code))))
    if category.strip():
        where.append(EquipmentType.category_id.in_(select(InfrastructureCategory.id).where(InfrastructureCategory.code == category.strip().lower())))
    if equipment_type.strip():
        where.append(EquipmentType.code == equipment_type.strip().lower())
    if manufacturer.strip():
        where.append(func.lower(Asset.manufacturer) == manufacturer.strip().lower())
    if region.strip():
        where.append(Site.region_id.in_(select(Region.id).where(Region.name == region.strip())))
    if status:
        where.append(Asset.status == AssetStatus(status))
    if has_manufacturer is not None:
        where.append(Asset.manufacturer.is_not(None) if has_manufacturer else Asset.manufacturer.is_(None))
    if has_specifications is not None:
        where.append(recorded if has_specifications else ~recorded)
    scope = lambda stmt: stmt.join(Site, Asset.site_id == Site.id).join(EquipmentType, Asset.equipment_type_id == EquipmentType.id).where(*where)  # noqa: E731
    matching = _count(db, scope(select(Asset.id)))
    paging = _paged(matching, page, page_size)
    by_site = [func.length(Site.site_key), Site.site_key]
    keys = {
        "site_id": by_site, "site_name": [func.lower(Site.name)],
        "region": [select(Region.name).where(Region.id == Site.region_id).correlate(Site).scalar_subquery()],
        "equipment_type": [EquipmentType.sort_order], "manufacturer": [func.lower(Asset.manufacturer)],
        "specifications": [func.length(cast(Asset.specs, String))],
    }[sort]
    ordering = [key.desc() if order == "desc" else key.asc() for key in keys] + ([] if sort == "site_id" else by_site) + [EquipmentType.sort_order, Asset.asset_code, Asset.id]
    assets = db.scalars(
        scope(select(Asset)).order_by(*ordering)
        .options(selectinload(Asset.equipment_type).selectinload(EquipmentType.attributes),
                 selectinload(Asset.equipment_type).selectinload(EquipmentType.category),
                 selectinload(Asset.site).selectinload(Site.region), selectinload(Asset.site).selectinload(Site.operator))
        .limit(page_size).offset((paging["page"] - 1) * page_size))
    return {
        "total": total, "demonstration_total": demonstration_total, "demonstration_label": DEMONSTRATION_LABEL,
        "matching_demonstration": _count(db, scope(select(Asset.id)).where(Asset.is_synthetic)), **paging,
        "items": [{**_asset_row(a), "site": {**_site_ref(a.site), "region": a.site.region.name if a.site.region else None}}
                  for a in assets],
    }


@router.get("/assets/{asset_id}", summary="One equipment asset with the specifications its equipment type defines")
def asset_details(db: Db, asset_id: RecordId) -> dict[str, Any]:
    asset = db.get(Asset, asset_id)
    if asset is None:
        raise InventoryNotFoundError("The equipment asset was not found.")
    row = _asset_row(asset)
    specs = asset.specs or {}
    core = {"manufacturer": asset.manufacturer, "model": asset.model, "serial_number": asset.serial_number,
            "installed_on": asset.installed_on, "status": row["status"], "condition": row["condition"]}
    return {
        **row,
        "provenance_label": DEMONSTRATION_LABEL if asset.is_synthetic else None,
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
    site_id: Annotated[int | None, Query(ge=1, le=2**31 - 1)] = None, region: Text = "", q: Text = "",
    page: Page = 1, page_size: PageSize = 25,
) -> dict[str, Any]:
    op = _operator_id(db, operator)
    where = [ImportIssue.id.in_(_issues(op))] if op else []
    if status != "all":
        where.append(ImportIssue.status == IssueStatus(status))
    if site_id is not None:
        where.append(ImportIssue.site_id == site_id)
    if region.strip():
        where.append(ImportIssue.site_id.in_(
            select(Site.id).where(Site.region_id.in_(select(Region.id).where(Region.name == region.strip())))))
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
    open_issues = [ImportIssue.id.in_(_issues(op)), ImportIssue.status == IssueStatus.OPEN]
    split = lambda rows: sorted(  # noqa: E731
        ({"review": found.get("review", 0), "notice": found.get("notice", 0), **label} for label, found in rows),
        key=lambda row: -(row["review"] + row["notice"]))
    by_category: dict[str, dict] = {}
    for category, severity, n in db.execute(select(ImportIssue.category, ImportIssue.severity, func.count())
                                            .where(*open_issues).group_by(ImportIssue.category, ImportIssue.severity)):
        by_category.setdefault(category, {})[severity.value] = n
    by_region: dict[str | None, dict] = {}
    for name, severity, n in db.execute(
            select(Region.name, ImportIssue.severity, func.count()).select_from(ImportIssue)
            .outerjoin(Site, ImportIssue.site_id == Site.id).outerjoin(Region, Site.region_id == Region.id)
            .where(*open_issues).group_by(Region.name, ImportIssue.severity)):
        by_region.setdefault(name, {})[severity.value] = n
    return {
        "issues": _open_issue_counts(db, op),
        "distribution": {
            "codes": [{"code": code, "category": category, "severity": severity.value, "issues": n}
                      for code, category, severity, n in db.execute(
                          select(ImportIssue.code, ImportIssue.category, ImportIssue.severity, func.count())
                          .where(*open_issues).group_by(ImportIssue.code, ImportIssue.category, ImportIssue.severity)
                          .order_by(func.count().desc(), ImportIssue.code))],
            "categories": split(({"category": c}, found) for c, found in by_category.items()),
            # Issues by the region of the site they are linked to; region null: not linked to a site.
            "regions": split(({"region": r}, found) for r, found in by_region.items()),
        },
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
