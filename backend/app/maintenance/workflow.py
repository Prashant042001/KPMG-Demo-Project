"""Maintenance workflow: the endpoints of ``/api/maintenance`` that change records.

    schedule ── work order ── assignment ── inspection (checklist results) ── submission ── manager decision
                                                └─ defect ── corrective action ── verification
                                                └─ evidence files

Rules that hold everywhere:

* Every change names the acting user (see ``access``), is allowed only to the right role and in the right state, and
  leaves an audit record with the value before and after. A request is one transaction: it is saved whole or not at all.
* A record made here is a demonstration record when the asset it concerns is a demonstration asset, and an
  operational record otherwise. Nothing here turns a demonstration record into an operational one.
* A work order is approved only by a manager's recorded decision.
* Nothing is deleted. Work that will not be done is cancelled, with a reason.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import re
import uuid
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import Depends, File, Form, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.inventory.api import RecordId
from app.inventory.models import Asset, EquipmentType, Site
from app.maintenance import states as st
from app.maintenance.access import ConflictError, InvalidError, NotFoundError, NotPermittedError, audit, require, user_ref
from app.maintenance.api import (
    Db, get_or_404, in_states, latest_run, policy_row, reference, reference_date, router, template_for, template_for_asset,
)
from app.maintenance.models import (
    AppUser, ChecklistItem, ChecklistTemplate, CorrectiveAction, Defect, EvidenceFile, InspectionResult, InspectionRun,
    MaintenancePolicy, MaintenanceReport, MaintenanceSchedule, Manager, ManagerApproval, ROLES, Technician, WorkOrder,
    WorkOrderAssignment,
)

Id = Annotated[int, Field(ge=1, le=2**31 - 1)]
Short = Annotated[str, Field(max_length=200)]
Long = Annotated[str, Field(max_length=4000)]
Reason = Annotated[str, Field(min_length=3, max_length=2000)]

Anyone = Annotated[AppUser, Depends(require("technician", "manager"))]
ManagerUser = Annotated[AppUser, Depends(require("manager"))]
Admin = Annotated[AppUser, Depends(require())]


def now() -> dt.datetime:
    return dt.datetime.now().replace(microsecond=0)


def clean(text: str | None) -> str | None:
    text = (text or "").strip()
    return text or None


def saved(db: Session, record, **extra) -> dict[str, Any]:
    db.commit()
    return {"id": record.id, **extra}


def state_of(order: WorkOrder) -> str:
    return st.state(st.WORK_ORDER, order.status)


def expect(order: WorkOrder, *states: str) -> None:
    if state_of(order) not in states:
        raise ConflictError(f"The work order is {state_of(order).replace('_', ' ')}; this needs it to be {' or '.join(s.replace('_', ' ') for s in states)}.")


def own_work(user: AppUser, order: WorkOrder) -> None:
    """A technician acts only on work assigned to them."""
    if user.role == "technician" and (user.technician_id is None or user.technician_id != order.technician_id):
        raise NotPermittedError("The work order is assigned to another technician.")


def technician(db: Session, technician_id: int | None) -> Technician | None:
    if technician_id is None:
        return None
    found = db.get(Technician, technician_id)
    if found is None or not found.is_active:
        raise InvalidError("The technician was not found or is not active.")
    return found


def site_and_asset(db: Session, site_id: int, asset_id: int | None) -> tuple[Site, Asset | None]:
    site = db.get(Site, site_id)
    if site is None:
        raise InvalidError("The site was not found.")
    asset = db.get(Asset, asset_id) if asset_id else None
    if asset_id and (asset is None or asset.site_id != site.id):
        raise InvalidError("The equipment asset was not found at that site.")
    return site, asset


# -------------------------------------------------------------------------------------------------------- policies

class PolicyUpdate(BaseModel):
    frequency: Literal["daily", "weekly", "monthly", "quarterly", "half_yearly", "annual"] | None = None
    lead_days: Annotated[int, Field(ge=0, le=365)] | None = None
    state: Literal["draft", "approved", "retired"] | None = None
    comment: Long = ""


@router.post("/policies/{policy_id}/update", summary="Set a policy's frequency or approve it (manager)")
def update_policy(db: Db, user: ManagerUser, policy_id: RecordId, body: PolicyUpdate) -> dict[str, Any]:
    policy = get_or_404(db, MaintenancePolicy, policy_id, "policy")
    before = policy_row(policy)
    if body.frequency is not None:
        policy.frequency = body.frequency
    if body.lead_days is not None:
        policy.lead_days = body.lead_days
    if body.state is not None and body.state != before["state"]:
        policy.status = body.state
    after = policy_row(policy)
    changed = {k: [before[k], after[k]] for k in ("frequency", "lead_days", "state") if before[k] != after[k]}
    if not changed:
        raise InvalidError("Nothing to change.")
    audit(db, user, "policy", policy.id, "updated", before=before["state"], after=after["state"], comment=body.comment, details=changed)
    return saved(db, policy, policy=after)


# -------------------------------------------------------------------------------------------------------- schedules

class ScheduleCreate(BaseModel):
    site_id: Id
    asset_id: Id
    due_date: dt.date
    frequency: Literal["daily", "weekly", "monthly", "quarterly", "half_yearly", "annual"] | None = None
    maintenance_type: Short = "PREVENTIVE_VISUAL"
    technician_id: Id | None = None
    note: Long = ""


def policy_of(db: Session, asset: Asset) -> MaintenancePolicy | None:
    """The policy for the asset's kind of equipment: the one its checklist is under, else any for its equipment type."""
    template = template_for_asset(db, asset)
    policies = list(db.scalars(select(MaintenancePolicy).where(MaintenancePolicy.equipment_type_id == asset.equipment_type_id).order_by(MaintenancePolicy.id)))
    for policy in policies:
        if template is not None and policy.template_id == template.id:
            return policy
    return policies[0] if policies else None


@router.post("/schedules", status_code=201, summary="Plan maintenance for an asset (manager)")
def create_schedule(db: Db, user: ManagerUser, body: ScheduleCreate) -> dict[str, Any]:
    site, asset = site_and_asset(db, body.site_id, body.asset_id)
    technician(db, body.technician_id)
    policy = policy_of(db, asset)
    schedule = MaintenanceSchedule(
        site_id=site.id, asset_id=asset.id, due_date=body.due_date, maintenance_type=clean(body.maintenance_type) or "PREVENTIVE_VISUAL",
        status="planned", frequency=body.frequency or (policy and (policy.frequency or st.frequency_code(policy.routine_frequency))),
        policy_id=policy.id if policy else None, technician_id=body.technician_id, note=clean(body.note), is_synthetic=asset.is_synthetic)
    db.add(schedule)
    db.flush()
    audit(db, user, "schedule", schedule.id, "created", after="planned", details={"due_date": body.due_date.isoformat()})
    return saved(db, schedule, reference=reference("SCH", schedule))


