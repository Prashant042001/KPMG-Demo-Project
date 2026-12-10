"""Maintenance reports (``/api/maintenance/reports``): tables built from the stored records, on screen or as Excel.

Every report states how many of its rows are demonstration records, and row-level reports carry a "Record type"
column, so a downloaded file cannot be mistaken for the operator's maintenance history.

``/api/maintenance/site-reports`` produces the report of ONE site, on screen and as a PDF document
(see ``site_report`` for the data and ``site_report_pdf`` for the document).
"""
from __future__ import annotations

import datetime as dt
import io
from typing import Any, Literal

from fastapi import APIRouter
from fastapi.responses import Response
from pydantic import BaseModel
from openpyxl import Workbook
from openpyxl.styles import Font
from sqlalchemy import text

from app.config import get_settings
from app.inventory.api import RecordId, Text
from app.inventory.models import Site
from app.maintenance import site_report
from app.maintenance import states as st
from app.maintenance.access import NotFoundError, audit
from app.maintenance.api import DISCLOSURE, Db, User, get_or_404, reference_date

router = APIRouter(prefix="/api/maintenance/reports", tags=["Maintenance reports"])

PREVIEW_ROWS = 200
MAX_ROWS = 250_000

_SITE = "s.site_code, s.name, r.name"
_SITE_JOIN = "JOIN sites s ON s.id = x.site_id LEFT JOIN regions r ON r.id = s.region_id"
_ASSET_JOIN = "LEFT JOIN assets a ON a.id = x.asset_id LEFT JOIN equipment_types e ON e.id = a.equipment_type_id"
_TYPE = "CASE WHEN x.is_synthetic THEN 'Demonstration' ELSE 'Operational' END"


def _stored(vocabulary, *names: str) -> str:
    return ", ".join("'" + value.replace("'", "''") + "'" for value in st.stored(vocabulary, *names))


OPEN_SCHEDULE = _stored(st.SCHEDULE, "planned", "work_order_raised")
DONE_SCHEDULE = _stored(st.SCHEDULE, "completed")
OPEN_ORDER = _stored(st.WORK_ORDER, *st.WORK_ORDER_OPEN)
OPEN_DEFECT = _stored(st.DEFECT, *st.DEFECT_OPEN)
OPEN_ACTION = _stored(st.ACTION, *st.ACTION_OPEN)

