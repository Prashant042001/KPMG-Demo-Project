"""Maintenance management API (``/api/maintenance``): what is planned, assigned, inspected, found and approved.

This module holds the shared helpers and everything that reads. The endpoints that change records are in
``workflow``; the tabular reports and their downloads are in ``reports``.

Every record carries ``provenance``: ``demonstration`` for generated records and for work recorded against a
demonstration asset, ``operational`` for work on equipment of the source inventory. Figures always say how many of
each they count, so demonstration activity is never read as the operator's maintenance history. Checklists and
frequency references are ``reference`` content: they describe what to inspect and are not evidence that anything was.
"""
from __future__ import annotations

import datetime as dt
from collections import Counter
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import case, func, inspect, or_, select
from sqlalchemy.orm import Session, selectinload

from app.config import get_settings
from app.db import get_db
from app.inventory.api import (
    InventoryUnavailableError, Page, PageSize, RecordId, Text, _count, _like, _paged, _site_ref, asset_provenance,
    asset_reference,
)
from app.inventory.models import Asset, EquipmentType, Operator, Region, Site
from app.maintenance import states as st
from app.maintenance.access import NotFoundError, audit_row, audit_rows, current_user, user_ref
from app.maintenance.models import (
    AppUser, AuditEvent, ChecklistItem, ChecklistTemplate, CorrectiveAction, Defect, EvidenceFile, EvidenceRecord,
    FrequencyReference, InspectionResult, InspectionRun, MaintenancePolicy, MaintenanceReport, MaintenanceSchedule,
    Manager, ManagerApproval, ManualMaintenanceEntry, Technician, WorkOrder, WorkOrderAssignment,
)

router = APIRouter(prefix="/api/maintenance", tags=["Maintenance management"])

DISCLOSURE = ("Demonstration records are generated to show the maintenance workflow. They are not actual maintenance, "
              "inspections, defects, evidence or approvals of the operator.")
OptionalId = Annotated[int | None, Query(ge=1, le=2**31 - 1)]
Order = Literal["asc", "desc"]
RecordType = Literal["", "operational", "demonstration"]


def maintenance_db(db: Session = Depends(get_db)) -> Session:
    if not inspect(db.get_bind()).has_table("app_users"):
        raise InventoryUnavailableError("The maintenance database has not been set up. Run the database migrations first.")
    return db


Db = Annotated[Session, Depends(maintenance_db)]
User = Annotated[AppUser | None, Depends(current_user)]


# ---------------------------------------------------------------------------------------------------------- helpers

def reference_date() -> dt.date:
    """The date "overdue" and "upcoming" are measured against (KNOT_DEMO_REFERENCE_DATE), not the machine's clock."""
    return get_settings().demo_reference_date


def provenance(record) -> str:
    return "demonstration" if record.is_synthetic else "operational"


def reference(prefix: str, record) -> str:
    """The number a record is known by: its source identifier, or one made from its id for records made here."""
    return record.source_id or f"{prefix}-{record.id:06d}"


def iso(value) -> str | None:
    return value.isoformat() if value is not None else None


def site_ref(site: Site | None) -> dict[str, Any] | None:
    if site is None:
        return None
    return {**_site_ref(site), "region": site.region.name if site.region else None}


def asset_ref(asset: Asset | None) -> dict[str, Any] | None:
    if asset is None:
        return None
    kind = asset.equipment_type
    return {"id": asset.id, "asset_code": asset.asset_code, "asset_ref": asset_reference(asset),
            "equipment_type": {"code": kind.code, "name": kind.name}, "provenance": asset_provenance(asset)}


def person(record: Technician | Manager | None) -> dict[str, Any] | None:
    return None if record is None else {"id": record.id, "name": record.name}


def get_or_404(db: Session, model, record_id: int, what: str):
    record = db.get(model, record_id)
    if record is None:
        raise NotFoundError(f"The {what} was not found.")
    return record


def common(
    operator: Text = "", region: Text = "", equipment_type: Text = "", q: Text = "", site_id: OptionalId = None,
    asset_id: OptionalId = None, record_type: RecordType = "",
) -> dict[str, Any]:
    """Filters every maintenance list and the dashboard share."""
    return dict(locals())


Common = Annotated[dict, Depends(common)]


def scope(model, f: dict[str, Any], *, text_columns: tuple = ()) -> list:
    """WHERE conditions of the shared filters for a model that has ``site_id`` and ``asset_id``."""
    where = []
    sites = []
    if f["operator"].strip():
        sites.append(Site.operator_id.in_(select(Operator.id).where(Operator.code == f["operator"].strip().upper())))
    if f["region"].strip():
        sites.append(Site.region_id.in_(select(Region.id).where(Region.name == f["region"].strip())))
    if sites:
        where.append(model.site_id.in_(select(Site.id).where(*sites)))
    if f["equipment_type"].strip():
        where.append(model.asset_id.in_(select(Asset.id).join(EquipmentType).where(EquipmentType.code == f["equipment_type"].strip().lower())))
    if f["site_id"]:
        where.append(model.site_id == f["site_id"])
    if f["asset_id"]:
        where.append(model.asset_id == f["asset_id"])
    if f["record_type"]:
        where.append(model.is_synthetic.is_(f["record_type"] == "demonstration"))
    if f["q"].strip():
        like = _like(f["q"])
        found = select(Site.id).where(or_(Site.site_code.ilike(like, escape="\\"), Site.name.ilike(like, escape="\\")))
        where.append(or_(model.site_id.in_(found), model.source_id.ilike(like, escape="\\"),
                         *(column.ilike(like, escape="\\") for column in text_columns)))
    return where


def by_state(db: Session, model, vocabulary, where: list, column=None) -> dict[str, int]:
    column = model.status if column is None else column
    found: Counter = Counter()
    for status, n in db.execute(select(column, func.count()).where(*where).group_by(column)):
        found[st.state(vocabulary, status)] += n
    return dict(found)


def composition(db: Session, model, where: list) -> dict[str, int]:
    found = dict(db.execute(select(model.is_synthetic, func.count()).where(*where).group_by(model.is_synthetic)).all())
    return {"operational": found.get(False, 0), "demonstration": found.get(True, 0)}


def in_states(model, vocabulary, *names: str, column=None):
    return (model.status if column is None else column).in_(st.stored(vocabulary, *names))


def site_key_of(model):
    key = select(Site.site_key).where(Site.id == model.site_id).correlate(model).scalar_subquery()
    return [func.length(key), key]


def directed(keys: list, order: str) -> list:
    return [key.desc() if order == "desc" else key.asc() for key in keys]


_SITE = lambda relation: selectinload(relation).selectinload(Site.region)  # noqa: E731
_ASSET = lambda relation: selectinload(relation).selectinload(Asset.equipment_type)  # noqa: E731


# ------------------------------------------------------------------------------------------------------------ users

@router.get("/users", summary="People who can act in the application (chosen from a list; not authentication)")
def list_users(db: Db, user: User) -> dict[str, Any]:
    users = db.scalars(select(AppUser).where(AppUser.is_active).order_by(AppUser.role, AppUser.name))
    regions = dict(db.execute(select(Technician.id, Technician.region_name)).all())
    return {
        "current": user_ref(user) if user else None,
        "notice": "Choosing a user identifies who is acting in this demonstration. It is not a sign-in.",
        "items": [{**user_ref(u), "region": regions.get(u.technician_id)} for u in users],
    }