class ScheduleUpdate(BaseModel):
    due_date: dt.date | None = None
    frequency: Literal["daily", "weekly", "monthly", "quarterly", "half_yearly", "annual"] | None = None
    technician_id: Id | None = None
    note: Long | None = None
    reason: Reason


def waiting(schedule: MaintenanceSchedule) -> None:
    name = st.state(st.SCHEDULE, schedule.status)
    if name != "planned":
        raise ConflictError(f"The schedule is {name.replace('_', ' ')}; only a planned schedule can be changed.")


@router.post("/schedules/{schedule_id}/update", summary="Change a planned schedule (manager); the reason is kept")
def update_schedule(db: Db, user: ManagerUser, schedule_id: RecordId, body: ScheduleUpdate) -> dict[str, Any]:
    schedule = get_or_404(db, MaintenanceSchedule, schedule_id, "schedule")
    waiting(schedule)
    technician(db, body.technician_id)
    changed: dict[str, list] = {}
    for field in ("due_date", "frequency", "technician_id", "note"):
        value = getattr(body, field)
        if value is not None and value != getattr(schedule, field):
            changed[field] = [str(getattr(schedule, field)) if getattr(schedule, field) is not None else None, str(value)]
            setattr(schedule, field, value)
    if not changed:
        raise InvalidError("Nothing to change.")
    audit(db, user, "schedule", schedule.id, "updated", comment=body.reason, details=changed)
    return saved(db, schedule)


class ReasonBody(BaseModel):
    reason: Reason


@router.post("/schedules/{schedule_id}/cancel", summary="Cancel a planned schedule (manager); the reason is kept")
def cancel_schedule(db: Db, user: ManagerUser, schedule_id: RecordId, body: ReasonBody) -> dict[str, Any]:
    schedule = get_or_404(db, MaintenanceSchedule, schedule_id, "schedule")
    waiting(schedule)
    audit(db, user, "schedule", schedule.id, "cancelled", before=schedule.status, after="cancelled", comment=body.reason)
    schedule.status = "cancelled"
    return saved(db, schedule)


PRIORITY_OF = {"Critical": "P1", "High": "P2", "Medium": "P3", "Low": "P4"}


def raise_order(db: Session, user: AppUser, schedule: MaintenanceSchedule, technician_id: int | None, priority: str | None = None) -> WorkOrder:
    asset = schedule.asset
    policy = db.get(MaintenancePolicy, schedule.policy_id) if schedule.policy_id else (policy_of(db, asset) if asset else None)
    template = template_for_asset(db, asset)
    order = WorkOrder(
        schedule_id=schedule.id, site_id=schedule.site_id, asset_id=schedule.asset_id, technician_id=technician_id,
        work_type="PREVENTIVE_MAINTENANCE", priority=priority or PRIORITY_OF.get((policy.criticality if policy else "") or "", "P3"),
        planned_date=schedule.due_date, due_date=schedule.due_date, status="assigned" if technician_id else "open",
        template_id=template.id if template else None, description=f"Preventive maintenance raised from schedule {reference('SCH', schedule)}.",
        created_by_name=user.name, is_synthetic=schedule.is_synthetic)
    db.add(order)
    db.flush()
    audit(db, user, "schedule", schedule.id, "work_order_raised", before=schedule.status, after="work_order_raised",
          details={"work_order": reference("WO", order)})
    schedule.status = "work_order_raised"
    audit(db, user, "work_order", order.id, "created", after=order.status, details={"schedule": reference("SCH", schedule)})
    if technician_id:
        db.add(WorkOrderAssignment(work_order_id=order.id, technician_id=technician_id, assigned_by_name=user.name, reason="Assigned when raised."))
    return order


class RaiseOrder(BaseModel):
    technician_id: Id | None = None
    priority: Literal["P1", "P2", "P3", "P4"] | None = None


@router.post("/schedules/{schedule_id}/work-order", status_code=201, summary="Raise the work order of a planned schedule (manager)")
def schedule_work_order(db: Db, user: ManagerUser, schedule_id: RecordId, body: RaiseOrder) -> dict[str, Any]:
    schedule = get_or_404(db, MaintenanceSchedule, schedule_id, "schedule")
    waiting(schedule)
    if db.scalar(select(WorkOrder.id).where(WorkOrder.schedule_id == schedule.id).limit(1)):
        raise ConflictError("The schedule already has a work order.")
    technician(db, body.technician_id)
    order = raise_order(db, user, schedule, body.technician_id or schedule.technician_id, body.priority)
    return saved(db, order, reference=reference("WO", order))


class Generate(BaseModel):
    horizon_days: Annotated[int, Field(ge=0, le=365)] = 14
    limit: Annotated[int, Field(ge=1, le=2000)] = 200


@router.post("/schedules/generate", summary="Raise work orders for planned schedules that fall due, under approved policies only (manager)")
def generate_work_orders(db: Db, user: ManagerUser, body: Generate) -> dict[str, Any]:
    """Planned schedules due on or before the reference date plus the horizon, without a work order. A schedule is
    used only when the policy for its equipment is approved; the rest are counted and left as they are."""
    until = reference_date() + dt.timedelta(days=body.horizon_days)
    approved = {p.id: p for p in db.scalars(select(MaintenancePolicy).where(in_states(MaintenancePolicy, st.POLICY, "approved")))}
    types = {p.equipment_type_id for p in approved.values()}
    due = [in_states(MaintenanceSchedule, st.SCHEDULE, "planned"), MaintenanceSchedule.due_date <= until,
           MaintenanceSchedule.id.not_in(select(WorkOrder.schedule_id).where(WorkOrder.schedule_id.is_not(None)))]
    eligible = db.scalar(select(func.count()).select_from(MaintenanceSchedule).where(*due)) or 0
    covered = [MaintenanceSchedule.asset_id.in_(select(Asset.id).where(Asset.equipment_type_id.in_(types)))] if types else [MaintenanceSchedule.id < 0]
    under_policy = db.scalar(select(func.count()).select_from(MaintenanceSchedule).where(*due, *covered)) or 0
    schedules = list(db.scalars(select(MaintenanceSchedule).where(*due, *covered).order_by(MaintenanceSchedule.due_date, MaintenanceSchedule.id).limit(body.limit)))
    raised = 0
    for schedule in schedules:
        policy = policy_of(db, schedule.asset)
        if policy is None or policy.id not in approved:
            continue
        raise_order(db, user, schedule, schedule.technician_id)
        raised += 1
    db.commit()
    return {"until": until.isoformat(), "due_without_work_order": eligible, "under_an_approved_policy": under_policy, "raised": raised,
            "not_raised_no_approved_policy": eligible - under_policy, "approved_policies": len(approved)}


