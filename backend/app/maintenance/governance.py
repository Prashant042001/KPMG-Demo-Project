"""Data governance (``/api/governance``): duplicate review, issue resolution and audited corrections.

The inventory API stays read-only; the few changes a person may make to inventory data are here, each one by a named
user in the right role, each with its reason, and each leaving an audit record that holds the earlier value. The
cells a record was imported from (``source_values``) are never changed.

Nothing here merges two equipment records. A duplicate decision is a recorded statement; it is accepted as
"confirmed duplicate" only with identifying evidence (a verified identifier, a serial number, a physical
verification or a source document), never because two records share a site and an equipment type.
"""
from __future__ import annotations

import datetime as dt
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import aliased, selectinload

from app.inventory.api import Page, PageSize, RecordId, Text, _count, _like, _paged, asset_provenance, asset_reference
from app.inventory.models import Asset, AssetCondition, AssetStatus, ImportIssue, IssueStatus, Site
from app.maintenance.access import ConflictError, InvalidError, NotPermittedError, audit, audit_rows, require
from app.maintenance.api import Db, get_or_404, iso, site_ref
from app.maintenance.models import AppUser, AssetMatchCandidate, MATCH_OUTCOMES

router = APIRouter(prefix="/api/governance", tags=["Data governance"])

Admin = Annotated[AppUser, Depends(require())]
ManagerUser = Annotated[AppUser, Depends(require("manager"))]
EVIDENCE_TYPES = ("verified_asset_identifier", "serial_number", "physical_verification", "source_document")


def _asset(asset: Asset | None) -> dict[str, Any] | None:
    if asset is None:
        return None
    return {"id": asset.id, "asset_code": asset.asset_code, "asset_ref": asset_reference(asset), "equipment_type": asset.equipment_type.name,
            "manufacturer": asset.manufacturer, "model": asset.model, "serial_number": asset.serial_number,
            "specifications": asset.specs or {}, "provenance": asset_provenance(asset), "is_verified": asset.is_verified}


@router.get("/match-candidates", summary="Duplicate-resolution records for equipment, with the rule and decision of each")
def match_candidates(
    db: Db, outcome: Literal["", "confirmed_duplicate", "confirmed_distinct", "possible_duplicate", "insufficient_information"] = "",
    reviewed: bool | None = None, q: Text = "", page: Page = 1, page_size: PageSize = 25,
) -> dict[str, Any]:
    summary = dict(db.execute(select(AssetMatchCandidate.outcome, func.count()).group_by(AssetMatchCandidate.outcome)).all())
    where = []
    if outcome:
        where.append(AssetMatchCandidate.outcome == outcome)
    if reviewed is not None:
        where.append(AssetMatchCandidate.reviewed_at.is_not(None) if reviewed else AssetMatchCandidate.reviewed_at.is_(None))
    if q.strip():
        like = _like(q)
        sites = select(Site.id).where(or_(Site.site_code.ilike(like, escape="\\"), Site.name.ilike(like, escape="\\")))
        where.append(AssetMatchCandidate.asset_id.in_(select(Asset.id).where(or_(Asset.site_id.in_(sites), Asset.asset_code.ilike(like, escape="\\")))))
    matching = _count(db, select(AssetMatchCandidate.id).where(*where))
    paging = _paged(matching, page, page_size)
    rows = list(db.scalars(select(AssetMatchCandidate).where(*where).order_by(AssetMatchCandidate.id)
                           .limit(page_size).offset((paging["page"] - 1) * page_size)))
    ids = {r.asset_id for r in rows} | {r.candidate_asset_id for r in rows if r.candidate_asset_id}
    assets = {a.id: a for a in db.scalars(select(Asset).where(Asset.id.in_(ids)).options(
        selectinload(Asset.equipment_type), selectinload(Asset.site).selectinload(Site.region), selectinload(Asset.site).selectinload(Site.operator)))} if ids else {}
    return {
        "summary": {name: summary.get(name, 0) for name in MATCH_OUTCOMES}, "total": sum(summary.values()),
        "reviewed": db.scalar(select(func.count()).select_from(AssetMatchCandidate).where(AssetMatchCandidate.reviewed_at.is_not(None))) or 0,
        "evidence_types": list(EVIDENCE_TYPES),
        "note": "No records are merged. Sharing a site and an equipment type does not show two records are the same equipment.",
        **paging,
        "items": [{
            "id": r.id, "outcome": r.outcome, "rule": r.rule, "basis": r.basis, "site": site_ref(assets[r.asset_id].site),
            "asset": _asset(assets[r.asset_id]), "candidate": _asset(assets.get(r.candidate_asset_id)),
            "evidence_type": r.evidence_type, "evidence_reference": r.evidence_reference,
            "reviewed_by": r.reviewed_by_name, "reviewed_at": iso(r.reviewed_at)} for r in rows],
    }


class Review(BaseModel):
    outcome: Literal["confirmed_duplicate", "confirmed_distinct", "possible_duplicate"]
    evidence_type: Literal["", "verified_asset_identifier", "serial_number", "physical_verification", "source_document"] = ""
    evidence_reference: Annotated[str, Field(max_length=1000)] = ""
    note: Annotated[str, Field(max_length=2000)] = ""