@router.get("/options", summary="Values available for the maintenance filters and forms")
def options(db: Db) -> dict[str, Any]:
    types = db.execute(
        select(EquipmentType.code, EquipmentType.name).where(EquipmentType.id.in_(
            select(ChecklistTemplate.equipment_type_id).where(ChecklistTemplate.equipment_type_id.is_not(None))))
        .order_by(EquipmentType.sort_order)).all()
    return {
        "reference_date": iso(reference_date()),
        "regions": list(db.scalars(select(Region.name).distinct().order_by(Region.name))),
        "equipment_types": [{"code": code, "name": name} for code, name in types],
        "technicians": [{"id": t.id, "name": t.name, "region": t.region_name, "is_active": t.is_active}
                        for t in db.scalars(select(Technician).order_by(Technician.name))],
        "managers": [person(m) for m in db.scalars(select(Manager).order_by(Manager.name))],
        "priorities": list(st.PRIORITIES), "severities": list(st.SEVERITIES), "results": list(st.RESULTS),
        "response_types": list(st.RESPONSE_TYPES), "frequencies": list(st.FREQUENCIES),
        "work_types": ["PREVENTIVE_MAINTENANCE", "CORRECTIVE_MAINTENANCE", "INSPECTION"],
        "evidence_categories": ["site_photo", "equipment_photo", "inspection", "defect", "corrective_action", "completion"],
        "states": {"schedule": list(st.SCHEDULE), "work_order": list(st.WORK_ORDER), "inspection": list(st.INSPECTION),
                   "defect": list(st.DEFECT), "corrective_action": list(st.ACTION), "approval": list(st.APPROVAL),
                   "policy": list(st.POLICY)},
    }


# -------------------------------------------------------------------------------------------------------- dashboard

@router.get("/dashboard", summary="Maintenance figures: planned, due, in hand, found and awaiting approval")
def dashboard(db: Db, f: Common, date_from: dt.date | None = None, date_to: dt.date | None = None) -> dict[str, Any]:
    """Counts of what is stored, measured against the reference date. Every group states how many of its records
    are demonstration records. Checklists and other reference content are not counted here."""
    today = reference_date()
    dated = date_from is not None or date_to is not None
    between = lambda column: ([column >= date_from] if date_from else []) + ([column <= date_to] if date_to else [])  # noqa: E731
    sched = scope(MaintenanceSchedule, f) + between(MaintenanceSchedule.due_date)
    orders = scope(WorkOrder, f) + between(WorkOrder.planned_date)
    runs = scope(InspectionRun, f)
    defects = scope(Defect, f)
    if dated:
        order_ids = select(WorkOrder.id).where(*between(WorkOrder.planned_date))
        runs.append(InspectionRun.work_order_id.in_(order_ids))
        defects.append(Defect.run_id.in_(select(InspectionRun.id).where(InspectionRun.work_order_id.in_(order_ids))))
    filtered = bool(runs)
    actions = [CorrectiveAction.defect_id.in_(select(Defect.id).where(*defects))] if defects else []
    approvals = [ManagerApproval.run_id.in_(select(InspectionRun.id).where(*runs))] if runs else []
    results = [InspectionResult.run_id.in_(select(InspectionRun.id).where(*runs))] if filtered else []

    schedule_states = by_state(db, MaintenanceSchedule, st.SCHEDULE, sched)
    waiting = in_states(MaintenanceSchedule, st.SCHEDULE, "planned", "work_order_raised")
    count = lambda model, where: db.scalar(select(func.count()).select_from(model).where(*where)) or 0  # noqa: E731
    due_by_now = count(MaintenanceSchedule, sched + [MaintenanceSchedule.due_date <= today, in_states(MaintenanceSchedule, st.SCHEDULE, "planned", "work_order_raised", "completed")])
    done_by_now = count(MaintenanceSchedule, sched + [MaintenanceSchedule.due_date <= today, in_states(MaintenanceSchedule, st.SCHEDULE, "completed")])
    order_states = by_state(db, WorkOrder, st.WORK_ORDER, orders)
    run_states = by_state(db, InspectionRun, st.INSPECTION, runs)
    open_defect = in_states(Defect, st.DEFECT, *st.DEFECT_OPEN)
    open_action = in_states(CorrectiveAction, st.ACTION, *st.ACTION_OPEN)
    action_states = by_state(db, CorrectiveAction, st.ACTION, actions)
    approval_states = by_state(db, ManagerApproval, st.APPROVAL, approvals, ManagerApproval.decision)

    # Workload: open work orders per technician.
    load: dict[int | None, Counter] = {}
    for technician_id, status, n in db.execute(select(WorkOrder.technician_id, WorkOrder.status, func.count()).where(*orders)
                                               .group_by(WorkOrder.technician_id, WorkOrder.status)):
        load.setdefault(technician_id, Counter())[st.state(st.WORK_ORDER, status)] += n
    names = {t.id: t for t in db.scalars(select(Technician))}
    technicians = sorted(({
        "id": tid, "name": names[tid].name if tid in names else "Unassigned", "region": names[tid].region_name if tid in names else None,
        "open": sum(c[s] for s in st.WORK_ORDER_OPEN), "awaiting_approval": c["pending_approval"], "approved": c["approved"],
        "total": sum(c.values())} for tid, c in load.items()), key=lambda row: (-row["open"], row["name"]))

    def grouped(label_column, joins) -> list[dict[str, Any]]:
        """Work orders, overdue schedules and open defects per region or equipment type."""
        rows: dict[Any, dict[str, int]] = {}
        slot = lambda key: rows.setdefault(key, {"work_orders": 0, "open": 0, "awaiting_approval": 0, "approved": 0, "overdue_schedules": 0, "open_defects": 0})  # noqa: E731
        for key, status, n in db.execute(joins(select(label_column, WorkOrder.status, func.count()), WorkOrder).where(*orders).group_by(label_column, WorkOrder.status)):
            name, row = st.state(st.WORK_ORDER, status), slot(key)
            row["work_orders"] += n
            row["open"] += n if name in st.WORK_ORDER_OPEN else 0
            row["awaiting_approval"] += n if name == "pending_approval" else 0
            row["approved"] += n if name == "approved" else 0
        for key, n in db.execute(joins(select(label_column, func.count()), MaintenanceSchedule).where(*sched, waiting, MaintenanceSchedule.due_date < today).group_by(label_column)):
            slot(key)["overdue_schedules"] += n
        for key, n in db.execute(joins(select(label_column, func.count()), Defect).where(*defects, open_defect).group_by(label_column)):
            slot(key)["open_defects"] += n
        return sorted(({"name": key, **row} for key, row in rows.items()), key=lambda row: (row["name"] is None, -row["work_orders"], row["name"] or ""))

    by_region = lambda stmt, model: stmt.select_from(model).join(Site, model.site_id == Site.id).outerjoin(Region, Site.region_id == Region.id)  # noqa: E731
    by_type = lambda stmt, model: stmt.select_from(model).join(Asset, model.asset_id == Asset.id).join(EquipmentType, Asset.equipment_type_id == EquipmentType.id)  # noqa: E731
    parts = {
        "schedules": composition(db, MaintenanceSchedule, sched), "work_orders": composition(db, WorkOrder, orders),
        "inspections": composition(db, InspectionRun, runs), "defects": composition(db, Defect, defects),
        "corrective_actions": composition(db, CorrectiveAction, actions), "approvals": composition(db, ManagerApproval, approvals),
    }
    return {
        "reference_date": iso(today),
        "composition": parts,
        "disclosure": DISCLOSURE if any(part["demonstration"] for part in parts.values()) else None,
        "schedules": {
            "total": sum(schedule_states.values()), "by_state": schedule_states,
            "overdue": count(MaintenanceSchedule, sched + [waiting, MaintenanceSchedule.due_date < today]),
            "due_today": count(MaintenanceSchedule, sched + [waiting, MaintenanceSchedule.due_date == today]),
            "upcoming_30_days": count(MaintenanceSchedule, sched + [waiting, MaintenanceSchedule.due_date > today,
                                                                    MaintenanceSchedule.due_date <= today + dt.timedelta(days=30)]),
            # Share of the schedules due on or before the reference date that are completed.
            "due_to_date": due_by_now, "completed_to_date": done_by_now,
            "completion_rate": round(100 * done_by_now / due_by_now, 1) if due_by_now else None,
        },
        "work_orders": {
            "total": sum(order_states.values()), "by_state": order_states,
            "open": sum(order_states.get(s, 0) for s in st.WORK_ORDER_OPEN),
            "by_priority": {(k or "Not set"): n for k, n in db.execute(
                select(WorkOrder.priority, func.count()).where(*orders).group_by(WorkOrder.priority).order_by(WorkOrder.priority))},
        },
        "inspections": {
            "total": sum(run_states.values()), "by_state": run_states,
            "completed": sum(run_states.get(s, 0) for s in ("submitted", "approved", "rejected")),
            "pending": sum(run_states.get(s, 0) for s in ("in_progress", "rework")),
            "results": {(k or "Not recorded"): n for k, n in db.execute(
                select(InspectionResult.result, func.count()).where(*results).group_by(InspectionResult.result))},
        },
        "defects": {
            "total": count(Defect, defects), "by_state": by_state(db, Defect, st.DEFECT, defects),
            "open": count(Defect, defects + [open_defect]),
            "critical_open": count(Defect, defects + [open_defect, Defect.severity == "Critical"]),
            "escalated": count(Defect, defects + [open_defect, Defect.escalated]),
            "open_by_severity": {(k or "Not set"): n for k, n in db.execute(
                select(Defect.severity, func.count()).where(*defects, open_defect).group_by(Defect.severity))},
        },
        "corrective_actions": {
            "total": sum(action_states.values()), "by_state": action_states,
            "pending": sum(action_states.get(s, 0) for s in st.ACTION_OPEN),
            "overdue": count(CorrectiveAction, actions + [open_action, CorrectiveAction.target_date < today]),
        },
        "approvals": {"by_decision": approval_states, "pending": approval_states.get("pending", 0)},
        # Schedules by the month of their due date: how many fall due and how many of those are completed.
        "monthly": [{"month": month, "scheduled": n, "completed": done} for month, n, done in db.execute(
            select(func.strftime("%Y-%m", MaintenanceSchedule.due_date), func.count(),
                   func.sum(case((in_states(MaintenanceSchedule, st.SCHEDULE, "completed"), 1), else_=0)))
            .where(*sched, MaintenanceSchedule.due_date.is_not(None)).group_by(func.strftime("%Y-%m", MaintenanceSchedule.due_date))
            .order_by(func.strftime("%Y-%m", MaintenanceSchedule.due_date)))],
        "technicians": technicians[:15], "technician_count": len([t for t in technicians if t["id"]]),
        "regions": grouped(Region.name, by_region),
        "equipment_types": grouped(EquipmentType.name, by_type),
    }