# ------------------------------------------------------------------------------------------------------ work orders

class OrderCreate(BaseModel):
    site_id: Id
    asset_id: Id | None = None
    work_type: Literal["PREVENTIVE_MAINTENANCE", "CORRECTIVE_MAINTENANCE", "INSPECTION"] = "PREVENTIVE_MAINTENANCE"
    priority: Literal["P1", "P2", "P3", "P4"] = "P3"
    planned_date: dt.date
    due_date: dt.date | None = None
    description: Long = ""
    technician_id: Id | None = None
    template_id: Id | None = None


@router.post("/work-orders", status_code=201, summary="Create a work order (manager)")
def create_work_order(db: Db, user: ManagerUser, body: OrderCreate) -> dict[str, Any]:
    site, asset = site_and_asset(db, body.site_id, body.asset_id)
    technician(db, body.technician_id)
    if body.due_date and body.due_date < body.planned_date:
        raise InvalidError("The due date is before the planned date.")
    template = db.get(ChecklistTemplate, body.template_id) if body.template_id else template_for_asset(db, asset)
    if body.template_id and (template is None or not template.is_active):
        raise InvalidError("The checklist was not found or is not active.")
    if template is not None and asset is not None and template.equipment_type_id not in (None, asset.equipment_type_id):
        raise InvalidError("The checklist is for another kind of equipment.")
    order = WorkOrder(
        site_id=site.id, asset_id=asset.id if asset else None, technician_id=body.technician_id, work_type=body.work_type,
        priority=body.priority, planned_date=body.planned_date, due_date=body.due_date or body.planned_date,
        status="assigned" if body.technician_id else "open", template_id=template.id if template else None,
        description=clean(body.description), created_by_name=user.name, is_synthetic=bool(asset and asset.is_synthetic))
    db.add(order)
    db.flush()
    audit(db, user, "work_order", order.id, "created", after=order.status)
    if body.technician_id:
        db.add(WorkOrderAssignment(work_order_id=order.id, technician_id=body.technician_id, assigned_by_name=user.name, reason="Assigned when created."))
    return saved(db, order, reference=reference("WO", order))


class Assign(BaseModel):
    technician_id: Id
    reason: Long = ""


@router.post("/work-orders/{order_id}/assign", summary="Assign or reassign a work order (manager)")
def assign_work_order(db: Db, user: ManagerUser, order_id: RecordId, body: Assign) -> dict[str, Any]:
    order = get_or_404(db, WorkOrder, order_id, "work order")
    expect(order, "open", "assigned", "in_progress", "rework")
    new = technician(db, body.technician_id)
    if order.technician_id == new.id:
        raise InvalidError("The work order is already assigned to that technician.")
    if order.technician_id and not clean(body.reason):
        raise InvalidError("Give the reason for the reassignment.")
    previous = db.get(Technician, order.technician_id) if order.technician_id else None
    db.add(WorkOrderAssignment(work_order_id=order.id, technician_id=new.id, previous_technician_id=order.technician_id,
                               assigned_by_name=user.name, reason=clean(body.reason)))
    audit(db, user, "work_order", order.id, "reassigned" if previous else "assigned", before=previous.name if previous else None,
          after=new.name, comment=body.reason)
    order.technician_id = new.id
    if state_of(order) == "open":
        order.status = "assigned"
    run = latest_run(db, order)
    if run is not None and st.state(st.INSPECTION, run.status) in ("in_progress", "rework"):
        run.technician_id = new.id
    return saved(db, order)


@router.post("/work-orders/{order_id}/start", summary="Start work: opens the inspection (assigned technician)")
def start_work_order(db: Db, user: Anyone, order_id: RecordId) -> dict[str, Any]:
    order = get_or_404(db, WorkOrder, order_id, "work order")
    own_work(user, order)
    expect(order, "assigned", "rework", *(("open",) if user.role == "administrator" else ()))
    if order.technician_id is None:
        raise ConflictError("Assign the work order to a technician first.")
    run = latest_run(db, order)
    if run is None or st.state(st.INSPECTION, run.status) not in ("rework", "in_progress"):
        run = InspectionRun(work_order_id=order.id, site_id=order.site_id, asset_id=order.asset_id, technician_id=order.technician_id,
                            started_at=now(), status="in_progress", is_synthetic=order.is_synthetic)
        db.add(run)
    else:
        run.status = "in_progress"
        run.started_at = run.started_at or now()
    audit(db, user, "work_order", order.id, "started", before=order.status, after="in_progress")
    order.status = "in_progress"
    order.started_at = order.started_at or now()
    return saved(db, order)


class ResultIn(BaseModel):
    checklist_item_id: Id
    result: Literal["PASS", "FAIL", "NA"]
    measured_value: Annotated[str, Field(max_length=120)] = ""
    comments: Long = ""


class InspectionIn(BaseModel):
    results: Annotated[list[ResultIn], Field(max_length=200)]
    comments: Long | None = None


def working_run(db: Session, order: WorkOrder) -> InspectionRun:
    run = latest_run(db, order)
    if run is None or st.state(st.INSPECTION, run.status) != "in_progress":
        raise ConflictError("The work order has no inspection in progress.")
    return run


@router.post("/work-orders/{order_id}/inspection", summary="Record checklist results while the work is in progress (assigned technician)")
def save_inspection(db: Db, user: Anyone, order_id: RecordId, body: InspectionIn) -> dict[str, Any]:
    order = get_or_404(db, WorkOrder, order_id, "work order")
    own_work(user, order)
    expect(order, "in_progress")
    run = working_run(db, order)
    template = template_for(db, order, run)
    items = {i.id: i for i in (template.items if template else [])}
    existing = {r.checklist_item_id: r for r in db.scalars(select(InspectionResult).where(InspectionResult.run_id == run.id))}
    changed = []
    for entry in body.results:
        item = items.get(entry.checklist_item_id)
        if item is None:
            raise InvalidError("A result names a check that is not on this work order's checklist.")
        measured = clean(entry.measured_value)
        if item.response_type == "measurement" and entry.result != "NA" and measured is None:
            raise InvalidError(f"'{item.parameter}' needs a measured value.")
        record = existing.get(item.id)
        if record is None:
            record = InspectionResult(run_id=run.id, checklist_item_id=item.id, parameter=item.parameter, is_synthetic=run.is_synthetic)
            db.add(record)
            existing[item.id] = record
        if (record.result, record.measured_value, record.comments) != (entry.result, measured, clean(entry.comments)):
            changed.append({"check": item.parameter, "from": record.result, "to": entry.result})
        record.result, record.measured_value, record.comments = entry.result, measured, clean(entry.comments)
    if body.comments is not None:
        run.comments = clean(body.comments)
    if changed:
        audit(db, user, "work_order", order.id, "inspection_recorded", details={"results": changed[:50]})
    return saved(db, order, recorded=len(body.results))


