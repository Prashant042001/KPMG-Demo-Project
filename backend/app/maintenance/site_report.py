"""Maintenance report of ONE site: the data behind the site PDF, its on-screen preview and Site Maintenance 360.

Every query starts from the site's id and follows the stored relationships only (site -> equipment, schedules, work
orders, inspections -> results, defects -> corrective actions, approvals, evidence). Nothing is matched by name or by
the look of an identifier, each record is read once (no joins that multiply rows), and a value that is not recorded
is returned as ``None``: the report says "Not recorded" and never fills a gap.
"""
from __future__ import annotations

import datetime as dt
from collections import Counter
from typing import Any

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session, selectinload

from app.inventory.api import asset_reference
from app.inventory.models import Asset, Site
from app.maintenance import states as st
from app.maintenance.access import InvalidError, audit_row
from app.maintenance.api import iso, reference, reference_date
from app.maintenance.models import (
    AuditEvent, ChecklistItem, ChecklistTemplate, CorrectiveAction, Defect, EvidenceFile, EvidenceRecord, InspectionResult,
    InspectionRun, MaintenancePolicy, MaintenanceReport, MaintenanceSchedule, Manager, ManagerApproval, Technician, WorkOrder,
)

# kind -> title, what it holds, sections printed (in this order).
KINDS: dict[str, dict[str, Any]] = {
    "complete": {"title": "Complete Site Maintenance Report", "description": "Everything recorded for the site: equipment, schedule, work orders, inspections, defects, evidence and approvals.",
                 "sections": ["location", "equipment", "schedules", "work_orders", "inspections", "defects", "evidence", "approvals", "summary"]},
    "preventive": {"title": "Preventive Maintenance Report", "description": "The preventive maintenance schedule of the site: frequency, due dates and status.",
                   "sections": ["location", "schedules", "summary"]},
    "work_orders": {"title": "Work Order Report", "description": "Every work order of the site with technician, dates, status and approval.",
                    "sections": ["location", "work_orders", "summary"]},
    "inspections": {"title": "Inspection and Checklist Report", "description": "Every inspection with each checklist parameter and its recorded result.",
                    "sections": ["location", "inspections", "summary"]},
    "defects": {"title": "Defect and Corrective Action Report", "description": "Defects found at the site and the corrective action on each.",
                "sections": ["location", "defects", "summary"]},
    "equipment": {"title": "Equipment Maintenance Report", "description": "The equipment records of the site with the maintenance recorded against each.",
                  "sections": ["location", "equipment", "equipment_maintenance", "summary"]},
    "approvals": {"title": "Maintenance Approval and History Report", "description": "Submissions for manager approval, decisions and the audited changes.",
                  "sections": ["location", "approvals", "summary"]},
    "last": {"title": "Last Maintenance Report", "description": "The latest recorded maintenance activity at the site only: one work order with its inspection, findings and approval.",
             "sections": ["location", "last", "summary"]},
}
PERIODS = {"all": ("All available history", None), "30d": ("Last 30 days", 30), "90d": ("Last 90 days", 90),
           "6m": ("Last 6 months", 182), "12m": ("Last 12 months", 365), "custom": ("Custom date range", None)}
SOURCE_NOTE = ("Source of records: maintenance records marked as demonstration data were generated to show the workflow. "
               "They are not verified maintenance history of the operator. Records made in KNOT are operational records.")


def catalogue() -> dict[str, Any]:
    return {"kinds": [{"kind": k, "title": v["title"], "description": v["description"], "uses_period": k != "last"} for k, v in KINDS.items()],
            "periods": [{"period": k, "label": v[0]} for k, v in PERIODS.items()], "reference_date": iso(reference_date())}


def _period(period: str, date_from: dt.date | None, date_to: dt.date | None, today: dt.date) -> dict[str, Any]:
    if period not in PERIODS:
        raise InvalidError("Unknown reporting period.")
    label, days = PERIODS[period]
    if period == "custom":
        if date_from is None or date_to is None:
            raise InvalidError("A custom reporting period needs a start date and an end date.")
        if date_from > date_to:
            raise InvalidError("The start date of the reporting period is after its end date.")
        return {"code": period, "label": f"{date_from.isoformat()} to {date_to.isoformat()}", "from": date_from, "to": date_to}
    if days is None:
        return {"code": period, "label": label, "from": None, "to": None}
    start = today - dt.timedelta(days=days)
    return {"code": period, "label": f"{label} ({start.isoformat()} to {today.isoformat()})", "from": start, "to": today}