# kind -> title, description, columns, SQL, {column index: state vocabulary}, index of the record-type column or None.
# ":region" filters by region name when given; ":today" is the reference date.
REPORTS: dict[str, dict[str, Any]] = {
    "site": {
        "title": "Site-wise maintenance", "description": "Planned and completed maintenance, work orders and open defects of each site.",
        "columns": ["Site ID", "Site name", "Region", "Schedules", "Completed", "Overdue", "Work orders", "Open work orders", "Open defects", "Demonstration schedules"],
        "sql": f"""SELECT {_SITE},
            (SELECT COUNT(*) FROM maintenance_schedules x WHERE x.site_id = s.id),
            (SELECT COUNT(*) FROM maintenance_schedules x WHERE x.site_id = s.id AND x.status IN ({DONE_SCHEDULE})),
            (SELECT COUNT(*) FROM maintenance_schedules x WHERE x.site_id = s.id AND x.status IN ({OPEN_SCHEDULE}) AND x.due_date < :today),
            (SELECT COUNT(*) FROM work_orders x WHERE x.site_id = s.id),
            (SELECT COUNT(*) FROM work_orders x WHERE x.site_id = s.id AND x.status IN ({OPEN_ORDER})),
            (SELECT COUNT(*) FROM defects x WHERE x.site_id = s.id AND x.status IN ({OPEN_DEFECT})),
            (SELECT COUNT(*) FROM maintenance_schedules x WHERE x.site_id = s.id AND x.is_synthetic)
            FROM sites s LEFT JOIN regions r ON r.id = s.region_id WHERE (:region = '' OR r.name = :region)
            ORDER BY LENGTH(s.site_key), s.site_key""",
        "counted_in": 9, "of": 3,
    },
    "equipment": {
        "title": "Equipment-wise maintenance", "description": "Maintenance recorded against each asset that has any.",
        "columns": ["Asset", "Equipment type", "Site ID", "Site name", "Region", "Schedules", "Completed", "Overdue", "Work orders", "Open defects", "Last inspection", "Record type"],
        "sql": f"""SELECT a.asset_code, e.name, {_SITE},
            (SELECT COUNT(*) FROM maintenance_schedules x WHERE x.asset_id = a.id),
            (SELECT COUNT(*) FROM maintenance_schedules x WHERE x.asset_id = a.id AND x.status IN ({DONE_SCHEDULE})),
            (SELECT COUNT(*) FROM maintenance_schedules x WHERE x.asset_id = a.id AND x.status IN ({OPEN_SCHEDULE}) AND x.due_date < :today),
            (SELECT COUNT(*) FROM work_orders x WHERE x.asset_id = a.id),
            (SELECT COUNT(*) FROM defects x WHERE x.asset_id = a.id AND x.status IN ({OPEN_DEFECT})),
            (SELECT MAX(DATE(x.completed_at)) FROM inspection_runs x WHERE x.asset_id = a.id),
            CASE WHEN a.is_synthetic THEN 'Demonstration' ELSE 'Operational' END
            FROM assets a JOIN equipment_types e ON e.id = a.equipment_type_id JOIN sites s ON s.id = a.site_id LEFT JOIN regions r ON r.id = s.region_id
            WHERE a.id IN (SELECT asset_id FROM maintenance_schedules UNION SELECT asset_id FROM work_orders) AND (:region = '' OR r.name = :region)
            ORDER BY LENGTH(s.site_key), s.site_key, a.asset_code""",
        "type_column": 11,
    },
    "region": {
        "title": "Region-wise maintenance", "description": "Maintenance by region of the site.",
        "columns": ["Region", "Sites", "Schedules", "Completed", "Overdue", "Work orders", "Awaiting approval", "Approved", "Open defects", "Demonstration work orders"],
        "sql": f"""SELECT r.name, COUNT(DISTINCT s.id),
            (SELECT COUNT(*) FROM maintenance_schedules x JOIN sites t ON t.id = x.site_id WHERE t.region_id = r.id),
            (SELECT COUNT(*) FROM maintenance_schedules x JOIN sites t ON t.id = x.site_id WHERE t.region_id = r.id AND x.status IN ({DONE_SCHEDULE})),
            (SELECT COUNT(*) FROM maintenance_schedules x JOIN sites t ON t.id = x.site_id WHERE t.region_id = r.id AND x.status IN ({OPEN_SCHEDULE}) AND x.due_date < :today),
            (SELECT COUNT(*) FROM work_orders x JOIN sites t ON t.id = x.site_id WHERE t.region_id = r.id),
            (SELECT COUNT(*) FROM work_orders x JOIN sites t ON t.id = x.site_id WHERE t.region_id = r.id AND x.status IN ({_stored(st.WORK_ORDER, 'pending_approval')})),
            (SELECT COUNT(*) FROM work_orders x JOIN sites t ON t.id = x.site_id WHERE t.region_id = r.id AND x.status IN ({_stored(st.WORK_ORDER, 'approved')})),
            (SELECT COUNT(*) FROM defects x JOIN sites t ON t.id = x.site_id WHERE t.region_id = r.id AND x.status IN ({OPEN_DEFECT})),
            (SELECT COUNT(*) FROM work_orders x JOIN sites t ON t.id = x.site_id WHERE t.region_id = r.id AND x.is_synthetic)
            FROM regions r LEFT JOIN sites s ON s.region_id = r.id WHERE (:region = '' OR r.name = :region) GROUP BY r.id ORDER BY r.name""",
        "counted_in": 9, "of": 5,
    },
    "work_order_status": {
        "title": "Work order status", "description": "Every work order with its state, priority and technician.",
        "columns": ["Work order", "Site ID", "Site name", "Region", "Equipment type", "Asset", "Work type", "Priority", "Planned", "State", "Technician", "Record type"],
        "sql": f"""SELECT COALESCE(x.source_id, 'WO-' || printf('%06d', x.id)), {_SITE}, e.name, a.asset_code, x.work_type, x.priority, x.planned_date, x.status, t.name, {_TYPE}
            FROM work_orders x {_SITE_JOIN} {_ASSET_JOIN} LEFT JOIN maintenance_technicians t ON t.id = x.technician_id
            WHERE (:region = '' OR r.name = :region) ORDER BY x.planned_date DESC, x.id DESC""",
        "states": {9: st.WORK_ORDER}, "type_column": 11,
    },
    "compliance": {
        "title": "Preventive maintenance compliance", "description": "Share of the schedules due on or before the reference date that are completed, by equipment type.",
        "columns": ["Equipment type", "Due to date", "Completed", "Not completed", "Compliance %", "Demonstration schedules"],
        "sql": f"""SELECT e.name, COUNT(*), SUM(x.status IN ({DONE_SCHEDULE})), SUM(x.status IN ({OPEN_SCHEDULE})),
            ROUND(100.0 * SUM(x.status IN ({DONE_SCHEDULE})) / COUNT(*), 1), SUM(x.is_synthetic)
            FROM maintenance_schedules x {_SITE_JOIN} {_ASSET_JOIN}
            WHERE x.due_date <= :today AND x.status IN ({DONE_SCHEDULE}, {OPEN_SCHEDULE}) AND (:region = '' OR r.name = :region)
            GROUP BY e.name ORDER BY e.name""",
        "counted_in": 5, "of": 1,
    },
    "overdue": {
        "title": "Overdue maintenance", "description": "Planned maintenance whose due date is before the reference date.",
        "columns": ["Schedule", "Site ID", "Site name", "Region", "Equipment type", "Asset", "Due date", "Days overdue", "State", "Record type"],
        "sql": f"""SELECT COALESCE(x.source_id, 'SCH-' || printf('%06d', x.id)), {_SITE}, e.name, a.asset_code, x.due_date,
            CAST(JULIANDAY(:today) - JULIANDAY(x.due_date) AS INTEGER), x.status, {_TYPE}
            FROM maintenance_schedules x {_SITE_JOIN} {_ASSET_JOIN}
            WHERE x.status IN ({OPEN_SCHEDULE}) AND x.due_date < :today AND (:region = '' OR r.name = :region) ORDER BY x.due_date, x.id""",
        "states": {8: st.SCHEDULE}, "type_column": 9,
    },
    "defects": {
        "title": "Defect register", "description": "Every defect with its severity, state and target date.",
        "columns": ["Defect", "Site ID", "Site name", "Region", "Equipment type", "Asset", "Severity", "Description", "State", "Escalated", "Target date", "Record type"],
        "sql": f"""SELECT COALESCE(x.source_id, 'DEF-' || printf('%06d', x.id)), {_SITE}, e.name, a.asset_code, x.severity, x.description, x.status,
            CASE WHEN x.escalated THEN 'Yes' ELSE 'No' END, x.target_date, {_TYPE}
            FROM defects x {_SITE_JOIN} {_ASSET_JOIN} WHERE (:region = '' OR r.name = :region) ORDER BY x.id DESC""",
        "states": {8: st.DEFECT}, "type_column": 11,
    },
    "corrective_actions": {
        "title": "Corrective action tracker", "description": "Every corrective action with its responsible technician, target date and state.",
        "columns": ["Action", "Defect", "Site ID", "Site name", "Region", "Severity", "Responsible", "Target date", "State", "Overdue", "Record type"],
        "sql": f"""SELECT COALESCE(x.source_id, 'CA-' || printf('%06d', x.id)), COALESCE(d.source_id, 'DEF-' || printf('%06d', d.id)), {_SITE}, d.severity, t.name, x.target_date, x.status,
            CASE WHEN x.status IN ({OPEN_ACTION}) AND x.target_date < :today THEN 'Yes' ELSE 'No' END, {_TYPE}
            FROM corrective_actions x JOIN defects d ON d.id = x.defect_id JOIN sites s ON s.id = d.site_id LEFT JOIN regions r ON r.id = s.region_id
            LEFT JOIN maintenance_technicians t ON t.id = x.technician_id WHERE (:region = '' OR r.name = :region) ORDER BY x.target_date, x.id""",
        "states": {8: st.ACTION}, "type_column": 10,
    },
    "technicians": {
        "title": "Technician performance", "description": "Work orders, inspections and defects found per technician.",
        "columns": ["Technician", "Region", "Work orders", "Open", "Awaiting approval", "Approved", "Returned for rework", "Inspections", "Defects found", "Record type"],
        "sql": f"""SELECT x.name, x.region_name,
            (SELECT COUNT(*) FROM work_orders w WHERE w.technician_id = x.id),
            (SELECT COUNT(*) FROM work_orders w WHERE w.technician_id = x.id AND w.status IN ({OPEN_ORDER})),
            (SELECT COUNT(*) FROM work_orders w WHERE w.technician_id = x.id AND w.status IN ({_stored(st.WORK_ORDER, 'pending_approval')})),
            (SELECT COUNT(*) FROM work_orders w WHERE w.technician_id = x.id AND w.status IN ({_stored(st.WORK_ORDER, 'approved')})),
            (SELECT COUNT(*) FROM work_orders w WHERE w.technician_id = x.id AND w.status IN ({_stored(st.WORK_ORDER, 'rework')})),
            (SELECT COUNT(*) FROM inspection_runs i WHERE i.technician_id = x.id),
            (SELECT COUNT(*) FROM defects d JOIN inspection_runs i ON i.id = d.run_id WHERE i.technician_id = x.id), {_TYPE}
            FROM maintenance_technicians x WHERE (:region = '' OR x.region_name = :region) ORDER BY x.name""",
        "type_column": 9,
    },
    "inspection_results": {
        "title": "Inspection results", "description": "Every recorded check: parameter, result, measured value and observation.",
        "columns": ["Inspection", "Work order", "Site ID", "Site name", "Region", "Equipment type", "Parameter", "Result", "Measured value", "Observation", "Completed", "Record type"],
        "sql": f"""SELECT COALESCE(i.source_id, 'INS-' || printf('%06d', i.id)), COALESCE(w.source_id, 'WO-' || printf('%06d', w.id)), {_SITE}, e.name,
            x.parameter, x.result, x.measured_value, x.comments, DATE(i.completed_at), {_TYPE}
            FROM inspection_results x JOIN inspection_runs i ON i.id = x.run_id JOIN work_orders w ON w.id = i.work_order_id
            JOIN sites s ON s.id = i.site_id LEFT JOIN regions r ON r.id = s.region_id
            LEFT JOIN assets a ON a.id = i.asset_id LEFT JOIN equipment_types e ON e.id = a.equipment_type_id
            WHERE (:region = '' OR r.name = :region) ORDER BY x.id""",
        "type_column": 11,
    },
    "approvals": {
        "title": "Approval status", "description": "Every submission for manager approval and its decision.",
        "columns": ["Approval", "Work order", "Site ID", "Site name", "Region", "Decision", "Manager", "Decided", "Reason", "Record type"],
        "sql": f"""SELECT COALESCE(x.source_id, 'APR-' || printf('%06d', x.id)), COALESCE(w.source_id, 'WO-' || printf('%06d', w.id)), {_SITE},
            x.decision, m.name, DATE(x.decided_at), x.rejection_reason, {_TYPE}
            FROM manager_approvals x JOIN inspection_runs i ON i.id = x.run_id JOIN work_orders w ON w.id = i.work_order_id
            JOIN sites s ON s.id = i.site_id LEFT JOIN regions r ON r.id = s.region_id LEFT JOIN maintenance_managers m ON m.id = x.manager_id
            WHERE (:region = '' OR r.name = :region) ORDER BY x.id DESC""",
        "states": {5: st.APPROVAL}, "type_column": 9,
    },
}
KIND = Literal["site", "equipment", "region", "work_order_status", "compliance", "overdue", "defects", "corrective_actions",
               "technicians", "inspection_results", "approvals"]