def summarise(db: Session, run: InspectionRun) -> str:
    tally = dict(db.execute(select(InspectionResult.result, func.count()).where(InspectionResult.run_id == run.id).group_by(InspectionResult.result)).all())
    defects = db.scalar(select(func.count()).select_from(Defect).where(Defect.run_id == run.id)) or 0
    total = sum(tally.values())
    return (f"{total} checks recorded: {tally.get('PASS', 0)} passed, {tally.get('FAIL', 0)} failed, {tally.get('NA', 0)} not applicable. "
            f"{defects} defect{'s' if defects != 1 else ''} raised.")


@router.post("/work-orders/{order_id}/submit", summary="Submit the inspection for manager approval (assigned technician)")
def submit_work_order(db: Db, user: Anyone, order_id: RecordId) -> dict[str, Any]:
    order = get_or_404(db, WorkOrder, order_id, "work order")
    own_work(user, order)
    expect(order, "in_progress")
    run = working_run(db, order)
    template = template_for(db, order, run)
    results = {r.checklist_item_id: r for r in db.scalars(select(InspectionResult).where(InspectionResult.run_id == run.id))}
    problems = []
    for item in (template.items if template else []):
        if not item.is_active:
            continue
        record = results.get(item.id)
        if item.is_mandatory and (record is None or not record.result):
            problems.append(f"No result for '{item.parameter}'.")
        elif record is not None and record.result == "FAIL" and not record.comments:
            problems.append(f"'{item.parameter}' failed: add an observation.")
    if template is None or not results:
        problems.append("No checklist results are recorded.")
    if problems:
        raise InvalidError("The inspection is not complete.", details=problems)
    stamp = now()
    run.status, run.completed_at = "submitted", stamp
    audit(db, user, "work_order", order.id, "submitted_for_approval", before=order.status, after="pending_approval")
    order.status, order.completed_at = "pending_approval", stamp
    db.add(ManagerApproval(run_id=run.id, decision="pending", submitted_by_name=user.name, submitted_at=stamp, is_synthetic=run.is_synthetic))
    db.flush()
    report = db.scalars(select(MaintenanceReport).where(MaintenanceReport.work_order_id == order.id).order_by(MaintenanceReport.id.desc()).limit(1)).first()
    if report is None:
        report = MaintenanceReport(work_order_id=order.id, run_id=run.id, site_id=order.site_id, asset_id=order.asset_id, is_synthetic=run.is_synthetic, status="draft")
        db.add(report)
    report.run_id, report.generated_on, report.summary, report.status = run.id, stamp.date(), summarise(db, run), "draft"
    return saved(db, order)


class Decision(BaseModel):
    decision: Literal["approved", "rejected", "returned"]
    comments: Long = ""
    rejection_reason: Long = ""


@router.post("/work-orders/{order_id}/decision", summary="Approve, reject or return a submitted work order (manager)")
def decide_work_order(db: Db, user: ManagerUser, order_id: RecordId, body: Decision) -> dict[str, Any]:
    order = get_or_404(db, WorkOrder, order_id, "work order")
    expect(order, "pending_approval")
    run = latest_run(db, order)
    if run is None:
        raise ConflictError("The work order has no inspection to decide on.")
    reason = clean(body.rejection_reason)
    if body.decision != "approved" and reason is None:
        raise InvalidError("Give the reason for rejecting or returning the work order.")
    approval = db.scalars(select(ManagerApproval).where(ManagerApproval.run_id == run.id, in_states(ManagerApproval, st.APPROVAL, "pending", column=ManagerApproval.decision))
                          .order_by(ManagerApproval.id.desc()).limit(1)).first()
    if approval is None:
        approval = ManagerApproval(run_id=run.id, decision="pending", is_synthetic=run.is_synthetic)
        db.add(approval)
    manager = db.get(Manager, user.manager_id) if user.manager_id else None
    stamp = now()
    # The manager who decides is recorded; an administrator deciding leaves the assigned approver and is named in the audit trail.
    approval.decision, approval.decided_at, approval.manager_id = body.decision, stamp, manager.id if manager else approval.manager_id
    approval.comments, approval.rejection_reason = clean(body.comments), reason
    new_state = {"approved": "approved", "rejected": "rejected", "returned": "rework"}[body.decision]
    audit(db, user, "work_order", order.id, f"decision_{body.decision}", before=order.status, after=new_state,
          comment=reason or clean(body.comments), details={"decided_by": user.name})
    order.status = new_state
    run.status = new_state
    report = db.scalars(select(MaintenanceReport).where(MaintenanceReport.work_order_id == order.id).order_by(MaintenanceReport.id.desc()).limit(1)).first()
    if report is not None and body.decision != "returned":
        report.status = "final" if body.decision == "approved" else "rejected"
    if body.decision == "approved" and order.schedule is not None:
        schedule = order.schedule
        schedule.status, schedule.last_completed_on = "completed", (run.completed_at or stamp).date()
        following = st.next_due(schedule.due_date or stamp.date(), schedule.frequency)
        later = db.scalar(select(MaintenanceSchedule.id).where(
            MaintenanceSchedule.asset_id == schedule.asset_id, MaintenanceSchedule.due_date > schedule.due_date,
            in_states(MaintenanceSchedule, st.SCHEDULE, "planned", "work_order_raised")).limit(1)) if schedule.due_date else None
        if following and not later:  # keep the cycle going when nothing later is planned for the asset
            db.add(MaintenanceSchedule(
                site_id=schedule.site_id, asset_id=schedule.asset_id, due_date=following, maintenance_type=schedule.maintenance_type,
                status="planned", frequency=schedule.frequency, policy_id=schedule.policy_id, technician_id=schedule.technician_id,
                last_completed_on=schedule.last_completed_on, is_synthetic=schedule.is_synthetic))
    return saved(db, order, state=new_state)


@router.post("/work-orders/{order_id}/cancel", summary="Cancel a work order that has not been submitted (manager); the reason is kept")
def cancel_work_order(db: Db, user: ManagerUser, order_id: RecordId, body: ReasonBody) -> dict[str, Any]:
    order = get_or_404(db, WorkOrder, order_id, "work order")
    expect(order, "open", "assigned", "in_progress", "rework")
    audit(db, user, "work_order", order.id, "cancelled", before=order.status, after="cancelled", comment=body.reason)
    order.status, order.remarks = "cancelled", body.reason
    if order.schedule is not None and st.state(st.SCHEDULE, order.schedule.status) == "work_order_raised":
        order.schedule.status = "planned"  # the maintenance is still due
    return saved(db, order)