@router.post("/match-candidates/{candidate_id}/review", summary="Record a duplicate decision (administrator). Nothing is merged.")
def review_match(db: Db, user: Admin, candidate_id: RecordId, body: Review) -> dict[str, Any]:
    record = get_or_404(db, AssetMatchCandidate, candidate_id, "duplicate-resolution record")
    if record.candidate_asset_id is None:
        raise ConflictError("There is no second record to compare with.")
    if body.outcome == "confirmed_duplicate" and (not body.evidence_type or not body.evidence_reference.strip()):
        raise InvalidError("A confirmed duplicate needs identifying evidence: its kind and a reference to it.")
    if body.outcome == "confirmed_distinct" and not (body.note.strip() or body.evidence_reference.strip()):
        raise InvalidError("Say what shows the records are distinct equipment.")
    audit(db, user, "asset_match", record.id, "reviewed", before=record.outcome, after=body.outcome, comment=body.note,
          details={"evidence_type": body.evidence_type or None, "evidence_reference": body.evidence_reference.strip() or None})
    record.outcome = body.outcome
    record.evidence_type, record.evidence_reference = body.evidence_type or None, body.evidence_reference.strip() or None
    record.reviewed_by_name, record.reviewed_at = user.name, dt.datetime.now(dt.timezone.utc)
    db.commit()
    return {"id": record.id, "outcome": record.outcome}


class Resolve(BaseModel):
    status: Literal["resolved", "ignored", "open"]
    resolution: Annotated[str, Field(min_length=3, max_length=2000)]


@router.post("/issues/{issue_id}/resolve", summary="Resolve, set aside or reopen an import issue, with the reason (manager)")
def resolve_issue(db: Db, user: ManagerUser, issue_id: RecordId, body: Resolve) -> dict[str, Any]:
    """Records the decision on the issue. The source row it describes is not loaded or changed by this."""
    issue = get_or_404(db, ImportIssue, issue_id, "issue")
    new = IssueStatus(body.status)
    if issue.status is new:
        raise ConflictError(f"The issue is already {new.value}.")
    audit(db, user, "import_issue", issue.id, new.value, before=issue.status.value, after=new.value, comment=body.resolution)
    issue.status, issue.resolution = new, body.resolution.strip()
    issue.resolved_at = None if new is IssueStatus.OPEN else dt.datetime.now(dt.timezone.utc)
    db.commit()
    return {"id": issue.id, "status": issue.status.value}


class Correction(BaseModel):
    manufacturer: Annotated[str, Field(max_length=120)] | None = None
    model: Annotated[str, Field(max_length=120)] | None = None
    serial_number: Annotated[str, Field(max_length=120)] | None = None
    installed_on: dt.date | None = None
    status: Literal["planned", "in_service", "standby", "faulty", "out_of_service", "decommissioned", "unknown"] | None = None
    condition: Literal["good", "fair", "poor", "critical", "unknown"] | None = None
    reason: Annotated[str, Field(min_length=3, max_length=2000)]
    information_source: Annotated[str, Field(min_length=3, max_length=500)]


@router.post("/assets/{asset_id}/correct", summary="Record a value for an asset from a named source (administrator); the earlier value is kept in the audit trail")
def correct_asset(db: Db, user: Admin, asset_id: RecordId, body: Correction) -> dict[str, Any]:
    """For values the source did not state or stated wrongly. The asset is not marked verified by this, and the
    cells it was imported from stay as they are."""
    asset = get_or_404(db, Asset, asset_id, "equipment asset")
    if asset.is_synthetic:
        raise NotPermittedError("A demonstration asset is not equipment known to exist: it is not given equipment details.")
    values: dict[str, Any] = {name: (getattr(body, name).strip() or None) for name in ("manufacturer", "model", "serial_number") if getattr(body, name) is not None}
    if body.installed_on is not None:
        if body.installed_on > dt.date.today():
            raise InvalidError("The installation date is in the future.")
        values["installed_on"] = body.installed_on
    if body.status is not None:
        values["status"] = AssetStatus(body.status)
    if body.condition is not None:
        values["condition"] = AssetCondition(body.condition)
    serial = values.get("serial_number")
    if serial:
        other = aliased(Asset)
        clash = db.scalar(select(other.id).where(func.lower(other.serial_number) == serial.lower(), other.id != asset.id).limit(1))
        if clash:
            raise ConflictError("Another asset already holds this serial number. Review the two records as a possible duplicate.")
    show = lambda v: getattr(v, "value", v.isoformat() if isinstance(v, dt.date) else v)  # noqa: E731
    changed = {name: [show(getattr(asset, name)), show(value)] for name, value in values.items() if getattr(asset, name) != value}
    if not changed:
        raise InvalidError("Nothing to change.")
    for name in changed:
        setattr(asset, name, values[name])
    audit(db, user, "asset", asset.id, "corrected", comment=body.reason, details={"changes": changed, "information_source": body.information_source.strip()})
    db.commit()
    return {"id": asset.id, "changed": sorted(changed)}


@router.get("/assets/{asset_id}/history", summary="Audited changes made to an asset in the application")
def asset_history(db: Db, asset_id: RecordId) -> dict[str, Any]:
    get_or_404(db, Asset, asset_id, "equipment asset")
    return {"items": audit_rows(db, "asset", asset_id)}