def _build(db, kind: str, region: str, limit: int | None) -> dict[str, Any]:
    spec = REPORTS.get(kind)
    if spec is None:
        raise NotFoundError("Unknown report.")
    params = {"region": region.strip(), "today": reference_date().isoformat()}
    rows, count, demo, counted, total = [], 0, 0, 0, 0
    states = spec.get("states", {})
    for raw in db.execute(text(spec["sql"]), params).yield_per(5000):
        count += 1
        if "type_column" in spec:
            demo += raw[spec["type_column"]] == "Demonstration"
        else:
            counted += raw[spec["counted_in"]] or 0
            total += raw[spec["of"]] or 0
        if limit is None or len(rows) < limit:
            row = list(raw)
            for index, vocabulary in states.items():
                row[index] = st.state(vocabulary, row[index]).replace("_", " ").capitalize()
            rows.append(row)
        if count >= MAX_ROWS:
            break
    if "type_column" in spec:
        parts = {"operational": count - demo, "demonstration": demo, "of": "rows"}
    else:
        parts = {"operational": total - counted, "demonstration": counted, "of": "records counted"}
    return {"kind": kind, "title": spec["title"], "description": spec["description"], "columns": spec["columns"], "rows": rows,
            "row_count": count, "reference_date": params["today"], "region": params["region"] or None, "composition": parts,
            "disclosure": DISCLOSURE if parts["demonstration"] else None}