# ---------------------------------------------------------------------------------------------------------- defects

class DefectCreate(BaseModel):
    result_id: Id | None = None
    work_order_id: Id | None = None
    site_id: Id | None = None
    asset_id: Id | None = None
    severity: Literal["Critical", "High", "Medium", "Low"] | None = None
    description: Long = ""
    recommended_action: Long = ""
    owner_technician_id: Id | None = None
    target_date: dt.date | None = None


@router.post("/defects", status_code=201, summary="Raise a defect, from a failed check or directly (technician on own work, or manager)")
def create_defect(db: Db, user: Anyone, body: DefectCreate) -> dict[str, Any]:
    run = item = result = None
    if body.result_id:
        result = db.get(InspectionResult, body.result_id)
        if result is None:
            raise InvalidError("The inspection result was not found.")
        if result.result != "FAIL":
            raise ConflictError("A defect is raised from a failed check; this check did not fail.")
        if db.scalar(select(Defect.id).where(Defect.result_id == result.id).limit(1)):
            raise ConflictError("A defect has already been raised from this check.")
        run = db.get(InspectionRun, result.run_id)
        item = db.get(ChecklistItem, result.checklist_item_id) if result.checklist_item_id else None
    elif body.work_order_id:
        run = latest_run(db, get_or_404(db, WorkOrder, body.work_order_id, "work order"))
    if run is not None:
        own_work(user, run.work_order)
        site_id, asset_id, synthetic = run.site_id, run.asset_id, run.is_synthetic
    else:
        if user.role == "technician":
            raise NotPermittedError("A technician raises defects from their own work orders.")
        if not body.site_id:
            raise InvalidError("Name the work order, the failed check or the site the defect concerns.")
        site, asset = site_and_asset(db, body.site_id, body.asset_id)
        site_id, asset_id, synthetic = site.id, asset.id if asset else None, bool(asset and asset.is_synthetic)
    description = clean(body.description) or (f"Failed check: {result.parameter}. {result.comments or ''}".strip() if result else None)
    if description is None:
        raise InvalidError("Describe the defect.")
    severity = body.severity or (item.risk_severity.capitalize() if item and (item.risk_severity or "").capitalize() in st.SEVERITIES else "Medium")
    technician(db, body.owner_technician_id)
    defect = Defect(
        site_id=site_id, asset_id=asset_id, run_id=run.id if run else None, result_id=result.id if result else None, severity=severity,
        description=description, recommended_action=clean(body.recommended_action) or (item.corrective_action if item else None),
        status="open", owner_technician_id=body.owner_technician_id or (run.technician_id if run else None),
        identified_on=reference_date() if run is None or run.completed_at is None else run.completed_at.date(),
        target_date=body.target_date, is_synthetic=synthetic)
    db.add(defect)
    db.flush()
    audit(db, user, "defect", defect.id, "raised", after="open", details={"severity": severity, "from_check": result.parameter if result else None})
    if run is not None:
        audit(db, user, "work_order", run.work_order_id, "defect_raised", details={"defect": reference("DEF", defect)})
    return saved(db, defect, reference=reference("DEF", defect))


class DefectUpdate(BaseModel):
    severity: Literal["Critical", "High", "Medium", "Low"] | None = None
    owner_technician_id: Id | None = None
    target_date: dt.date | None = None
    state: Literal["open", "in_progress", "resolved", "closed"] | None = None
    escalated: bool | None = None
    closure_note: Long | None = None
    comment: Long = ""


DEFECT_MOVES = {"open": ("in_progress", "resolved"), "in_progress": ("open", "resolved"), "resolved": ("in_progress", "closed"), "closed": ()}


@router.post("/defects/{defect_id}/update", summary="Update a defect: owner, target date, severity, escalation, progress and closure")
def update_defect(db: Db, user: Anyone, defect_id: RecordId, body: DefectUpdate) -> dict[str, Any]:
    defect = get_or_404(db, Defect, defect_id, "defect")
    current = st.state(st.DEFECT, defect.status)
    if current == "closed":
        raise ConflictError("The defect is closed.")
    if user.role == "technician" and user.technician_id not in (defect.owner_technician_id,):
        raise NotPermittedError("The defect is owned by another technician.")
    manager_only = body.severity is not None or body.owner_technician_id is not None or body.escalated is not None or body.state == "closed"
    if manager_only and user.role == "technician":
        raise NotPermittedError("Severity, owner, escalation and closure are for a manager.")
    technician(db, body.owner_technician_id)
    changed: dict[str, list] = {}

    def put(field: str, value) -> None:
        if value is not None and value != getattr(defect, field):
            changed[field] = [str(getattr(defect, field)) if getattr(defect, field) is not None else None, str(value)]
            setattr(defect, field, value)

    put("severity", body.severity)
    put("owner_technician_id", body.owner_technician_id)
    put("target_date", body.target_date)
    put("escalated", body.escalated)
    put("closure_note", clean(body.closure_note) if body.closure_note is not None else None)
    if body.state is not None and body.state != current:
        if body.state not in DEFECT_MOVES[current]:
            raise ConflictError(f"A defect that is {current.replace('_', ' ')} cannot be set to {body.state.replace('_', ' ')}.")
        if body.state == "closed":
            pending = [a for a in defect.actions if st.state(st.ACTION, a.status) in st.ACTION_OPEN]
            if pending:
                raise ConflictError("The defect has corrective actions that are not completed.")
            if not defect.closure_note:
                raise InvalidError("Add a closure note before closing the defect.")
            defect.closed_at = now()
        changed["state"] = [current, body.state]
        defect.status = body.state
    if not changed:
        raise InvalidError("Nothing to change.")
    action = "escalated" if changed.get("escalated") == ["False", "True"] else "closed" if body.state == "closed" else "updated"
    audit(db, user, "defect", defect.id, action, before=current, after=st.state(st.DEFECT, defect.status), comment=body.comment, details=changed)
    return saved(db, defect)


# ----------------------------------------------------------------------------------------------- corrective actions

class ActionCreate(BaseModel):
    defect_id: Id
    description: Annotated[str, Field(min_length=3, max_length=4000)]
    technician_id: Id | None = None
    target_date: dt.date | None = None