# -------------------------------------------------------------------------------------------- policies and reference

def policy_row(policy: MaintenancePolicy) -> dict[str, Any]:
    return {
        "id": policy.id, "reference": reference("POL", policy), "equipment_name": policy.equipment_name,
        "equipment_type_id": policy.equipment_type_id, "template_id": policy.template_id,
        "routine_frequency": policy.routine_frequency, "detailed_frequency": policy.detailed_frequency,
        "frequency": policy.frequency or st.frequency_code(policy.routine_frequency),
        "frequency_is_set": policy.frequency is not None, "lead_days": policy.lead_days,
        "basis": policy.basis, "criticality": policy.criticality, "override_rule": policy.override_rule,
        "state": st.state(st.POLICY, policy.status), "status_as_recorded": policy.status, "provenance": provenance(policy),
    }


@router.get("/policies", summary="Maintenance policies: how often each kind of equipment is maintained")
def list_policies(db: Db) -> dict[str, Any]:
    policies = list(db.scalars(select(MaintenancePolicy).order_by(MaintenancePolicy.id)))
    return {
        "items": [policy_row(p) for p in policies],
        "note": "Intervals are proposed baselines. Work orders are generated automatically only under an approved policy.",
        "frequency_references": [{
            "id": r.id, "equipment": r.equipment, "reference_interval": r.reference_interval, "baseline": r.baseline,
            "basis": r.basis, "reference_ids": r.reference_ids, "provenance": "reference",
        } for r in db.scalars(select(FrequencyReference).order_by(FrequencyReference.id))],
    }


# -------------------------------------------------------------------------------------------------------- schedules

def schedule_row(schedule: MaintenanceSchedule, order: WorkOrder | None, today: dt.date) -> dict[str, Any]:
    name = st.state(st.SCHEDULE, schedule.status)
    return {
        "id": schedule.id, "reference": reference("SCH", schedule), "site": site_ref(schedule.site), "asset": asset_ref(schedule.asset),
        "due_date": iso(schedule.due_date), "maintenance_type": schedule.maintenance_type, "frequency": schedule.frequency,
        "state": name, "status_as_recorded": schedule.status, "timing": st.timing(schedule.due_date, name, today),
        "last_completed_on": iso(schedule.last_completed_on), "technician_id": schedule.technician_id, "note": schedule.note,
        "work_order": None if order is None else {"id": order.id, "reference": reference("WO", order), "state": st.state(st.WORK_ORDER, order.status)},
        "provenance": provenance(schedule),
    }


def orders_of(db: Session, schedule_ids: list[int]) -> dict[int, WorkOrder]:
    if not schedule_ids:
        return {}
    return {o.schedule_id: o for o in db.scalars(select(WorkOrder).where(WorkOrder.schedule_id.in_(schedule_ids)).order_by(WorkOrder.id))}


@router.get("/schedules", summary="Preventive maintenance schedule: search, filter and page")
def list_schedules(
    db: Db, f: Common, state: Literal["", "planned", "work_order_raised", "completed", "cancelled"] = "",
    due: Literal["", "overdue", "due_today", "upcoming"] = "", date_from: dt.date | None = None, date_to: dt.date | None = None,
    sort: Literal["due_date", "site_id", "state"] = "due_date", order: Order = "asc", page: Page = 1, page_size: PageSize = 25,
) -> dict[str, Any]:
    today = reference_date()
    total = db.scalar(select(func.count()).select_from(MaintenanceSchedule)) or 0
    where = scope(MaintenanceSchedule, f)
    if state:
        where.append(in_states(MaintenanceSchedule, st.SCHEDULE, state))
    if due:
        where.append(in_states(MaintenanceSchedule, st.SCHEDULE, "planned", "work_order_raised"))
        where.append({"overdue": MaintenanceSchedule.due_date < today, "due_today": MaintenanceSchedule.due_date == today,
                      "upcoming": MaintenanceSchedule.due_date > today}[due])
    if date_from:
        where.append(MaintenanceSchedule.due_date >= date_from)
    if date_to:
        where.append(MaintenanceSchedule.due_date <= date_to)
    matching = _count(db, select(MaintenanceSchedule.id).where(*where))
    paging = _paged(matching, page, page_size)
    keys = {"due_date": [MaintenanceSchedule.due_date], "site_id": site_key_of(MaintenanceSchedule), "state": [MaintenanceSchedule.status]}[sort]
    rows = list(db.scalars(
        select(MaintenanceSchedule).where(*where).order_by(*directed(keys, order), MaintenanceSchedule.id)
        .options(_SITE(MaintenanceSchedule.site), _ASSET(MaintenanceSchedule.asset))
        .limit(page_size).offset((paging["page"] - 1) * page_size)))
    raised = orders_of(db, [r.id for r in rows])
    return {"total": total, **paging, "reference_date": iso(today), "composition": composition(db, MaintenanceSchedule, where),
            "items": [schedule_row(r, raised.get(r.id), today) for r in rows]}


@router.get("/schedules/{schedule_id}", summary="One schedule with its work order and history")
def schedule_details(db: Db, schedule_id: RecordId) -> dict[str, Any]:
    schedule = get_or_404(db, MaintenanceSchedule, schedule_id, "schedule")
    return {**schedule_row(schedule, orders_of(db, [schedule.id]).get(schedule.id), reference_date()),
            "history": audit_rows(db, "schedule", schedule.id)}