def _within(column, period: dict[str, Any]) -> list:
    return [] if period["from"] is None else [column >= period["from"], column <= period["to"]]


def _known(value) -> Any:
    """An enumeration or text value, or None when it only says that nothing is known."""
    text = getattr(value, "value", value)
    return None if text in (None, "", "unknown", "UNKNOWN") else text


def _site(site: Site) -> dict[str, Any]:
    attributes = site.attributes or {}
    values = site.source_values or {}
    return {
        "id": site.id, "site_id": site.site_code, "name": site.name, "operator": site.operator.name if site.operator else None,
        "region": site.region.name if site.region else None, "locality": site.locality,
        "district": values.get("District").strip() if isinstance(values.get("District"), str) and values.get("District").strip() else None,
        "address": site.address, "site_type": site.site_type, "structure_type": site.structure_type, "status": _known(site.status),
        "latitude": site.latitude, "longitude": site.longitude,
        "coordinate_status": _known(site.coordinate_status), "technologies": site.technology_codes,
        "power_source": attributes.get("power_source"), "maintenance_zone": attributes.get("maintenance_zone"),
        "is_verified": bool(site.is_verified), "source_file": site.source_file,
    }


def _equipment(asset: Asset) -> dict[str, Any]:
    return {
        "id": asset.id, "reference": asset_reference(asset), "type": asset.equipment_type.name,
        "category": asset.equipment_type.category.name if asset.equipment_type.category else None,
        "manufacturer": asset.manufacturer, "model": asset.model, "serial_number": asset.serial_number,
        "installed_on": iso(asset.installed_on), "condition": _known(asset.condition), "status": _known(asset.status),
        "is_verified": bool(asset.is_verified), "demonstration": bool(asset.is_synthetic),
    }