@router.post("/corrective-actions", status_code=201, summary="Add a corrective action to a defect (manager, or the defect's owner)")
def create_action(db: Db, user: Anyone, body: ActionCreate) -> dict[str, Any]:
    defect = get_or_404(db, Defect, body.defect_id, "defect")
    if st.state(st.DEFECT, defect.status) == "closed":
        raise ConflictError("The defect is closed.")
    if user.role == "technician" and user.technician_id != defect.owner_technician_id:
        raise NotPermittedError("The defect is owned by another technician.")
    technician(db, body.technician_id)
    action = CorrectiveAction(defect_id=defect.id, technician_id=body.technician_id or defect.owner_technician_id, target_date=body.target_date,
                              status="pending", description=body.description.strip(), is_synthetic=defect.is_synthetic)
    db.add(action)
    db.flush()
    audit(db, user, "corrective_action", action.id, "created", after="pending", details={"defect": reference("DEF", defect)})
    audit(db, user, "defect", defect.id, "corrective_action_added", details={"corrective_action": reference("CA", action)})
    if st.state(st.DEFECT, defect.status) == "open":
        defect.status = "in_progress"
    return saved(db, action, reference=reference("CA", action))


class ActionUpdate(BaseModel):
    state: Literal["pending", "in_progress", "completed"] | None = None
    progress_note: Long | None = None
    technician_id: Id | None = None
    target_date: dt.date | None = None
    description: Long | None = None


@router.post("/corrective-actions/{action_id}/update", summary="Record progress or completion of a corrective action")
def update_action(db: Db, user: Anyone, action_id: RecordId, body: ActionUpdate) -> dict[str, Any]:
    action = get_or_404(db, CorrectiveAction, action_id, "corrective action")
    current = st.state(st.ACTION, action.status)
    if current == "verified":
        raise ConflictError("The corrective action is verified and closed.")
    if user.role == "technician":
        if user.technician_id != action.technician_id:
            raise NotPermittedError("The corrective action is assigned to another technician.")
        if body.technician_id is not None or body.target_date is not None or body.description is not None:
            raise NotPermittedError("The responsible person, target date and description are set by a manager.")
    technician(db, body.technician_id)
    changed: dict[str, list] = {}
    for field in ("technician_id", "target_date", "description", "progress_note"):
        value = getattr(body, field)
        value = clean(value) if isinstance(value, str) else value
        if value is not None and value != getattr(action, field):
            changed[field] = [str(getattr(action, field)) if getattr(action, field) is not None else None, str(value)[:300]]
            setattr(action, field, value)
    if body.state is not None and body.state != current:
        if body.state == "completed" and not (action.progress_note or "").strip():
            raise InvalidError("Describe what was done before marking the action completed.")
        changed["state"] = [current, body.state]
        action.status = body.state
        action.completed_at = now() if body.state == "completed" else None
    if not changed:
        raise InvalidError("Nothing to change.")
    audit(db, user, "corrective_action", action.id, "completed" if body.state == "completed" else "updated",
          before=current, after=st.state(st.ACTION, action.status), details=changed)
    return saved(db, action)


class Verify(BaseModel):
    accepted: bool
    comment: Long = ""


@router.post("/corrective-actions/{action_id}/verify", summary="Verify a completed corrective action, or send it back (manager)")
def verify_action(db: Db, user: ManagerUser, action_id: RecordId, body: Verify) -> dict[str, Any]:
    action = get_or_404(db, CorrectiveAction, action_id, "corrective action")
    if st.state(st.ACTION, action.status) != "completed":
        raise ConflictError("Only a completed corrective action can be verified.")
    if not body.accepted and not clean(body.comment):
        raise InvalidError("Say why the action is sent back.")
    new = "verified" if body.accepted else "in_progress"
    audit(db, user, "corrective_action", action.id, "verified" if body.accepted else "sent_back", before="completed", after=new, comment=body.comment)
    action.status = new
    if body.accepted:
        action.verified_by_name, action.verified_at = user.name, now()
        defect = action.defect
        if all(st.state(st.ACTION, a.status) == "verified" for a in defect.actions) and st.state(st.DEFECT, defect.status) in st.DEFECT_OPEN:
            audit(db, user, "defect", defect.id, "resolved", before=defect.status, after="resolved", comment="All corrective actions are verified.")
            defect.status = "resolved"
    else:
        action.completed_at = None
    return saved(db, action, state=new)


# ------------------------------------------------------------------------------------------- checklists (reference)

class TemplateCreate(BaseModel):
    equipment_name: Annotated[str, Field(min_length=2, max_length=200)]
    equipment_type: Annotated[str, Field(max_length=80)] = ""
    category: Annotated[str, Field(max_length=120)] = ""
    sub_category: Annotated[str, Field(max_length=120)] = ""
    routine_frequency: Short = ""
    detailed_frequency: Short = ""
    effective_from: dt.date | None = None


def equipment_type_id(db: Session, code: str) -> int | None:
    if not code.strip():
        return None
    found = db.scalar(select(EquipmentType.id).where(EquipmentType.code == code.strip().lower()))
    if found is None:
        raise InvalidError("Unknown equipment type.")
    return found


@router.post("/checklists", status_code=201, summary="Create a checklist (administrator)")
def create_checklist(db: Db, user: Admin, body: TemplateCreate) -> dict[str, Any]:
    template = ChecklistTemplate(
        equipment_name=body.equipment_name.strip(), equipment_type_id=equipment_type_id(db, body.equipment_type), category=clean(body.category),
        sub_category=clean(body.sub_category), routine_frequency=clean(body.routine_frequency), detailed_frequency=clean(body.detailed_frequency),
        effective_from=body.effective_from, is_active=True, version=1)
    db.add(template)
    db.flush()
    audit(db, user, "checklist", template.id, "created", after="version 1")
    return saved(db, template)


class TemplateUpdate(BaseModel):
    equipment_type: Annotated[str, Field(max_length=80)] | None = None
    routine_frequency: Short | None = None
    detailed_frequency: Short | None = None
    is_active: bool | None = None
    effective_from: dt.date | None = None
    effective_to: dt.date | None = None
    comment: Long = ""


@router.post("/checklists/{template_id}/update", summary="Change a checklist's mapping, frequency, dates or status (administrator)")
def update_checklist(db: Db, user: Admin, template_id: RecordId, body: TemplateUpdate) -> dict[str, Any]:
    template = get_or_404(db, ChecklistTemplate, template_id, "checklist")
    values = {"routine_frequency": body.routine_frequency, "detailed_frequency": body.detailed_frequency, "is_active": body.is_active,
              "effective_from": body.effective_from, "effective_to": body.effective_to}
    if body.equipment_type is not None:
        values["equipment_type_id"] = equipment_type_id(db, body.equipment_type)
    changed: dict[str, list] = {}
    for field, value in values.items():
        value = clean(value) if isinstance(value, str) else value
        if value is not None and value != getattr(template, field):
            changed[field] = [str(getattr(template, field)) if getattr(template, field) is not None else None, str(value)]
            setattr(template, field, value)
    if template.effective_from and template.effective_to and template.effective_to < template.effective_from:
        raise InvalidError("The checklist would end before it starts.")
    if not changed:
        raise InvalidError("Nothing to change.")
    audit(db, user, "checklist", template.id, "updated", comment=body.comment, details=changed)
    return saved(db, template)