# ------------------------------------------------------------------------------------------------------ work orders

def order_row(order: WorkOrder) -> dict[str, Any]:
    return {
        "id": order.id, "reference": reference("WO", order), "site": site_ref(order.site), "asset": asset_ref(order.asset),
        "work_type": order.work_type, "priority": order.priority, "planned_date": iso(order.planned_date),
        "due_date": iso(order.due_date), "state": st.state(st.WORK_ORDER, order.status), "status_as_recorded": order.status,
        "technician": person(order.technician), "schedule_id": order.schedule_id, "provenance": provenance(order),
    }


WORK_ORDER_STATE = Literal["", "open", "assigned", "in_progress", "pending_approval", "rework", "approved", "rejected", "cancelled"]


@router.get("/work-orders", summary="Work orders: search, filter and page")
def list_work_orders(
    db: Db, f: Common, state: WORK_ORDER_STATE = "", priority: Text = "", technician_id: OptionalId = None,
    unassigned: bool | None = None, date_from: dt.date | None = None, date_to: dt.date | None = None,
    sort: Literal["planned_date", "site_id", "priority", "state", "id"] = "planned_date", order: Order = "desc",
    page: Page = 1, page_size: PageSize = 25,
) -> dict[str, Any]:
    total = db.scalar(select(func.count()).select_from(WorkOrder)) or 0
    where = scope(WorkOrder, f, text_columns=(WorkOrder.description,))
    if state:
        where.append(in_states(WorkOrder, st.WORK_ORDER, state))
    if priority.strip():
        where.append(WorkOrder.priority == priority.strip().upper())
    if technician_id:
        where.append(WorkOrder.technician_id == technician_id)
    if unassigned is not None:
        where.append(WorkOrder.technician_id.is_(None) if unassigned else WorkOrder.technician_id.is_not(None))
    if date_from:
        where.append(WorkOrder.planned_date >= date_from)
    if date_to:
        where.append(WorkOrder.planned_date <= date_to)
    matching = _count(db, select(WorkOrder.id).where(*where))
    paging = _paged(matching, page, page_size)
    keys = {"planned_date": [WorkOrder.planned_date], "site_id": site_key_of(WorkOrder), "priority": [WorkOrder.priority],
            "state": [WorkOrder.status], "id": []}[sort]
    rows = db.scalars(
        select(WorkOrder).where(*where).order_by(*directed(keys + [WorkOrder.id], order))
        .options(_SITE(WorkOrder.site), _ASSET(WorkOrder.asset), selectinload(WorkOrder.technician))
        .limit(page_size).offset((paging["page"] - 1) * page_size))
    return {"total": total, **paging, "composition": composition(db, WorkOrder, where), "items": [order_row(r) for r in rows]}


def latest_run(db: Session, order: WorkOrder) -> InspectionRun | None:
    return db.scalars(select(InspectionRun).where(InspectionRun.work_order_id == order.id).order_by(InspectionRun.id.desc()).limit(1)).first()


def template_for(db: Session, order: WorkOrder, run: InspectionRun | None = None) -> ChecklistTemplate | None:
    """The checklist of a work order: the one it names, else the one its results were recorded against, else the
    active checklist of the asset's kind of equipment."""
    if order.template_id:
        return db.get(ChecklistTemplate, order.template_id)
    if run is not None:
        used = db.scalar(select(ChecklistItem.template_id).join(InspectionResult, InspectionResult.checklist_item_id == ChecklistItem.id)
                         .where(InspectionResult.run_id == run.id).limit(1))
        if used:
            return db.get(ChecklistTemplate, used)
    return template_for_asset(db, order.asset)


def template_for_asset(db: Session, asset: Asset | None) -> ChecklistTemplate | None:
    """The active checklist of the asset's kind of equipment; the one its source record names when it names one."""
    if asset is None:
        return None
    named = (asset.source_values or {}).get("equipment_type_id")
    if named:
        found = db.scalars(select(ChecklistTemplate).where(ChecklistTemplate.is_active, ChecklistTemplate.source_id == str(named))).first()
        if found is not None:
            return found
    return db.scalars(select(ChecklistTemplate).where(ChecklistTemplate.is_active, ChecklistTemplate.equipment_type_id == asset.equipment_type_id)
                      .order_by(ChecklistTemplate.version.desc(), ChecklistTemplate.id)).first()


def item_row(item: ChecklistItem) -> dict[str, Any]:
    return {
        "id": item.id, "position": item.position, "parameter": item.parameter, "method": item.method,
        "acceptance_criteria": item.acceptance_criteria, "evidence_required": item.evidence_required,
        "risk_severity": item.risk_severity, "corrective_action": item.corrective_action, "reference_ids": item.reference_ids,
        "applicability": item.applicability, "safety_note": item.safety_note, "instructions": item.instructions,
        "response_type": item.response_type, "is_mandatory": item.is_mandatory, "unit": item.unit, "is_active": item.is_active,
    }


def template_row(template: ChecklistTemplate, items: int | None = None) -> dict[str, Any]:
    kind = template.equipment_type
    return {
        "id": template.id, "reference": reference("CHK", template), "equipment_name": template.equipment_name,
        "category": template.category, "sub_category": template.sub_category,
        "equipment_type": None if kind is None else {"code": kind.code, "name": kind.name},
        "routine_frequency": template.routine_frequency, "detailed_frequency": template.detailed_frequency,
        "frequency_basis": template.frequency_basis, "is_active": template.is_active, "version": template.version,
        "effective_from": iso(template.effective_from), "effective_to": iso(template.effective_to),
        **({} if items is None else {"item_count": items}), "provenance": "reference",
    }


def result_row(result: InspectionResult) -> dict[str, Any]:
    return {"id": result.id, "checklist_item_id": result.checklist_item_id, "parameter": result.parameter,
            "result": result.result, "measured_value": result.measured_value, "comments": result.comments}


def action_row(action: CorrectiveAction, technician: Technician | None = None) -> dict[str, Any]:
    return {
        "id": action.id, "reference": reference("CA", action), "defect_id": action.defect_id,
        "description": action.description, "technician_id": action.technician_id,
        "technician": person(technician), "target_date": iso(action.target_date),
        "state": st.state(st.ACTION, action.status), "status_as_recorded": action.status, "progress_note": action.progress_note,
        "completed_at": iso(action.completed_at), "verified_by": action.verified_by_name, "verified_at": iso(action.verified_at),
        "provenance": provenance(action),
    }


def defect_row(defect: Defect, site: Site | None = None, asset: Asset | None = None) -> dict[str, Any]:
    return {
        "id": defect.id, "reference": reference("DEF", defect), "severity": defect.severity, "description": defect.description,
        "recommended_action": defect.recommended_action, "state": st.state(st.DEFECT, defect.status),
        "status_as_recorded": defect.status, "run_id": defect.run_id, "result_id": defect.result_id,
        "owner_technician_id": defect.owner_technician_id, "identified_on": iso(defect.identified_on),
        "target_date": iso(defect.target_date), "escalated": defect.escalated, "closure_note": defect.closure_note,
        "closed_at": iso(defect.closed_at), "site": site_ref(site), "asset": asset_ref(asset), "provenance": provenance(defect),
    }


def approval_row(approval: ManagerApproval, manager: Manager | None = None) -> dict[str, Any]:
    return {
        "id": approval.id, "reference": reference("APR", approval), "run_id": approval.run_id,
        "decision": st.state(st.APPROVAL, approval.decision), "status_as_recorded": approval.decision,
        "manager": person(manager), "decided_at": iso(approval.decided_at), "comments": approval.comments,
        "rejection_reason": approval.rejection_reason, "submitted_by": approval.submitted_by_name,
        "submitted_at": iso(approval.submitted_at), "provenance": provenance(approval),
    }