def build(db: Session, site: Site, kind: str = "complete", period: str = "all",
          date_from: dt.date | None = None, date_to: dt.date | None = None) -> dict[str, Any]:
    """The report of ``site``. ``kind`` chooses the sections; the period limits the maintenance records (not the
    equipment list) by their own date: due date, planned date, inspection date."""
    if kind not in KINDS:
        raise InvalidError("Unknown report type.")
    today = reference_date()
    span = _period("all" if kind == "last" else period, date_from, date_to, today)
    sid = site.id

    assets = list(db.scalars(select(Asset).where(Asset.site_id == sid).order_by(Asset.is_synthetic, Asset.asset_code)
                             .options(selectinload(Asset.equipment_type))))
    asset_of = {a.id: a for a in assets}
    technicians = {t.id: t.name for t in db.scalars(select(Technician))}
    managers = {m.id: m.name for m in db.scalars(select(Manager))}
    policies = {p.equipment_type_id: p for p in db.scalars(select(MaintenancePolicy)) if p.equipment_type_id}
    policy_by_id = {p.id: p for p in policies.values()}
    templates = {t.id: t for t in db.scalars(select(ChecklistTemplate))}
    item_of = {i.id: i for i in db.scalars(select(ChecklistItem))}

    def equipment_label(asset_id: int | None) -> dict[str, Any] | None:
        asset = asset_of.get(asset_id)
        return None if asset is None else {"id": asset.id, "reference": asset_reference(asset), "type": asset.equipment_type.name}

    # ---- latest recorded activity of the site (whatever the period): the newest inspection, else the newest started work order
    newest_run = db.scalars(select(InspectionRun).where(InspectionRun.site_id == sid)
                            .order_by(InspectionRun.completed_at.desc().nulls_last(), InspectionRun.started_at.desc().nulls_last(), InspectionRun.id.desc()).limit(1)).first()
    newest_order = db.get(WorkOrder, newest_run.work_order_id) if newest_run is not None else db.scalars(
        select(WorkOrder).where(WorkOrder.site_id == sid, WorkOrder.started_at.is_not(None)).order_by(WorkOrder.started_at.desc(), WorkOrder.id.desc()).limit(1)).first()
    only_order = newest_order.id if kind == "last" and newest_order is not None else None

    # ---- records of the site, each table read once
    order_where = [WorkOrder.site_id == sid] + ([WorkOrder.id == only_order] if kind == "last" else _within(WorkOrder.planned_date, span))
    orders = [] if kind == "last" and only_order is None else list(db.scalars(
        select(WorkOrder).where(*order_where).order_by(WorkOrder.planned_date.desc().nulls_last(), WorkOrder.id.desc())))
    if kind == "last":
        runs = [] if only_order is None else list(db.scalars(select(InspectionRun).where(InspectionRun.site_id == sid, InspectionRun.work_order_id == only_order).order_by(InspectionRun.id)))
    else:
        limits = [] if span["from"] is None else [and_(
            InspectionRun.completed_at.is_not(None) | InspectionRun.started_at.is_not(None),
            (InspectionRun.completed_at >= dt.datetime.combine(span["from"], dt.time.min)) | (InspectionRun.completed_at.is_(None) & (InspectionRun.started_at >= dt.datetime.combine(span["from"], dt.time.min))),
            (InspectionRun.completed_at < dt.datetime.combine(span["to"] + dt.timedelta(days=1), dt.time.min)) | (InspectionRun.completed_at.is_(None) & (InspectionRun.started_at < dt.datetime.combine(span["to"] + dt.timedelta(days=1), dt.time.min))))]
        runs = list(db.scalars(select(InspectionRun).where(InspectionRun.site_id == sid, *limits)
                               .order_by(InspectionRun.completed_at.desc().nulls_last(), InspectionRun.id.desc())))
    run_ids = [r.id for r in runs]
    run_of = {r.id: r for r in runs}
    results: dict[int, list[InspectionResult]] = {}
    for result in db.scalars(select(InspectionResult).where(InspectionResult.run_id.in_(run_ids)).order_by(InspectionResult.run_id, InspectionResult.id)) if run_ids else []:
        results.setdefault(result.run_id, []).append(result)

    if kind == "last":
        schedules = [] if newest_order is None or newest_order.schedule_id is None else list(db.scalars(
            select(MaintenanceSchedule).where(MaintenanceSchedule.site_id == sid, MaintenanceSchedule.id == newest_order.schedule_id)))
        defects = list(db.scalars(select(Defect).where(Defect.site_id == sid, Defect.run_id.in_(run_ids)).order_by(Defect.id))) if run_ids else []
    else:
        schedules = list(db.scalars(select(MaintenanceSchedule).where(MaintenanceSchedule.site_id == sid, *_within(MaintenanceSchedule.due_date, span))
                                    .order_by(MaintenanceSchedule.due_date, MaintenanceSchedule.id)))
        defects = list(db.scalars(select(Defect).where(Defect.site_id == sid).order_by(Defect.id.desc())))
    # A defect is dated by the day it was identified; one raised from an inspection without that date takes the inspection's.
    all_runs = run_of if span["from"] is None or kind == "last" else {
        r.id: r for r in db.scalars(select(InspectionRun).where(InspectionRun.site_id == sid, InspectionRun.id.in_({d.run_id for d in defects if d.run_id})))}

    def identified(defect: Defect) -> dt.date | None:
        if defect.identified_on:
            return defect.identified_on
        run = all_runs.get(defect.run_id)
        moment = run and (run.completed_at or run.started_at)
        return moment.date() if moment else None

    if span["from"] is not None and kind != "last":
        defects = [d for d in defects if identified(d) is not None and span["from"] <= identified(d) <= span["to"]]
    defect_ids = [d.id for d in defects]
    actions: dict[int, list[CorrectiveAction]] = {}
    for action in db.scalars(select(CorrectiveAction).where(CorrectiveAction.defect_id.in_(defect_ids)).order_by(CorrectiveAction.id)) if defect_ids else []:
        actions.setdefault(action.defect_id, []).append(action)
    approvals = list(db.scalars(select(ManagerApproval).where(ManagerApproval.run_id.in_(run_ids)).order_by(ManagerApproval.id))) if run_ids else []
    approvals_of: dict[int, list[ManagerApproval]] = {}
    for approval in approvals:
        approvals_of.setdefault(approval.run_id, []).append(approval)
    placeholders = Counter(e.run_id for e in db.scalars(select(EvidenceRecord).where(EvidenceRecord.run_id.in_(run_ids), EvidenceRecord.is_placeholder))) if run_ids else Counter()
    stored_reports = {r.work_order_id: r for r in db.scalars(select(MaintenanceReport).where(MaintenanceReport.site_id == sid))}
    order_ids = [o.id for o in orders]
    action_ids = [a.id for group in actions.values() for a in group]
    file_where = [and_(EvidenceFile.work_order_id.in_(order_ids))] if order_ids else []
    if defect_ids:
        file_where.append(and_(EvidenceFile.entity_type == "defect", EvidenceFile.entity_id.in_(defect_ids)))
    if action_ids:
        file_where.append(and_(EvidenceFile.entity_type == "corrective_action", EvidenceFile.entity_id.in_(action_ids)))
    files = list({f.id: f for f in db.scalars(select(EvidenceFile).where(or_(*file_where)).order_by(EvidenceFile.id))}.values()) if file_where else []
    event_where = [and_(AuditEvent.entity_type == name, AuditEvent.entity_id.in_(ids)) for name, ids in (
        ("work_order", order_ids), ("defect", defect_ids), ("corrective_action", action_ids), ("schedule", [s.id for s in schedules])) if ids]
    events = list(db.scalars(select(AuditEvent).where(or_(*event_where)).order_by(AuditEvent.id))) if event_where else []

    order_of = {o.id: o for o in orders}
    runs_of_order: dict[int, list[InspectionRun]] = {}
    for run in runs:
        runs_of_order.setdefault(run.work_order_id, []).append(run)
    order_of_schedule = {o.schedule_id: o for o in db.scalars(select(WorkOrder).where(WorkOrder.site_id == sid, WorkOrder.schedule_id.in_([s.id for s in schedules])))} if schedules else {}

    def template_of(order: WorkOrder | None, run: InspectionRun | None) -> ChecklistTemplate | None:
        if order is not None and order.template_id:
            return templates.get(order.template_id)
        for result in results.get(run.id, []) if run is not None else []:
            item = item_of.get(result.checklist_item_id)
            if item is not None:
                return templates.get(item.template_id)
        return None

    def approval_state(order: WorkOrder) -> str | None:
        latest = [a for run in runs_of_order.get(order.id, []) for a in approvals_of.get(run.id, [])]
        return st.state(st.APPROVAL, latest[-1].decision) if latest else None

    def schedule_out(s: MaintenanceSchedule) -> dict[str, Any]:
        asset = asset_of.get(s.asset_id)
        policy = policy_by_id.get(s.policy_id) or (policies.get(asset.equipment_type_id) if asset else None)
        state = st.state(st.SCHEDULE, s.status)
        order = order_of_schedule.get(s.id)
        return {"reference": reference("SCH", s), "equipment": equipment_label(s.asset_id), "maintenance_type": s.maintenance_type,
                "frequency": s.frequency or (policy and (policy.frequency or policy.routine_frequency)),
                "due_date": iso(s.due_date), "last_completed_on": iso(s.last_completed_on), "state": state,
                "timing": st.timing(s.due_date, state, today), "policy": reference("POL", policy) if policy else None,
                "work_order": reference("WO", order) if order else None, "demonstration": bool(s.is_synthetic)}

    def order_out(o: WorkOrder) -> dict[str, Any]:
        own = runs_of_order.get(o.id, [])
        run = own[-1] if own else None
        report = stored_reports.get(o.id)
        return {"id": o.id, "reference": reference("WO", o), "equipment": equipment_label(o.asset_id), "description": o.description,
                "work_type": o.work_type, "priority": o.priority, "created_on": None if o.is_synthetic else iso(o.created_at.date() if o.created_at else None),
                "planned_date": iso(o.planned_date), "due_date": iso(o.due_date), "technician": technicians.get(o.technician_id),
                "started_at": iso(o.started_at or (run.started_at if run else None)), "completed_at": iso(o.completed_at or (run.completed_at if run else None)),
                "work_performed": run.comments if run else None, "state": st.state(st.WORK_ORDER, o.status),
                "approval": approval_state(o), "remarks": o.remarks,
                "report_state": st.state(st.REPORT, report.status) if report else None, "demonstration": bool(o.is_synthetic)}

    def run_out(run: InspectionRun) -> dict[str, Any]:
        order = order_of.get(run.work_order_id) or db.get(WorkOrder, run.work_order_id)
        template = template_of(order, run)
        rows = []
        for result in results.get(run.id, []):
            item = item_of.get(result.checklist_item_id)
            rows.append({"parameter": result.parameter or (item.parameter if item else None), "activity": item and (item.instructions or item.method),
                         "acceptance": item.acceptance_criteria if item else None, "result": result.result, "measured_value": result.measured_value,
                         "unit": item.unit if item else None, "comments": result.comments})
        counted = Counter((r["result"] or "").upper() for r in rows)
        recorded = {r["parameter"] for r in rows}
        expected = [i for i in (template.items if template else []) if i.is_active]
        return {"reference": reference("INS", run), "work_order": reference("WO", order) if order else None, "equipment": equipment_label(run.asset_id),
                "checklist": None if template is None else f"{template.equipment_name} ({reference('CHK', template)}, version {template.version})",
                "started_at": iso(run.started_at), "completed_at": iso(run.completed_at), "technician": technicians.get(run.technician_id),
                "state": st.state(st.INSPECTION, run.status), "comments": run.comments, "results": rows,
                "passed": counted.get("PASS", 0), "failed": counted.get("FAIL", 0), "not_applicable": counted.get("NA", 0),
                "not_recorded": [i.parameter for i in expected if i.parameter not in recorded],
                "placeholder_evidence": placeholders.get(run.id, 0), "demonstration": bool(run.is_synthetic)}

    def defect_out(d: Defect) -> dict[str, Any]:
        day = identified(d)
        return {"reference": reference("DEF", d), "equipment": equipment_label(d.asset_id), "description": d.description, "severity": d.severity,
                "identified_on": iso(day), "identified_from_inspection": d.identified_on is None and day is not None,
                "state": st.state(st.DEFECT, d.status), "target_date": iso(d.target_date), "escalated": bool(d.escalated),
                "recommended_action": d.recommended_action, "closure_note": d.closure_note, "closed_at": iso(d.closed_at),
                "inspection": reference("INS", run_of[d.run_id]) if d.run_id in run_of else None,
                "actions": [{"reference": reference("CA", a), "description": a.description or d.recommended_action,
                             "description_is_recommendation": not a.description and bool(d.recommended_action),
                             "assigned_to": technicians.get(a.technician_id), "target_date": iso(a.target_date), "completed_at": iso(a.completed_at),
                             "state": st.state(st.ACTION, a.status), "overdue": st.state(st.ACTION, a.status) in st.ACTION_OPEN and a.target_date is not None and a.target_date < today,
                             "progress_note": a.progress_note, "verified_by": a.verified_by_name} for a in actions.get(d.id, [])],
                "demonstration": bool(d.is_synthetic)}

    def approval_out(a: ManagerApproval) -> dict[str, Any]:
        run = run_of.get(a.run_id)
        order = order_of.get(run.work_order_id) if run else None
        return {"reference": reference("APR", a), "inspection": reference("INS", run) if run else None, "work_order": reference("WO", order) if order else None,
                "submitted_by": a.submitted_by_name or (technicians.get(run.technician_id) if run else None), "submitted_at": iso(a.submitted_at or (run.completed_at if run else None)),
                "manager": managers.get(a.manager_id), "decision": st.state(st.APPROVAL, a.decision), "decided_at": iso(a.decided_at),
                "comments": a.comments, "reason": a.rejection_reason, "demonstration": bool(a.is_synthetic)}

    out_schedules = [schedule_out(s) for s in schedules]
    out_orders = [order_out(o) for o in orders]
    out_runs = [run_out(r) for r in runs]
    out_defects = [defect_out(d) for d in defects]
    out_actions = [a for d in out_defects for a in d["actions"]]
    out_approvals = [approval_out(a) for a in approvals]
    out_files = [{"id": f.id, "name": f.original_name, "category": f.category, "note": f.note, "uploaded_by": f.uploaded_by_name,
                  "uploaded_at": iso(f.created_at), "content_type": f.content_type, "stored_name": f.stored_name,
                  "work_order": reference("WO", order_of[f.work_order_id]) if f.work_order_id in order_of else None,
                  "attached_to": f.entity_type.replace("_", " ")} for f in files]

    per_asset: dict[int, Counter] = {}
    for s in schedules:
        per_asset.setdefault(s.asset_id, Counter())["schedules"] += 1
        per_asset[s.asset_id]["completed"] += st.state(st.SCHEDULE, s.status) == "completed"
    for o in orders:
        per_asset.setdefault(o.asset_id, Counter())["work_orders"] += 1
    for r in runs:
        counter = per_asset.setdefault(r.asset_id, Counter())
        counter["inspections"] += 1
        moment = r.completed_at or r.started_at
        if moment and (not counter.get("last") or moment.toordinal() > counter["last"]):
            counter["last"] = moment.toordinal()
    for d in defects:
        per_asset.setdefault(d.asset_id, Counter())["open_defects"] += st.state(st.DEFECT, d.status) in st.DEFECT_OPEN
    equipment = [_equipment(a) for a in assets]
    for row in equipment:
        counter = per_asset.get(row["id"], Counter())
        row["maintenance"] = {"schedules": counter["schedules"], "completed": counter["completed"], "work_orders": counter["work_orders"],
                              "inspections": counter["inspections"], "open_defects": counter["open_defects"],
                              "last_inspection": dt.date.fromordinal(counter["last"]).isoformat() if counter.get("last") else None}

    schedule_states = Counter(s["state"] for s in out_schedules)
    latest = None
    if newest_order is not None:
        moment = newest_run and (newest_run.completed_at or newest_run.started_at) or newest_order.started_at
        latest = {"work_order": reference("WO", newest_order), "work_order_id": newest_order.id, "at": iso(moment),
                  "equipment": equipment_label(newest_order.asset_id), "state": st.state(st.WORK_ORDER, newest_order.status),
                  "technician": technicians.get(newest_order.technician_id)}
    demonstration = any(row["demonstration"] for group in (out_schedules, out_orders, out_runs, out_defects, out_approvals) for row in group)
    summary = {
        "equipment_records": len(equipment), "equipment_verified": sum(e["is_verified"] for e in equipment),
        "schedules": len(out_schedules), "schedules_completed": schedule_states.get("completed", 0),
        "schedules_overdue": sum(s["timing"] == "overdue" for s in out_schedules),
        "schedules_upcoming": sum(s["timing"] in ("upcoming", "due_today") for s in out_schedules),
        "next_due": min((s["due_date"] for s in out_schedules if s["timing"] in ("upcoming", "due_today") and s["due_date"]), default=None),
        "work_orders": len(out_orders), "work_orders_open": sum(o["state"] in st.WORK_ORDER_OPEN for o in out_orders),
        "work_orders_by_state": dict(Counter(o["state"] for o in out_orders)),
        "inspections": len(out_runs), "checks_passed": sum(r["passed"] for r in out_runs), "checks_failed": sum(r["failed"] for r in out_runs),
        "checks_not_applicable": sum(r["not_applicable"] for r in out_runs),
        "defects": len(out_defects), "defects_open": sum(d["state"] in st.DEFECT_OPEN for d in out_defects),
        "defects_critical_open": sum(d["state"] in st.DEFECT_OPEN and d["severity"] == "Critical" for d in out_defects),
        "defects_by_severity": dict(Counter(d["severity"] or "Not recorded" for d in out_defects if d["state"] in st.DEFECT_OPEN)),
        "corrective_actions": len(out_actions), "corrective_actions_pending": sum(a["state"] in st.ACTION_OPEN for a in out_actions),
        "corrective_actions_overdue": sum(a["overdue"] for a in out_actions),
        "corrective_actions_by_state": dict(Counter(a["state"] for a in out_actions)),
        "approvals": len(out_approvals), "approvals_pending": sum(a["decision"] == "pending" for a in out_approvals),
        "approvals_by_decision": dict(Counter(a["decision"] for a in out_approvals)),
        "evidence_files": len(out_files), "evidence_placeholders": sum(placeholders.values()),
    }
    has_activity = bool(out_schedules or out_orders or out_runs or out_defects)
    if kind == "last":
        has_activity = newest_order is not None
    return {
        "kind": kind, "title": KINDS[kind]["title"], "description": KINDS[kind]["description"], "sections": KINDS[kind]["sections"],
        "period": {"code": span["code"], "label": "Latest recorded activity" if kind == "last" else span["label"], "from": iso(span["from"]), "to": iso(span["to"])},
        "reference_date": iso(today), "site": _site(site), "equipment": equipment, "schedules": out_schedules, "work_orders": out_orders,
        "inspections": out_runs, "defects": out_defects, "approvals": out_approvals,
        "evidence": {"files": out_files, "placeholders": summary["evidence_placeholders"]},
        "audit": [audit_row(e) for e in events], "summary": summary, "latest": latest, "has_activity": has_activity,
        "message": None if has_activity else (
            "No maintenance activity is recorded for this site, so there is no last maintenance report." if kind == "last"
            else "No maintenance record of this site falls in the reporting period."),
        "source_note": SOURCE_NOTE if demonstration else None,
    }