class ItemIn(BaseModel):
    parameter: Annotated[str, Field(min_length=2, max_length=300)]
    method: Annotated[str, Field(max_length=300)] = ""
    acceptance_criteria: Long = ""
    instructions: Long = ""
    evidence_required: Annotated[str, Field(max_length=300)] = ""
    risk_severity: Literal["Critical", "High", "Medium", "Low"] | None = None
    corrective_action: Long = ""
    response_type: Literal["pass_fail", "measurement", "text"] = "pass_fail"
    is_mandatory: bool = True
    unit: Annotated[str, Field(max_length=40)] = ""


def item_fields(body: ItemIn) -> dict[str, Any]:
    return {"parameter": body.parameter.strip(), "method": clean(body.method), "acceptance_criteria": clean(body.acceptance_criteria),
            "instructions": clean(body.instructions), "evidence_required": clean(body.evidence_required), "risk_severity": body.risk_severity,
            "corrective_action": clean(body.corrective_action), "response_type": body.response_type, "is_mandatory": body.is_mandatory,
            "unit": clean(body.unit)}


@router.post("/checklists/{template_id}/items", status_code=201, summary="Add a parameter to a checklist (administrator)")
def add_checklist_item(db: Db, user: Admin, template_id: RecordId, body: ItemIn) -> dict[str, Any]:
    template = get_or_404(db, ChecklistTemplate, template_id, "checklist")
    position = (db.scalar(select(func.max(ChecklistItem.position)).where(ChecklistItem.template_id == template.id)) or 0) + 1
    item = ChecklistItem(template_id=template.id, position=position, **item_fields(body))
    db.add(item)
    db.flush()
    audit(db, user, "checklist", template.id, "parameter_added", after=item.parameter)
    return saved(db, item)


class ItemUpdate(BaseModel):
    is_active: bool | None = None
    is_mandatory: bool | None = None
    response_type: Literal["pass_fail", "measurement", "text"] | None = None
    unit: Annotated[str, Field(max_length=40)] | None = None
    instructions: Long | None = None


@router.post("/checklist-items/{item_id}/update", summary="Change how a parameter is answered, or retire it (administrator)")
def update_checklist_item(db: Db, user: Admin, item_id: RecordId, body: ItemUpdate) -> dict[str, Any]:
    """The wording of a parameter is not edited: results were recorded against it. Use a new version to reword."""
    item = get_or_404(db, ChecklistItem, item_id, "checklist parameter")
    changed: dict[str, list] = {}
    for field in ("is_active", "is_mandatory", "response_type", "unit", "instructions"):
        value = getattr(body, field)
        value = clean(value) if isinstance(value, str) else value
        if value is not None and value != getattr(item, field):
            changed[field] = [str(getattr(item, field)) if getattr(item, field) is not None else None, str(value)[:300]]
            setattr(item, field, value)
    if not changed:
        raise InvalidError("Nothing to change.")
    audit(db, user, "checklist", item.template_id, "parameter_updated", after=item.parameter, details=changed)
    return saved(db, item)


class NewVersion(BaseModel):
    effective_from: dt.date
    comment: Long = ""


@router.post("/checklists/{template_id}/new-version", status_code=201, summary="Start a new version of a checklist; the current one is kept and retired (administrator)")
def new_checklist_version(db: Db, user: Admin, template_id: RecordId, body: NewVersion) -> dict[str, Any]:
    current = get_or_404(db, ChecklistTemplate, template_id, "checklist")
    if not current.is_active:
        raise ConflictError("Only the active version of a checklist can be revised.")
    revised = ChecklistTemplate(
        equipment_type_id=current.equipment_type_id, equipment_name=current.equipment_name, category=current.category,
        sub_category=current.sub_category, routine_frequency=current.routine_frequency, detailed_frequency=current.detailed_frequency,
        frequency_basis=current.frequency_basis, is_active=True, version=current.version + 1, effective_from=body.effective_from)
    db.add(revised)
    db.flush()
    for item in current.items:
        if item.is_active:
            db.add(ChecklistItem(
                template_id=revised.id, position=item.position, parameter=item.parameter, method=item.method,
                acceptance_criteria=item.acceptance_criteria, evidence_required=item.evidence_required, risk_severity=item.risk_severity,
                corrective_action=item.corrective_action, reference_ids=item.reference_ids, applicability=item.applicability,
                safety_note=item.safety_note, response_type=item.response_type, is_mandatory=item.is_mandatory, unit=item.unit,
                instructions=item.instructions))
    current.is_active, current.effective_to = False, body.effective_from - dt.timedelta(days=1)
    for policy in db.scalars(select(MaintenancePolicy).where(MaintenancePolicy.template_id == current.id)):
        policy.template_id = revised.id
    audit(db, user, "checklist", current.id, "superseded", before=f"version {current.version}", after=f"version {revised.version}", comment=body.comment)
    audit(db, user, "checklist", revised.id, "created", after=f"version {revised.version}", comment=body.comment,
          details={"revises": reference("CHK", current)})
    return saved(db, revised, version=revised.version)


# ------------------------------------------------------------------------------------------- technicians and users

class TechnicianIn(BaseModel):
    name: Annotated[str, Field(min_length=2, max_length=200)]
    region: Annotated[str, Field(max_length=120)] = ""
    skills: Annotated[list[Annotated[str, Field(max_length=80)]], Field(max_length=30)] = []


def skill_text(db: Session, skills: list[str]) -> str | None:
    codes = sorted({s.strip().lower() for s in skills if s.strip()})
    known = set(db.scalars(select(EquipmentType.code).where(EquipmentType.code.in_(codes)))) if codes else set()
    if set(codes) - known:
        raise InvalidError("Skills are equipment types; unknown: " + ", ".join(sorted(set(codes) - known)))
    return ",".join(codes) or None


@router.post("/technicians", status_code=201, summary="Add a technician, with a user to act as (administrator)")
def create_technician(db: Db, user: Admin, body: TechnicianIn) -> dict[str, Any]:
    record = Technician(name=body.name.strip(), region_name=clean(body.region), skills=skill_text(db, body.skills), is_active=True)
    db.add(record)
    db.flush()
    db.add(AppUser(name=record.name, role="technician", technician_id=record.id))
    audit(db, user, "technician", record.id, "created", after=record.name)
    return saved(db, record)


class TechnicianUpdate(BaseModel):
    region: Annotated[str, Field(max_length=120)] | None = None
    skills: Annotated[list[Annotated[str, Field(max_length=80)]], Field(max_length=30)] | None = None
    is_active: bool | None = None