@router.get("", summary="The maintenance reports that can be produced")
def list_reports() -> dict[str, Any]:
    return {"items": [{"kind": kind, "title": spec["title"], "description": spec["description"]} for kind, spec in REPORTS.items()],
            "formats": ["xlsx"], "note": "Network-wide reports download as Excel. The maintenance report of one site is produced as a PDF document."}


@router.get("/{kind}", summary="One report: the first rows on screen, with the number of rows in full")
def report(db: Db, kind: KIND, region: Text = "") -> dict[str, Any]:
    return {**_build(db, kind, region, PREVIEW_ROWS), "preview_rows": PREVIEW_ROWS}


@router.get("/{kind}/download", summary="One report in full, as an Excel workbook", response_class=Response)
def download(db: Db, kind: KIND, region: Text = "") -> Response:
    data = _build(db, kind, region, None)
    book = Workbook(write_only=True)
    sheet = book.create_sheet("Report")
    bold = Font(bold=True)

    def styled(values, font=bold):
        from openpyxl.cell import WriteOnlyCell
        cells = []
        for value in values:
            cell = WriteOnlyCell(sheet, value=value)
            cell.font = font
            cells.append(cell)
        return cells

    sheet.append(styled([data["title"]]))
    sheet.append([data["description"]])
    sheet.append([f"Reference date: {data['reference_date']}" + (f" · Region: {data['region']}" if data["region"] else "")])
    parts = data["composition"]
    sheet.append([f"{parts['demonstration']:,} demonstration and {parts['operational']:,} operational {parts['of']}."])
    if data["disclosure"]:
        sheet.append(styled([data["disclosure"]]))
    sheet.append([])
    sheet.append(styled(data["columns"]))
    for row in data["rows"]:
        # Text that a spreadsheet would run as a formula is written as plain text.
        sheet.append([("'" + v) if isinstance(v, str) and v[:1] in "=+-@" else v for v in row])
    buffer = io.BytesIO()
    book.save(buffer)
    name = f"maintenance_{kind}_{dt.date.today().isoformat()}.xlsx"
    return Response(buffer.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


# ------------------------------------------------------------------------------------------------ report of one site

site_router = APIRouter(prefix="/api/maintenance/site-reports", tags=["Maintenance reports"])
REPORT_KIND = Literal["complete", "preventive", "work_orders", "inspections", "defects", "equipment", "approvals", "last"]
PERIOD = Literal["all", "30d", "90d", "6m", "12m", "custom"]


class SiteReportRequest(BaseModel):
    kind: REPORT_KIND = "complete"
    period: PERIOD = "all"
    date_from: dt.date | None = None
    date_to: dt.date | None = None


@site_router.get("", summary="The site report types and reporting periods that can be chosen")
def site_report_catalogue() -> dict[str, Any]:
    return site_report.catalogue()


@site_router.get("/{site_id}", summary="The maintenance report of one site, as data: preview and Site Maintenance 360")
def site_report_data(db: Db, site_id: RecordId, kind: REPORT_KIND = "complete", period: PERIOD = "all",
                     date_from: dt.date | None = None, date_to: dt.date | None = None) -> dict[str, Any]:
    site = get_or_404(db, Site, site_id, "site")
    data = site_report.build(db, site, kind, period, date_from, date_to)
    for item in data["evidence"]["files"]:
        item.pop("stored_name", None)  # the name in the evidence folder is never returned
    return data


@site_router.post("/{site_id}/pdf", summary="The maintenance report of one site as a PDF document", response_class=Response)
def site_report_pdf(db: Db, user: User, site_id: RecordId, body: SiteReportRequest) -> Response:
    from app.maintenance.site_report_pdf import render

    site = get_or_404(db, Site, site_id, "site")
    data = site_report.build(db, site, body.kind, body.period, body.date_from, body.date_to)
    now = dt.datetime.now().replace(microsecond=0)
    code = "".join(ch for ch in site.site_code if ch.isalnum() or ch in "-_") or str(site.id)
    number = f"KNOT-SMR-{code}-{now:%Y%m%d-%H%M%S}"
    pdf = render(data, reference=number, generated=now.isoformat(sep=" ", timespec="minutes"), generated_by=user.name if user else None,
                 evidence_dir=get_settings().evidence_dir)
    # Who produced which report of which site, and when. The report itself is not stored.
    audit(db, user, "site", site.id, "report_generated", after=body.kind, comment=number,
          details={"kind": body.kind, "period": data["period"]["label"], "reference": number})
    db.commit()
    name = f"{number}_{body.kind}.pdf"
    return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{name}"', "X-Report-Reference": number})