def file_row(item: EvidenceFile) -> dict[str, Any]:
    """An uploaded file. The storage name and folder are never returned."""
    return {"id": item.id, "entity_type": item.entity_type, "entity_id": item.entity_id, "category": item.category,
            "name": item.original_name, "content_type": item.content_type, "size_bytes": item.size_bytes,
            "note": item.note, "uploaded_by": item.uploaded_by_name, "uploaded_at": iso(item.created_at),
            "provenance": provenance(item)}


def allowed_actions(user: AppUser | None, order: WorkOrder, run: InspectionRun | None) -> list[str]:
    """What the acting user may do to the work order now. The endpoints enforce the same rules."""
    if user is None:
        return []
    name = st.state(st.WORK_ORDER, order.status)
    admin, manager = user.role == "administrator", user.role in ("manager", "administrator")
    own = admin or (user.role == "technician" and user.technician_id is not None and user.technician_id == order.technician_id)
    actions = []
    if manager and name in ("open", "assigned", "in_progress", "rework"):
        actions += ["assign", "cancel"]
    if own and name in ("assigned", "rework") or (admin and name == "open"):
        actions.append("start")
    if own and name == "in_progress":
        actions += ["save_inspection", "submit"]
    if (own or manager) and name in ("in_progress", "rework", "pending_approval") and run is not None:
        actions.append("raise_defect")
    if (own or manager) and name not in ("cancelled",):
        actions.append("upload_evidence")
    if manager and name == "pending_approval":
        actions.append("decide")
    return actions


@router.get("/work-orders/{order_id}", summary="One work order: site, equipment, checklist, inspection, defects, evidence, approval and history")
def work_order_details(db: Db, user: User, order_id: RecordId) -> dict[str, Any]:
    order = get_or_404(db, WorkOrder, order_id, "work order")
    run = latest_run(db, order)
    template = template_for(db, order, run)
    results = list(db.scalars(select(InspectionResult).where(InspectionResult.run_id == run.id).order_by(InspectionResult.id))) if run else []
    used = {r.checklist_item_id for r in results}
    items = [i for i in (template.items if template else []) if i.is_active or i.id in used]
    technicians = {t.id: t for t in db.scalars(select(Technician))}
    managers = {m.id: m for m in db.scalars(select(Manager))}
    defects = list(db.scalars(select(Defect).where(Defect.run_id == run.id).order_by(Defect.id).options(selectinload(Defect.actions)))) if run else []
    approvals = list(db.scalars(select(ManagerApproval).where(ManagerApproval.run_id == run.id).order_by(ManagerApproval.id))) if run else []
    placeholders = list(db.scalars(select(EvidenceRecord).where(EvidenceRecord.run_id == run.id).order_by(EvidenceRecord.id))) if run else []
    files = db.scalars(select(EvidenceFile).where(EvidenceFile.work_order_id == order.id).order_by(EvidenceFile.id))
    report = db.scalars(select(MaintenanceReport).where(MaintenanceReport.work_order_id == order.id).order_by(MaintenanceReport.id.desc()).limit(1)).first()
    schedule = order.schedule
    assignments = db.scalars(select(WorkOrderAssignment).where(WorkOrderAssignment.work_order_id == order.id).order_by(WorkOrderAssignment.id.desc()))
    return {
        **order_row(order),
        "description": order.description, "remarks": order.remarks, "created_by": order.created_by_name,
        "started_at": iso(order.started_at), "completed_at": iso(order.completed_at),
        "disclosure": DISCLOSURE if order.is_synthetic else None,
        "schedule": None if schedule is None else {"id": schedule.id, "reference": reference("SCH", schedule), "due_date": iso(schedule.due_date),
                                                   "state": st.state(st.SCHEDULE, schedule.status), "maintenance_type": schedule.maintenance_type},
        "checklist": None if template is None else {**template_row(template), "items": [item_row(i) for i in items]},
        "inspection": None if run is None else {
            "id": run.id, "reference": reference("INS", run), "state": st.state(st.INSPECTION, run.status),
            "status_as_recorded": run.status, "technician": person(technicians.get(run.technician_id)),
            "started_at": iso(run.started_at), "completed_at": iso(run.completed_at), "comments": run.comments,
            "results": [result_row(r) for r in results], "provenance": provenance(run)},
        "defects": [{**defect_row(d), "actions": [action_row(a, technicians.get(a.technician_id)) for a in d.actions]} for d in defects],
        "evidence": {
            # Placeholders stand for evidence that was never supplied: there is no file behind them.
            "placeholders": [{"id": p.id, "reference": reference("EVD", p), "evidence_type": p.evidence_type,
                              "is_placeholder": p.is_placeholder, "provenance": provenance(p)} for p in placeholders],
            "files": [file_row(item) for item in files],
        },
        "approvals": [approval_row(a, managers.get(a.manager_id)) for a in approvals],
        "report": None if report is None else {"id": report.id, "reference": reference("RPT", report), "generated_on": iso(report.generated_on),
                                               "summary": report.summary, "state": st.state(st.REPORT, report.status), "provenance": provenance(report)},
        "assignments": [{"technician": person(technicians.get(a.technician_id)), "previous": person(technicians.get(a.previous_technician_id)),
                         "assigned_by": a.assigned_by_name, "reason": a.reason, "at": iso(a.assigned_at)} for a in assignments],
        "history": audit_rows(db, "work_order", order.id),
        "allowed_actions": allowed_actions(user, order, run),
    }


# ------------------------------------------------------------------------------------------------------ inspections

@router.get("/inspections", summary="Inspections carried out under work orders")
def list_inspections(
    db: Db, f: Common, state: Literal["", "in_progress", "submitted", "rework", "approved", "rejected"] = "",
    technician_id: OptionalId = None, has_failures: bool | None = None,
    sort: Literal["completed_at", "site_id", "id"] = "completed_at", order: Order = "desc", page: Page = 1, page_size: PageSize = 25,
) -> dict[str, Any]:
    total = db.scalar(select(func.count()).select_from(InspectionRun)) or 0
    where = scope(InspectionRun, f)
    if state:
        where.append(in_states(InspectionRun, st.INSPECTION, state))
    if technician_id:
        where.append(InspectionRun.technician_id == technician_id)
    if has_failures is not None:
        failed = select(InspectionResult.run_id).where(InspectionResult.result == "FAIL")
        where.append(InspectionRun.id.in_(failed) if has_failures else InspectionRun.id.not_in(failed))
    matching = _count(db, select(InspectionRun.id).where(*where))
    paging = _paged(matching, page, page_size)
    keys = {"completed_at": [InspectionRun.completed_at], "site_id": site_key_of(InspectionRun), "id": []}[sort]
    runs = list(db.scalars(select(InspectionRun).where(*where).order_by(*directed(keys + [InspectionRun.id], order))
                           .options(selectinload(InspectionRun.work_order))
                           .limit(page_size).offset((paging["page"] - 1) * page_size)))
    ids = [r.id for r in runs]
    tally: dict[int, Counter] = {}
    for run_id, result, n in (db.execute(select(InspectionResult.run_id, InspectionResult.result, func.count())
                                         .where(InspectionResult.run_id.in_(ids)).group_by(InspectionResult.run_id, InspectionResult.result)) if ids else []):
        tally.setdefault(run_id, Counter())[result or "Not recorded"] += n
    sites = {s.id: s for s in db.scalars(select(Site).where(Site.id.in_({r.site_id for r in runs})).options(selectinload(Site.region)))} if runs else {}
    assets = {a.id: a for a in db.scalars(select(Asset).where(Asset.id.in_({r.asset_id for r in runs if r.asset_id})).options(selectinload(Asset.equipment_type)))} if runs else {}
    technicians = {t.id: t for t in db.scalars(select(Technician))}
    return {"total": total, **paging, "composition": composition(db, InspectionRun, where), "items": [{
        "id": r.id, "reference": reference("INS", r), "work_order": {"id": r.work_order_id, "reference": reference("WO", r.work_order)},
        "site": site_ref(sites.get(r.site_id)), "asset": asset_ref(assets.get(r.asset_id)),
        "technician": person(technicians.get(r.technician_id)), "started_at": iso(r.started_at), "completed_at": iso(r.completed_at),
        "state": st.state(st.INSPECTION, r.status), "status_as_recorded": r.status,
        "results": dict(tally.get(r.id, {})), "provenance": provenance(r)} for r in runs]}