@router.post("/technicians/{technician_id}/update", summary="Change a technician's region, skills or availability (administrator)")
def update_technician(db: Db, user: Admin, technician_id: RecordId, body: TechnicianUpdate) -> dict[str, Any]:
    record = get_or_404(db, Technician, technician_id, "technician")
    values = {"region_name": clean(body.region) if body.region is not None else None,
              "skills": (skill_text(db, body.skills) or "") if body.skills is not None else None, "is_active": body.is_active}
    changed: dict[str, list] = {}
    for field, value in values.items():
        if value is not None and value != (getattr(record, field) or ("" if field == "skills" else None)):
            changed[field] = [str(getattr(record, field)) if getattr(record, field) is not None else None, str(value)]
            setattr(record, field, value or None if field == "skills" else value)
    if body.is_active is False:
        waiting_work = db.scalar(select(func.count()).select_from(WorkOrder).where(
            WorkOrder.technician_id == record.id, in_states(WorkOrder, st.WORK_ORDER, "assigned", "in_progress", "rework"))) or 0
        if waiting_work:
            raise ConflictError(f"The technician has {waiting_work} work orders in hand. Reassign them first.")
    if not changed:
        raise InvalidError("Nothing to change.")
    audit(db, user, "technician", record.id, "updated", details=changed)
    return saved(db, record)


class UserIn(BaseModel):
    name: Annotated[str, Field(min_length=2, max_length=200)]
    role: Literal["manager", "administrator"]


@router.post("/users", status_code=201, summary="Add a manager or administrator user (administrator)")
def create_user(db: Db, user: Admin, body: UserIn) -> dict[str, Any]:
    assert body.role in ROLES
    manager = None
    if body.role == "manager":
        manager = Manager(name=body.name.strip(), approval_role="Network Maintenance Approver")
        db.add(manager)
        db.flush()
    created = AppUser(name=body.name.strip(), role=body.role, manager_id=manager.id if manager else None)
    db.add(created)
    db.flush()
    audit(db, user, "user", created.id, "created", after=body.role)
    return saved(db, created, user=user_ref(created))


# --------------------------------------------------------------------------------------------------------- evidence

# What a file must start with to be accepted as its extension claims.
SIGNATURES = {
    ".jpg": ("image/jpeg", (b"\xff\xd8\xff",)), ".jpeg": ("image/jpeg", (b"\xff\xd8\xff",)),
    ".png": ("image/png", (b"\x89PNG\r\n\x1a\n",)), ".pdf": ("application/pdf", (b"%PDF-",)),
    ".webp": ("image/webp", (b"RIFF",)),
}
EVIDENCE_ENTITIES = Literal["work_order", "defect", "corrective_action", "site", "asset"]
EVIDENCE_CATEGORIES = Literal["site_photo", "equipment_photo", "inspection", "defect", "corrective_action", "completion"]


def evidence_target(db: Session, user: AppUser, entity_type: str, entity_id: int) -> tuple[int | None, bool]:
    """The work order an upload belongs to (if any) and whether it is a demonstration record. Checks the record exists."""
    if entity_type == "work_order":
        order = get_or_404(db, WorkOrder, entity_id, "work order")
        own_work(user, order)
        if state_of(order) == "cancelled":
            raise ConflictError("The work order is cancelled.")
        return order.id, order.is_synthetic
    if entity_type == "defect":
        defect = get_or_404(db, Defect, entity_id, "defect")
        run = db.get(InspectionRun, defect.run_id) if defect.run_id else None
        return (run.work_order_id if run else None), defect.is_synthetic
    if entity_type == "corrective_action":
        action = get_or_404(db, CorrectiveAction, entity_id, "corrective action")
        run = db.get(InspectionRun, action.defect.run_id) if action.defect.run_id else None
        return (run.work_order_id if run else None), action.is_synthetic
    if entity_type == "site":
        get_or_404(db, Site, entity_id, "site")
        return None, False
    asset = get_or_404(db, Asset, entity_id, "equipment asset")
    return None, asset.is_synthetic


@router.post("/evidence", status_code=201, summary="Upload a photograph or document as evidence (JPEG, PNG, WebP or PDF)")
def upload_evidence(
    db: Db, user: Anyone, entity_type: Annotated[EVIDENCE_ENTITIES, Form()], entity_id: Annotated[int, Form(ge=1, le=2**31 - 1)],
    category: Annotated[EVIDENCE_CATEGORIES, Form()], file: Annotated[UploadFile, File()], note: Annotated[str, Form(max_length=1000)] = "",
) -> dict[str, Any]:
    settings = get_settings()
    order_id, synthetic = evidence_target(db, user, entity_type, entity_id)
    name = re.sub(r"[^\w.\- ()]", "_", Path(file.filename or "file").name)[-200:] or "file"
    kind = SIGNATURES.get(Path(name).suffix.lower())
    if kind is None:
        raise InvalidError("Evidence must be a JPEG, PNG or WebP image, or a PDF.")
    limit = settings.max_evidence_mb * 1024 * 1024
    data = file.file.read(limit + 1)
    if len(data) > limit:
        raise InvalidError(f"The file is larger than {settings.max_evidence_mb} MB.")
    if not data or not any(data.startswith(start) for start in kind[1]) or (kind[0] == "image/webp" and data[8:12] != b"WEBP"):
        raise InvalidError("The file's content is not what its name says it is.")
    folder = settings.evidence_dir
    folder.mkdir(parents=True, exist_ok=True)
    stored = f"{uuid.uuid4().hex}{Path(name).suffix.lower()}"
    record = EvidenceFile(entity_type=entity_type, entity_id=entity_id, work_order_id=order_id, category=category, original_name=name,
                          stored_name=stored, content_type=kind[0], size_bytes=len(data), sha256=hashlib.sha256(data).hexdigest(),
                          note=clean(note), uploaded_by_name=user.name, is_synthetic=synthetic)
    db.add(record)
    db.flush()
    audit(db, user, entity_type, entity_id, "evidence_uploaded", after=name, details={"category": category, "size_bytes": len(data)})
    (folder / stored).write_bytes(data)
    try:
        db.commit()
    except Exception:
        (folder / stored).unlink(missing_ok=True)
        raise
    return {"id": record.id, "name": name, "size_bytes": len(data)}


@router.get("/evidence/{file_id}/file", summary="Download an uploaded evidence file", response_class=FileResponse)
def download_evidence(db: Db, file_id: RecordId):
    record = db.get(EvidenceFile, file_id)
    path = get_settings().evidence_dir / record.stored_name if record is not None else None
    if record is None or not re.fullmatch(r"[0-9a-f]{32}\.[a-z]{3,4}", record.stored_name) or not path.is_file():
        raise NotFoundError("The evidence file was not found.")
    return FileResponse(path, media_type=record.content_type, filename=record.original_name,
                        headers={"X-Content-Type-Options": "nosniff", "Content-Security-Policy": "default-src 'none'; sandbox"})