# ------------------------------------------------------------------------------------------------------- checklists

@router.get("/checklists", summary="Checklist library: what is inspected for each kind of equipment")
def list_checklists(db: Db, q: Text = "", category: Text = "", equipment_type: Text = "", active: bool | None = None) -> dict[str, Any]:
    where = []
    if q.strip():
        where.append(or_(ChecklistTemplate.equipment_name.ilike(_like(q), escape="\\"), ChecklistTemplate.source_id.ilike(_like(q), escape="\\")))
    if category.strip():
        where.append(ChecklistTemplate.category == category.strip())
    if equipment_type.strip():
        where.append(ChecklistTemplate.equipment_type_id.in_(select(EquipmentType.id).where(EquipmentType.code == equipment_type.strip().lower())))
    if active is not None:
        where.append(ChecklistTemplate.is_active.is_(active))
    counts = dict(db.execute(select(ChecklistItem.template_id, func.count()).where(ChecklistItem.is_active).group_by(ChecklistItem.template_id)).all())
    templates = list(db.scalars(select(ChecklistTemplate).where(*where).options(selectinload(ChecklistTemplate.equipment_type))
                                .order_by(ChecklistTemplate.category, ChecklistTemplate.equipment_name, ChecklistTemplate.version.desc())))
    return {
        "total": db.scalar(select(func.count()).select_from(ChecklistTemplate)) or 0, "matching": len(templates),
        "parameters": sum(counts.get(t.id, 0) for t in templates),
        "categories": sorted({c for c in db.scalars(select(ChecklistTemplate.category).distinct()) if c}),
        "note": "Reference content, reusable for every operator. A checklist says what to inspect; it is not a record that an inspection took place.",
        "items": [template_row(t, counts.get(t.id, 0)) for t in templates],
    }


@router.get("/checklists/{template_id}", summary="One checklist with its parameters")
def checklist_details(db: Db, template_id: RecordId) -> dict[str, Any]:
    template = get_or_404(db, ChecklistTemplate, template_id, "checklist")
    return {**template_row(template), "items": [item_row(i) for i in template.items],
            "used_in_inspections": db.scalar(select(func.count(func.distinct(InspectionResult.run_id))).where(
                InspectionResult.checklist_item_id.in_(select(ChecklistItem.id).where(ChecklistItem.template_id == template.id)))) or 0,
            "history": audit_rows(db, "checklist", template.id)}


# ------------------------------------------------------------------------------------- defects and corrective actions

@router.get("/defects", summary="Defect register: search, filter and page")
def list_defects(
    db: Db, f: Common, state: Literal["", "open", "in_progress", "resolved", "closed"] = "", severity: Text = "",
    escalated: bool | None = None, sort: Literal["id", "severity", "site_id", "target_date"] = "id", order: Order = "desc",
    page: Page = 1, page_size: PageSize = 25,
) -> dict[str, Any]:
    total = db.scalar(select(func.count()).select_from(Defect)) or 0
    where = scope(Defect, f, text_columns=(Defect.description,))
    if state:
        where.append(in_states(Defect, st.DEFECT, state))
    if severity.strip():
        where.append(Defect.severity == severity.strip().capitalize())
    if escalated is not None:
        where.append(Defect.escalated.is_(escalated))
    matching = _count(db, select(Defect.id).where(*where))
    paging = _paged(matching, page, page_size)
    keys = {"id": [], "severity": [Defect.severity], "site_id": site_key_of(Defect), "target_date": [Defect.target_date]}[sort]
    defects = list(db.scalars(select(Defect).where(*where).order_by(*directed(keys + [Defect.id], order))
                              .options(selectinload(Defect.actions)).limit(page_size).offset((paging["page"] - 1) * page_size)))
    sites = {s.id: s for s in db.scalars(select(Site).where(Site.id.in_({d.site_id for d in defects})).options(selectinload(Site.region)))} if defects else {}
    assets = {a.id: a for a in db.scalars(select(Asset).where(Asset.id.in_({d.asset_id for d in defects if d.asset_id})).options(selectinload(Asset.equipment_type)))} if defects else {}
    orders = dict(db.execute(select(InspectionRun.id, InspectionRun.work_order_id).where(InspectionRun.id.in_({d.run_id for d in defects if d.run_id}))).all()) if defects else {}
    return {"total": total, **paging, "composition": composition(db, Defect, where), "items": [{
        **defect_row(d, sites.get(d.site_id), assets.get(d.asset_id)), "work_order_id": orders.get(d.run_id),
        "actions": {"total": len(d.actions), "open": sum(1 for a in d.actions if st.state(st.ACTION, a.status) in st.ACTION_OPEN)}} for d in defects]}


@router.get("/defects/{defect_id}", summary="One defect with its corrective actions and history")
def defect_details(db: Db, defect_id: RecordId) -> dict[str, Any]:
    defect = get_or_404(db, Defect, defect_id, "defect")
    technicians = {t.id: t for t in db.scalars(select(Technician))}
    result = db.get(InspectionResult, defect.result_id) if defect.result_id else None
    run = db.get(InspectionRun, defect.run_id) if defect.run_id else None
    return {
        **defect_row(defect, db.get(Site, defect.site_id), db.get(Asset, defect.asset_id) if defect.asset_id else None),
        "owner": person(technicians.get(defect.owner_technician_id)),
        "work_order": None if run is None else {"id": run.work_order_id, "reference": reference("WO", run.work_order)},
        "result": None if result is None else result_row(result),
        "actions": [action_row(a, technicians.get(a.technician_id)) for a in defect.actions],
        "files": [file_row(item) for item in db.scalars(select(EvidenceFile).where(
            or_((EvidenceFile.entity_type == "defect") & (EvidenceFile.entity_id == defect.id),
                (EvidenceFile.entity_type == "corrective_action") & EvidenceFile.entity_id.in_([a.id for a in defect.actions] or [0]))).order_by(EvidenceFile.id))],
        "disclosure": DISCLOSURE if defect.is_synthetic else None,
        "history": audit_rows(db, "defect", defect.id),
    }


@router.get("/corrective-actions", summary="Corrective action tracker: search, filter and page")
def list_actions(
    db: Db, f: Common, state: Literal["", "pending", "in_progress", "completed", "verified"] = "", overdue: bool | None = None,
    technician_id: OptionalId = None, sort: Literal["target_date", "id"] = "target_date", order: Order = "asc",
    page: Page = 1, page_size: PageSize = 25,
) -> dict[str, Any]:
    today = reference_date()
    total = db.scalar(select(func.count()).select_from(CorrectiveAction)) or 0
    inner = scope(Defect, {**f, "record_type": ""}, text_columns=(Defect.description,))
    where = [CorrectiveAction.defect_id.in_(select(Defect.id).where(*inner))] if inner else []
    if f["record_type"]:
        where.append(CorrectiveAction.is_synthetic.is_(f["record_type"] == "demonstration"))
    if state:
        where.append(in_states(CorrectiveAction, st.ACTION, state))
    if technician_id:
        where.append(CorrectiveAction.technician_id == technician_id)
    if overdue is not None:
        late = in_states(CorrectiveAction, st.ACTION, *st.ACTION_OPEN) & (CorrectiveAction.target_date < today)
        where.append(late if overdue else ~late)
    matching = _count(db, select(CorrectiveAction.id).where(*where))
    paging = _paged(matching, page, page_size)
    keys = {"target_date": [CorrectiveAction.target_date], "id": []}[sort]
    actions = list(db.scalars(select(CorrectiveAction).where(*where).order_by(*directed(keys + [CorrectiveAction.id], order))
                              .options(selectinload(CorrectiveAction.defect)).limit(page_size).offset((paging["page"] - 1) * page_size)))
    technicians = {t.id: t for t in db.scalars(select(Technician))}
    sites = {s.id: s for s in db.scalars(select(Site).where(Site.id.in_({a.defect.site_id for a in actions})).options(selectinload(Site.region)))} if actions else {}
    assets = {a.id: a for a in db.scalars(select(Asset).where(Asset.id.in_({a.defect.asset_id for a in actions if a.defect.asset_id})).options(selectinload(Asset.equipment_type)))} if actions else {}
    return {"total": total, **paging, "reference_date": iso(today), "composition": composition(db, CorrectiveAction, where), "items": [{
        **action_row(a, technicians.get(a.technician_id)),
        "is_overdue": bool(a.target_date and a.target_date < today and st.state(st.ACTION, a.status) in st.ACTION_OPEN),
        "defect": {"id": a.defect.id, "reference": reference("DEF", a.defect), "severity": a.defect.severity, "description": a.defect.description,
                   "state": st.state(st.DEFECT, a.defect.status)},
        "site": site_ref(sites.get(a.defect.site_id)), "asset": asset_ref(assets.get(a.defect.asset_id))} for a in actions]}


# -------------------------------------------------------------------------------------------------------- approvals

@router.get("/approvals", summary="Manager approval queue and decisions")
def list_approvals(
    db: Db, f: Common, decision: Literal["", "pending", "approved", "rejected", "returned"] = "pending", manager_id: OptionalId = None,
    order: Order = "desc", page: Page = 1, page_size: PageSize = 25,
) -> dict[str, Any]:
    total = db.scalar(select(func.count()).select_from(ManagerApproval)) or 0
    inner = scope(InspectionRun, {**f, "record_type": ""})
    where = [ManagerApproval.run_id.in_(select(InspectionRun.id).where(*inner))] if inner else []
    if f["record_type"]:
        where.append(ManagerApproval.is_synthetic.is_(f["record_type"] == "demonstration"))
    if decision:
        where.append(in_states(ManagerApproval, st.APPROVAL, decision, column=ManagerApproval.decision))
    if manager_id:
        where.append(ManagerApproval.manager_id == manager_id)
    matching = _count(db, select(ManagerApproval.id).where(*where))
    paging = _paged(matching, page, page_size)
    approvals = list(db.scalars(select(ManagerApproval).where(*where).order_by(*directed([ManagerApproval.id], order))
                                .limit(page_size).offset((paging["page"] - 1) * page_size)))
    runs = {r.id: r for r in db.scalars(select(InspectionRun).where(InspectionRun.id.in_({a.run_id for a in approvals}))
                                        .options(selectinload(InspectionRun.work_order)))} if approvals else {}
    sites = {s.id: s for s in db.scalars(select(Site).where(Site.id.in_({r.site_id for r in runs.values()})).options(selectinload(Site.region)))} if runs else {}
    assets = {a.id: a for a in db.scalars(select(Asset).where(Asset.id.in_({r.asset_id for r in runs.values() if r.asset_id})).options(selectinload(Asset.equipment_type)))} if runs else {}
    managers = {m.id: m for m in db.scalars(select(Manager))}
    technicians = {t.id: t for t in db.scalars(select(Technician))}
    fails = dict(db.execute(select(InspectionResult.run_id, func.count()).where(InspectionResult.run_id.in_(list(runs)), InspectionResult.result == "FAIL")
                            .group_by(InspectionResult.run_id)).all()) if runs else {}
    return {
        "total": total, **paging, "composition": composition(db, ManagerApproval, where),
        "note": "A work order counts as approved only when a manager has recorded that decision. An inspection or a report is not an approval.",
        "items": [{
            **approval_row(a, managers.get(a.manager_id)),
            "work_order": {"id": runs[a.run_id].work_order_id, "reference": reference("WO", runs[a.run_id].work_order),
                           "state": st.state(st.WORK_ORDER, runs[a.run_id].work_order.status)},
            "site": site_ref(sites.get(runs[a.run_id].site_id)), "asset": asset_ref(assets.get(runs[a.run_id].asset_id)),
            "technician": person(technicians.get(runs[a.run_id].technician_id)),
            "inspection_completed_at": iso(runs[a.run_id].completed_at), "failed_checks": fails.get(a.run_id, 0)} for a in approvals]}


# ------------------------------------------------------------------------------------------------------ technicians

def technician_figures(db: Session) -> dict[int, dict[str, int]]:
    figures: dict[int, dict[str, int]] = {}
    slot = lambda tid: figures.setdefault(tid, {"work_orders": 0, "open": 0, "awaiting_approval": 0, "approved": 0, "rework": 0, "defects_found": 0, "actions_open": 0})  # noqa: E731
    for tid, status, n in db.execute(select(WorkOrder.technician_id, WorkOrder.status, func.count()).where(WorkOrder.technician_id.is_not(None))
                                     .group_by(WorkOrder.technician_id, WorkOrder.status)):
        name, row = st.state(st.WORK_ORDER, status), slot(tid)
        row["work_orders"] += n
        row["open"] += n if name in st.WORK_ORDER_OPEN else 0
        row["awaiting_approval"] += n if name == "pending_approval" else 0
        row["approved"] += n if name == "approved" else 0
        row["rework"] += n if name == "rework" else 0
    for tid, n in db.execute(select(InspectionRun.technician_id, func.count()).join(Defect, Defect.run_id == InspectionRun.id)
                             .where(InspectionRun.technician_id.is_not(None)).group_by(InspectionRun.technician_id)):
        slot(tid)["defects_found"] += n
    for tid, n in db.execute(select(CorrectiveAction.technician_id, func.count()).where(
            CorrectiveAction.technician_id.is_not(None), in_states(CorrectiveAction, st.ACTION, *st.ACTION_OPEN)).group_by(CorrectiveAction.technician_id)):
        slot(tid)["actions_open"] += n
    return figures


def technician_row(t: Technician, figures: dict[str, int] | None) -> dict[str, Any]:
    return {"id": t.id, "reference": reference("TEC", t), "name": t.name, "region": t.region_name,
            "authorisation_status": t.authorisation_status, "skills": [s.strip() for s in (t.skills or "").split(",") if s.strip()],
            "is_active": t.is_active, "provenance": provenance(t),
            **(figures or {"work_orders": 0, "open": 0, "awaiting_approval": 0, "approved": 0, "rework": 0, "defects_found": 0, "actions_open": 0})}


@router.get("/technicians", summary="Technician directory with workload and results")
def list_technicians(db: Db, q: Text = "", region: Text = "", active: bool | None = None) -> dict[str, Any]:
    where = []
    if q.strip():
        where.append(Technician.name.ilike(_like(q), escape="\\"))
    if region.strip():
        where.append(Technician.region_name == region.strip())
    if active is not None:
        where.append(Technician.is_active.is_(active))
    figures = technician_figures(db)
    technicians = list(db.scalars(select(Technician).where(*where).order_by(Technician.name)))
    return {
        "total": db.scalar(select(func.count()).select_from(Technician)) or 0, "matching": len(technicians),
        "composition": composition(db, Technician, where),
        "unassigned_open_work_orders": db.scalar(select(func.count()).select_from(WorkOrder).where(
            WorkOrder.technician_id.is_(None), in_states(WorkOrder, st.WORK_ORDER, *st.WORK_ORDER_OPEN))) or 0,
        "managers": [{**person(m), "approval_role": m.approval_role, "provenance": provenance(m),
                      "decisions": db.scalar(select(func.count()).select_from(ManagerApproval).where(
                          ManagerApproval.manager_id == m.id, ManagerApproval.decided_at.is_not(None))) or 0}
                     for m in db.scalars(select(Manager).order_by(Manager.name))],
        "items": [technician_row(t, figures.get(t.id)) for t in technicians],
    }


@router.get("/technicians/{technician_id}", summary="One technician: workload, recent work and assignment history")
def technician_details(db: Db, technician_id: RecordId) -> dict[str, Any]:
    technician = get_or_404(db, Technician, technician_id, "technician")
    recent = db.scalars(select(WorkOrder).where(WorkOrder.technician_id == technician.id).order_by(WorkOrder.planned_date.desc(), WorkOrder.id.desc())
                        .options(_SITE(WorkOrder.site), _ASSET(WorkOrder.asset), selectinload(WorkOrder.technician)).limit(15))
    assignments = db.scalars(select(WorkOrderAssignment).where(or_(WorkOrderAssignment.technician_id == technician.id,
                                                                    WorkOrderAssignment.previous_technician_id == technician.id))
                             .order_by(WorkOrderAssignment.id.desc()).limit(25))
    names = dict(db.execute(select(Technician.id, Technician.name)).all())
    return {
        **technician_row(technician, technician_figures(db).get(technician.id)),
        "disclosure": DISCLOSURE if technician.is_synthetic else None,
        "recent_work_orders": [order_row(o) for o in recent],
        "assignments": [{"work_order_id": a.work_order_id, "to": names.get(a.technician_id), "from": names.get(a.previous_technician_id),
                         "assigned_by": a.assigned_by_name, "reason": a.reason, "at": iso(a.assigned_at)} for a in assignments],
        "history": audit_rows(db, "technician", technician.id),
    }


# ----------------------------------------------------------------------------------- maintenance of a site or an asset

def _summary(db: Session, column_of, value: int) -> dict[str, Any]:
    """Maintenance recorded against one site or one asset. ``column_of(model)`` is the column that names it."""
    today = reference_date()
    sched = [column_of(MaintenanceSchedule) == value]
    orders = [column_of(WorkOrder) == value]
    defects = [column_of(Defect) == value]
    waiting = in_states(MaintenanceSchedule, st.SCHEDULE, "planned", "work_order_raised")
    count = lambda model, where: db.scalar(select(func.count()).select_from(model).where(*where)) or 0  # noqa: E731
    parts = {"schedules": composition(db, MaintenanceSchedule, sched), "work_orders": composition(db, WorkOrder, orders),
             "defects": composition(db, Defect, defects)}
    recent = db.scalars(select(WorkOrder).where(*orders).order_by(WorkOrder.planned_date.desc(), WorkOrder.id.desc())
                        .options(_SITE(WorkOrder.site), _ASSET(WorkOrder.asset), selectinload(WorkOrder.technician)).limit(10))
    upcoming = list(db.scalars(select(MaintenanceSchedule).where(*sched, waiting).order_by(MaintenanceSchedule.due_date, MaintenanceSchedule.id)
                               .options(_SITE(MaintenanceSchedule.site), _ASSET(MaintenanceSchedule.asset)).limit(10)))
    raised = orders_of(db, [s.id for s in upcoming])
    open_defects = list(db.scalars(select(Defect).where(*defects, in_states(Defect, st.DEFECT, *st.DEFECT_OPEN)).order_by(Defect.id.desc()).limit(10)))
    assets = {a.id: a for a in db.scalars(select(Asset).where(Asset.id.in_({d.asset_id for d in open_defects if d.asset_id})).options(selectinload(Asset.equipment_type)))} if open_defects else {}
    has_any = any(sum(part.values()) for part in parts.values())
    return {
        "reference_date": iso(today), "composition": parts, "has_records": has_any,
        "disclosure": DISCLOSURE if any(part["demonstration"] for part in parts.values()) else None,
        "schedules": {"total": count(MaintenanceSchedule, sched), "by_state": by_state(db, MaintenanceSchedule, st.SCHEDULE, sched),
                      "overdue": count(MaintenanceSchedule, sched + [waiting, MaintenanceSchedule.due_date < today]),
                      "next_due": iso(db.scalar(select(func.min(MaintenanceSchedule.due_date)).where(*sched, waiting, MaintenanceSchedule.due_date >= today))),
                      "last_completed": iso(db.scalar(select(func.max(MaintenanceSchedule.due_date)).where(*sched, in_states(MaintenanceSchedule, st.SCHEDULE, "completed"))))},
        "work_orders": {"total": count(WorkOrder, orders), "by_state": by_state(db, WorkOrder, st.WORK_ORDER, orders)},
        "inspections": {"total": count(InspectionRun, [column_of(InspectionRun) == value])},
        "defects": {"total": count(Defect, defects), "open": count(Defect, defects + [in_states(Defect, st.DEFECT, *st.DEFECT_OPEN)]),
                    "by_state": by_state(db, Defect, st.DEFECT, defects)},
        "corrective_actions": {"open": count(CorrectiveAction, [CorrectiveAction.defect_id.in_(select(Defect.id).where(*defects)),
                                                                in_states(CorrectiveAction, st.ACTION, *st.ACTION_OPEN)])},
        "manual_entries": count(ManualMaintenanceEntry, [column_of(ManualMaintenanceEntry) == value]),
        "recent_work_orders": [order_row(o) for o in recent],
        "upcoming_schedules": [schedule_row(s, raised.get(s.id), today) for s in upcoming],
        "open_defects": [defect_row(d, None, assets.get(d.asset_id)) for d in open_defects],
    }


@router.get("/sites/{site_id}/summary", summary="Maintenance of one site: schedule, work orders, open defects")
def site_summary(db: Db, site_id: RecordId) -> dict[str, Any]:
    site = get_or_404(db, Site, site_id, "site")
    summary = _summary(db, lambda model: model.site_id, site.id)
    by_asset = db.execute(
        select(Asset.id, func.count(WorkOrder.id)).join(WorkOrder, WorkOrder.asset_id == Asset.id).where(Asset.site_id == site.id).group_by(Asset.id)).all()
    return {"site": _site_ref(site), **summary, "assets_with_maintenance": len(by_asset),
            # Maintenance records concern demonstration equipment unless work was recorded against a source inventory asset.
            "note": None if not summary["disclosure"] else
            "Maintenance shown for this site was generated for demonstration equipment. It is not the maintenance history of the site's source inventory equipment."}


@router.get("/assets/{asset_id}/summary", summary="Maintenance of one asset: schedule, checklist, work orders, defects")
def asset_summary(db: Db, asset_id: RecordId) -> dict[str, Any]:
    asset = get_or_404(db, Asset, asset_id, "equipment asset")
    template = template_for_asset(db, asset)
    return {"asset": asset_ref(asset), **_summary(db, lambda model: model.asset_id, asset.id),
            "checklist": None if template is None else {**template_row(template), "items": [item_row(i) for i in template.items if i.is_active]}}


# ------------------------------------------------------------------------------------------------------- audit trail

@router.get("/audit", summary="Audit trail: changes made in the application, newest first")
def audit_trail(db: Db, entity_type: Text = "", entity_id: OptionalId = None, page: Page = 1, page_size: PageSize = 25) -> dict[str, Any]:
    where = []
    if entity_type.strip():
        where.append(AuditEvent.entity_type == entity_type.strip())
    if entity_id:
        where.append(AuditEvent.entity_id == entity_id)
    matching = _count(db, select(AuditEvent.id).where(*where))
    paging = _paged(matching, page, page_size)
    events = db.scalars(select(AuditEvent).where(*where).order_by(AuditEvent.id.desc()).limit(page_size).offset((paging["page"] - 1) * page_size))
    return {**paging, "items": [audit_row(e) for e in events]}
