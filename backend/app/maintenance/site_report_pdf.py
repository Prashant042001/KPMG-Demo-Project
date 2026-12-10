"""Renders the report of one site (``site_report.build``) as a PDF document: cover, executive summary, the chosen
sections as tables with repeated headings, and a closing status summary. Wide tables are set on landscape pages.

Only what the data holds is printed. A missing value reads "Not recorded"; an evidence placeholder is counted as a
placeholder and never shown as a photograph; a pending or returned activity is named as such.
"""
from __future__ import annotations

import io
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas as pdfcanvas
from reportlab.platypus import (
    BaseDocTemplate, Frame, Image, KeepTogether, NextPageTemplate, PageBreak, PageTemplate, Paragraph, Spacer, Table, TableStyle,
)

NAVY, PURPLE, INK, MUTED, LINE, SOFT = (colors.HexColor(c) for c in ("#0b1f4d", "#4f2d9e", "#1d2433", "#667085", "#d0d5dd", "#f4f5f8"))
RED, AMBER, GREEN = (colors.HexColor(c) for c in ("#b42318", "#b54708", "#067647"))
MISSING = "Not recorded"
MARGIN = 16 * mm


def _fonts() -> tuple[str, str]:
    """A font with the full Latin range when the machine has one (degree signs, dashes); otherwise the built-in face."""
    regular, bold = Path("C:/Windows/Fonts/arial.ttf"), Path("C:/Windows/Fonts/arialbd.ttf")
    if regular.is_file() and bold.is_file():
        try:
            if "KnotSans" not in pdfmetrics.getRegisteredFontNames():
                pdfmetrics.registerFont(TTFont("KnotSans", str(regular)))
                pdfmetrics.registerFont(TTFont("KnotSans-Bold", str(bold)))
            return "KnotSans", "KnotSans-Bold"
        except Exception:  # an unreadable font file is no reason to fail a report
            pass
    return "Helvetica", "Helvetica-Bold"


def _words(value: str | None) -> str:
    return (value or "").replace("_", " ").strip().capitalize()


def _when(value: str | None, time: bool = False) -> str | None:
    if not value:
        return None
    return value[:16].replace("T", " ") if time else value[:10]


class _Canvas(pdfcanvas.Canvas):
    """Draws the running header and footer once the number of pages is known ("Page 3 of 12")."""

    def __init__(self, *args, meta: dict[str, str], fonts: tuple[str, str], **kwargs):
        super().__init__(*args, **kwargs)
        self._pages: list[dict] = []
        self._meta, self._fonts = meta, fonts

    def showPage(self):
        self._pages.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        total = len(self._pages)
        for number, state in enumerate(self._pages, start=1):
            self.__dict__.update(state)
            if number > 1:
                self._furniture(number, total)
            super().showPage()
        super().save()

    def _furniture(self, number: int, total: int) -> None:
        width, height = self._pagesize
        regular, bold = self._fonts
        self.saveState()
        self.setStrokeColor(LINE)
        self.setLineWidth(0.5)
        self.line(MARGIN, height - 13 * mm, width - MARGIN, height - 13 * mm)
        self.line(MARGIN, 12 * mm, width - MARGIN, 12 * mm)
        self.setFillColor(NAVY)
        self.setFont(bold, 8)
        self.drawString(MARGIN, height - 10.5 * mm, "KNOT")
        self.setFillColor(MUTED)
        self.setFont(regular, 8)
        self.drawString(MARGIN + 11 * mm, height - 10.5 * mm, self._meta["title"])
        self.drawRightString(width - MARGIN, height - 10.5 * mm, f"Site {self._meta['site_id']}  ·  {self._meta['reference']}")
        self.drawString(MARGIN, 8 * mm, f"Generated {self._meta['generated']}  ·  Reference date {self._meta['reference_date']}")
        self.drawRightString(width - MARGIN, 8 * mm, f"Page {number} of {total}")
        self.restoreState()


def render(data: dict[str, Any], *, reference: str, generated: str, generated_by: str | None, evidence_dir: Path | None = None) -> bytes:
    regular, bold = _fonts()
    body = ParagraphStyle("body", fontName=regular, fontSize=8.5, leading=11.5, textColor=INK)
    cell = ParagraphStyle("cell", parent=body, fontSize=7.5, leading=9.5)
    head = ParagraphStyle("head", parent=cell, fontName=bold, textColor=colors.white)
    small = ParagraphStyle("small", parent=body, fontSize=7.5, leading=10, textColor=MUTED)
    h1 = ParagraphStyle("h1", parent=body, fontName=bold, fontSize=13, leading=17, textColor=NAVY, spaceBefore=4, spaceAfter=5, keepWithNext=1)
    h2 = ParagraphStyle("h2", parent=body, fontName=bold, fontSize=9.5, leading=13, textColor=NAVY, spaceBefore=7, spaceAfter=3, keepWithNext=1)
    right = ParagraphStyle("right", parent=cell, alignment=TA_RIGHT)
    site, summary = data["site"], data["summary"]
    portrait_width, landscape_width = A4[0] - 2 * MARGIN, A4[1] - 2 * MARGIN

    def text(value, style=cell, missing=MISSING) -> Paragraph:
        if value is None or value == "":
            return Paragraph(f'<font color="#98a2b3">{escape(missing)}</font>', style)
        return Paragraph(escape(str(value)).replace("\n", "<br/>"), style)

    def toned(value: str | None, tone: colors.Color | None) -> Paragraph:
        if not value:
            return text(None)
        return Paragraph(f'<font color="{tone.hexval().replace("0x", "#")}"><b>{escape(value)}</b></font>' if tone else escape(value), cell)

    def state(value: str | None) -> Paragraph:
        tone = {"approved": GREEN, "completed": GREEN, "verified": GREEN, "closed": GREEN, "resolved": GREEN, "final": GREEN,
                "pending_approval": AMBER, "pending": AMBER, "rework": AMBER, "returned": AMBER, "in_progress": AMBER, "submitted": AMBER,
                "overdue": RED, "rejected": RED, "open": RED}.get(value or "")
        return toned(_words(value) if value else None, tone)

    def table(columns: list[tuple[str, float]], rows: list[list], width: float, empty: str) -> Table | Paragraph:
        if not rows:
            return Paragraph(escape(empty), small)
        total = sum(share for _, share in columns)
        grid = Table([[Paragraph(escape(label), head) for label, _ in columns]] + rows, colWidths=[width * share / total for _, share in columns], repeatRows=1)
        grid.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), NAVY), ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, SOFT]), ("LINEBELOW", (0, 0), (-1, -1), 0.35, LINE),
            ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4), ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ]))
        return grid

    def facts(pairs: list[tuple[str, Any]], width: float, columns: int = 2) -> Table:
        cells = [[Paragraph(f'<font color="#667085">{escape(label)}</font>', cell), text(value)] for label, value in pairs]
        while len(cells) % columns:
            cells.append([Paragraph("", cell), Paragraph("", cell)])
        per = len(cells) // columns
        rows = [sum((cells[c * per + r] for c in range(columns)), []) for r in range(per)]
        unit = width / columns
        grid = Table(rows, colWidths=[unit * 0.36, unit * 0.64] * columns)
        grid.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LINEBELOW", (0, 0), (-1, -1), 0.35, LINE),
                                  ("LEFTPADDING", (0, 0), (-1, -1), 3), ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
        return grid

    def figures(items: list[tuple[str, Any, colors.Color | None]], width: float) -> Table:
        value_style = ParagraphStyle("figure", parent=body, fontName=bold, fontSize=14, leading=17, textColor=NAVY)
        per_row = 4
        rows = []
        for start in range(0, len(items), per_row):
            chunk = items[start:start + per_row] + [("", "", None)] * (per_row - len(items[start:start + per_row]))
            rows.append([[Paragraph(f'<font color="{(tone or NAVY).hexval().replace("0x", "#")}">{escape(str(value))}</font>', value_style),
                          Paragraph(escape(label), small)] if label else "" for label, value, tone in chunk])
        grid = Table(rows, colWidths=[width / per_row] * per_row)
        grid.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.5, LINE), ("INNERGRID", (0, 0), (-1, -1), 0.5, LINE), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                                  ("LEFTPADDING", (0, 0), (-1, -1), 7), ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
        return grid

    equipment = lambda e: None if e is None else f"{e['type']} · {e['reference']}"  # noqa: E731
    coordinates = None if site["latitude"] is None else f"{site['latitude']:.6f}, {site['longitude']:.6f}"
    story: list = []
    section = [0]

    def heading(title: str, note: str | None = None) -> None:
        section[0] += 1
        story.append(Paragraph(f"{section[0]}. {escape(title)}", h1))
        if note:
            story.append(Paragraph(escape(note), small))
            story.append(Spacer(1, 4))

    def page(orientation: str) -> None:
        story.append(NextPageTemplate(orientation))
        story.append(PageBreak())

    # ---------------------------------------------------------------------------------------------------- cover
    story += [Spacer(1, 74 * mm), Paragraph("SITE MAINTENANCE REPORT", ParagraphStyle("kicker", parent=body, fontName=bold, fontSize=9, textColor=PURPLE, leading=12)),
              Spacer(1, 3 * mm), Paragraph(escape(data["title"]), ParagraphStyle("title", parent=body, fontName=bold, fontSize=24, leading=29, textColor=NAVY)),
              Spacer(1, 3 * mm), Paragraph(escape(f"{site['name'] or 'Unnamed site'} · Site ID {site['site_id']}"), ParagraphStyle("sub", parent=body, fontSize=13, leading=17, textColor=INK)),
              Spacer(1, 12 * mm),
              facts([("Site ID", site["site_id"]), ("Site name", site["name"]), ("Operator", site["operator"]), ("Region", site["region"]),
                     ("District / area", site["district"] or site["locality"]), ("Site type", site["site_type"]),
                     ("Reporting period", data["period"]["label"]), ("Report reference", reference),
                     ("Generated", generated), ("Generated by", generated_by or "No acting user selected")], portrait_width),
              Spacer(1, 8 * mm), Paragraph(escape(data["description"]), small)]
    if data["source_note"]:
        story += [Spacer(1, 3 * mm), Paragraph(escape(data["source_note"]), small)]
    page("portrait")

    # ------------------------------------------------------------------------------------------ executive summary
    heading("Executive summary", f"Figures are for Site {site['site_id']} and the reporting period only, measured against the reference date {data['reference_date']}.")
    if not data["has_activity"]:
        story.append(Paragraph(f"<b>{escape(data['message'])}</b>", body))
    else:
        latest = data["latest"]
        lines = [f"{summary['equipment_records']} equipment records are held for the site; {summary['equipment_verified']} are verified on site."]
        if data["kind"] == "last" and latest:
            lines.append(f"The latest recorded maintenance activity is work order {latest['work_order']} on {equipment(latest['equipment']) or 'the site'}, "
                         f"recorded {_when(latest['at'], True) or 'without a date'}. Its status is {_words(latest['state']).lower()}.")
        else:
            lines.append(f"{summary['schedules']} maintenance schedules fall in the period: {summary['schedules_completed']} completed, "
                         f"{summary['schedules_overdue']} overdue and {summary['schedules_upcoming']} upcoming.")
            lines.append(f"{summary['work_orders']} work orders ({summary['work_orders_open']} still open) and {summary['inspections']} inspections are recorded, "
                         f"with {summary['checks_passed']} checks passed and {summary['checks_failed']} failed.")
        lines.append(f"{summary['defects_open']} defects are open ({summary['defects_critical_open']} critical); {summary['corrective_actions_pending']} corrective actions are pending, "
                     f"{summary['corrective_actions_overdue']} past their target date.")
        if summary["approvals_pending"]:
            lines.append(f"{summary['approvals_pending']} of {summary['approvals']} submissions await a manager's decision. Work awaiting approval is not approved work.")
        for line in lines:
            story.append(Paragraph(escape(line), body))
            story.append(Spacer(1, 2))
        story.append(Spacer(1, 5))
        story.append(figures([
            ("Equipment records", summary["equipment_records"], None), ("Schedules in period", summary["schedules"], None),
            ("Overdue schedules", summary["schedules_overdue"], RED if summary["schedules_overdue"] else None), ("Work orders", summary["work_orders"], None),
            ("Inspections", summary["inspections"], None), ("Open defects", summary["defects_open"], RED if summary["defects_open"] else None),
            ("Pending corrective actions", summary["corrective_actions_pending"], AMBER if summary["corrective_actions_pending"] else None),
            ("Pending approvals", summary["approvals_pending"], AMBER if summary["approvals_pending"] else None)], portrait_width))

    sections = data["sections"]
    # ------------------------------------------------------------------------------------------------- location
    if "location" in sections:
        story.append(Spacer(1, 8))
        heading("Site location and details")
        story.append(facts([
            ("Address", site["address"]), ("Locality", site["locality"]), ("Region", site["region"]), ("District / area", site["district"]),
            ("Latitude", None if site["latitude"] is None else f"{site['latitude']:.6f}"), ("Longitude", None if site["longitude"] is None else f"{site['longitude']:.6f}"),
            ("Coordinates", {"source": "As given in the source", "corrected": "Corrected: latitude and longitude were exchanged in the source",
                             "needs_confirmation": "Need confirmation"}.get(site["coordinate_status"], _words(site["coordinate_status"]) or None)),
            ("Site status", _words(site["status"]) or None), ("Site type", site["site_type"]), ("Structure", site["structure_type"]),
            ("Technologies", ", ".join(site["technologies"]) or None), ("Power source", site["power_source"]),
            ("Site record verified", "Yes" if site["is_verified"] else "Not verified"), ("Source file", site["source_file"])], portrait_width))
        story.append(Spacer(1, 3))
        story.append(Paragraph("A location map is not printed: no map source is available without an internet connection." + (f" Coordinates: {coordinates}." if coordinates else " No coordinates are recorded."), small))

    # ------------------------------------------------------------------------------------------------ equipment
    if "equipment" in sections:
        page("landscape")
        heading("Equipment inventory", "Every equipment record held for the site. A record is not a verified physical asset until it is verified on site.")
        story.append(table([("Equipment ID", 15), ("Type", 14), ("Manufacturer", 11), ("Model", 9), ("Serial number", 10), ("Installed", 8), ("Condition", 9), ("Status", 9), ("Verification", 9), ("Record source", 12)],
                           [[text(e["reference"]), text(e["type"]), text(e["manufacturer"]), text(e["model"]), text(e["serial_number"]), text(e["installed_on"]),
                             text(_words(e["condition"]) or None), text(_words(e["status"]) or None), toned("Verified", GREEN) if e["is_verified"] else text("Not verified"),
                             text("Demonstration dataset" if e["demonstration"] else "Operator source files", small)] for e in data["equipment"]],
                           landscape_width, "No equipment record is held for this site."))
    if "equipment_maintenance" in sections:
        story.append(Spacer(1, 8))
        heading("Maintenance by equipment", "Maintenance recorded against each equipment record in the reporting period.")
        story.append(table([("Equipment ID", 18), ("Type", 18), ("Schedules", 9), ("Completed", 9), ("Work orders", 10), ("Inspections", 10), ("Open defects", 10), ("Last inspection", 12)],
                           [[text(e["reference"]), text(e["type"])] + [text(e["maintenance"][k], right) for k in ("schedules", "completed", "work_orders", "inspections", "open_defects")]
                            + [text(e["maintenance"]["last_inspection"], missing="None recorded")] for e in data["equipment"]],
                           landscape_width, "No equipment record is held for this site."))

    # ------------------------------------------------------------------------------------------------ schedules
    if "schedules" in sections:
        page("landscape")
        heading("Preventive maintenance summary", "The schedule of the site in the reporting period. Frequency and policy are the proposed baseline of the equipment type where the schedule names none.")
        story.append(table([("Schedule", 15), ("Equipment", 20), ("Maintenance type", 12), ("Frequency", 15), ("Due date", 8), ("Last completed", 9), ("Status", 9), ("Policy", 11), ("Work order", 11)],
                           [[text(s["reference"]), text(equipment(s["equipment"]), missing="Site level"), text(_words(s["maintenance_type"]) or None), text(_words(s["frequency"]) or None),
                             text(s["due_date"]), text(s["last_completed_on"]), state("overdue" if s["timing"] == "overdue" else s["state"]), text(s["policy"]),
                             text(s["work_order"], missing="None raised")] for s in data["schedules"]],
                           landscape_width, "No maintenance schedule of this site falls in the reporting period."))

    # ---------------------------------------------------------------------------------------------- work orders
    if "work_orders" in sections:
        page("landscape")
        heading("Maintenance activities and work orders", "A work order awaiting approval has been carried out and submitted; it is not approved.")
        story.append(table([("Work order", 12.5), ("Equipment", 15), ("Description / type", 12), ("Priority", 6.5), ("Created", 7), ("Planned / due", 8), ("Technician", 10), ("Carried out", 9), ("Work performed", 13), ("Status", 9), ("Approval", 7), ("Remarks", 9)],
                           [[text(o["reference"]), text(equipment(o["equipment"]), missing="Site level"), text(o["description"] or _words(o["work_type"]) or None), text(o["priority"]),
                             text(o["created_on"]), text(" / ".join(v for v in (o["planned_date"], o["due_date"]) if v) or None), text(o["technician"], missing="Unassigned"),
                             text(_when(o["completed_at"] or o["started_at"], True)), text(o["work_performed"]), state(o["state"]), state(o["approval"]), text(o["remarks"])]
                            for o in data["work_orders"]], landscape_width, "No work order of this site falls in the reporting period."))

    # ---------------------------------------------------------------------------------------------- inspections
    def inspection_blocks(runs: list[dict[str, Any]], width: float) -> None:
        if not runs:
            story.append(Paragraph("No inspection of this site falls in the reporting period.", small))
        for run in runs:
            top = [Paragraph(f"Inspection {escape(run['reference'])} · {escape(equipment(run['equipment']) or 'Site level')}", h2),
                   facts([("Work order", run["work_order"]), ("Checklist", run["checklist"]), ("Inspected", _when(run["completed_at"] or run["started_at"], True)),
                          ("Technician", run["technician"]), ("Inspection status", _words(run["state"])),
                          ("Result", f"{run['passed']} passed · {run['failed']} failed · {run['not_applicable']} not applicable"),
                          ("Technician remarks", run["comments"]),
                          ("Evidence", "No file uploaded" + (f" ({run['placeholder_evidence']} placeholder without a file)" if run["placeholder_evidence"] else ""))], width),
                   Spacer(1, 3)]
            rows = [[text(r["parameter"]), text(r["activity"]), text(r["acceptance"]),
                     toned({"PASS": "Pass", "FAIL": "Fail", "NA": "Not applicable"}.get((r["result"] or "").upper(), r["result"]), {"PASS": GREEN, "FAIL": RED}.get((r["result"] or "").upper())),
                     text(" ".join(v for v in (r["measured_value"], r["unit"]) if v) or None), text(r["comments"])] for r in run["results"]]
            rows += [[text(name), text(None, missing="—"), text(None, missing="—"), toned("Not recorded", AMBER), text(None), text("Checklist parameter with no recorded result.", small)] for name in run["not_recorded"]]
            grid = table([("Checklist parameter", 18), ("Activity / method", 12), ("Acceptance criteria", 24), ("Result", 8), ("Measured", 9), ("Technician comments", 22)], rows, width, "No checklist result is recorded for this inspection.")
            story.append(KeepTogether(top + ([grid] if len(rows) <= 8 else [])))
            if len(rows) > 8:
                story.append(grid)
            story.append(Spacer(1, 6))

    if "inspections" in sections:
        page("landscape")
        heading("Inspection and checklist details", "Each inspection with every checklist parameter recorded. A parameter of the checklist with no result is listed as not recorded.")
        inspection_blocks(data["inspections"], landscape_width)

    # -------------------------------------------------------------------------------------------------- defects
    def defect_table(width: float) -> None:
        rows = []
        for d in data["defects"]:
            actions = d["actions"] or [None]
            for index, a in enumerate(actions):
                first = index == 0
                rows.append([
                    text(d["reference"] if first else ""), text(equipment(d["equipment"]) if first else "", missing="Site level"), text(d["description"] if first else ""),
                    toned(d["severity"], RED if d["severity"] in ("Critical", "High") else None) if first else text(""),
                    text((d["identified_on"] or "") + (" (inspection date)" if d["identified_from_inspection"] else "") if first else "", missing=MISSING if first else ""),
                    state(d["state"]) if first else text(""),
                    text(None, missing="No corrective action recorded") if a is None else text((a["description"] or "") + (" (recommended)" if a["description_is_recommendation"] else "") or None),
                    text(a and a["assigned_to"], missing="Unassigned" if a else ""), text(a and a["target_date"], missing=MISSING if a else ""),
                    text(a and _when(a["completed_at"]), missing="Not completed" if a else ""),
                    (state("overdue") if a["overdue"] else state(a["state"])) if a else text(""),
                    text("Escalated" if d["escalated"] else "No") if first else text("")])
        story.append(table([("Defect", 10), ("Equipment", 14), ("Description", 16), ("Severity", 6), ("Identified", 8), ("Status", 7), ("Corrective action", 15), ("Assigned to", 9), ("Target", 7), ("Completed", 7), ("Action status", 7), ("Escalated", 6)],
                           rows, width, "No defect of this site falls in the reporting period."))

    if "defects" in sections:
        page("landscape")
        heading("Defects and corrective actions", "A corrective action marked (recommended) is the action recommended with the defect; no separate action text was recorded.")
        defect_table(landscape_width)

    # ------------------------------------------------------------------------------------------------- evidence
    def evidence_block(width: float) -> None:
        files = data["evidence"]["files"]
        story.append(table([("File", 22), ("Category", 12), ("Attached to", 14), ("Work order", 14), ("Uploaded", 12), ("Uploaded by", 13), ("Note", 13)],
                           [[text(f["name"]), text(_words(f["category"])), text(_words(f["attached_to"])), text(f["work_order"], missing="—"), text(_when(f["uploaded_at"], True)),
                             text(f["uploaded_by"]), text(f["note"], missing="—")] for f in files], width, "No evidence file has been uploaded for the records in this report."))
        if data["evidence"]["placeholders"]:
            story.append(Spacer(1, 3))
            story.append(Paragraph(f"{data['evidence']['placeholders']} evidence placeholder(s) exist for these inspections. A placeholder holds no file: it is not a photograph and is not evidence.", small))
        for f in files:
            path = evidence_dir / f["stored_name"] if evidence_dir and f["content_type"].startswith("image/") else None
            if path is None or not path.is_file():
                continue
            try:
                picture = Image(str(path))
                scale = min(85 * mm / picture.imageWidth, 60 * mm / picture.imageHeight, 1)
                picture.drawWidth, picture.drawHeight = picture.imageWidth * scale, picture.imageHeight * scale
                story.append(KeepTogether([Spacer(1, 5), picture, Paragraph(escape(f"{f['name']} · {_words(f['category'])} · uploaded {_when(f['uploaded_at'], True) or ''} by {f['uploaded_by'] or 'unknown'}"), small)]))
            except Exception:  # a file that is not a readable image is listed above and simply not embedded
                continue

    if "evidence" in sections:
        page("portrait")
        heading("Maintenance evidence", "Files uploaded in KNOT against the work orders, defects and corrective actions of this report.")
        evidence_block(portrait_width)

    # ------------------------------------------------------------------------------------------------ approvals
    def approvals_block(width: float) -> None:
        story.append(table([("Work order", 14), ("Inspection", 14), ("Submitted by", 13), ("Submitted", 11), ("Manager", 12), ("Decision", 10), ("Decided", 10), ("Comments / reason", 16)],
                           [[text(a["work_order"]), text(a["inspection"]), text(a["submitted_by"]), text(_when(a["submitted_at"], True)), text(a["manager"], missing="Not assigned"),
                             state(a["decision"]), text(_when(a["decided_at"], True), missing="No decision yet"), text(" ".join(v for v in (a["comments"], a["reason"]) if v) or None, missing="—")]
                            for a in data["approvals"]], width, "No submission for approval falls in the reporting period."))
        story.append(Paragraph("Audited changes", h2))
        story.append(table([("When", 13), ("Record", 14), ("Change", 16), ("From", 11), ("To", 11), ("By", 14), ("Comment", 21)],
                           [[text(_when(e["at"], True)), text(f"{_words(e['entity_type'])} #{e['entity_id']}"), text(_words(e["action"])), text(_words(e["from"]) or None, missing="—"),
                             text(_words(e["to"]) or None, missing="—"), text(" · ".join(v for v in (e["user"], e["role"]) if v) or None), text(e["comment"], missing="—")] for e in data["audit"]],
                           width, "No change has been made to these records in KNOT, so the audit history is empty. Imported records are not audit events."))

    if "approvals" in sections:
        page("landscape")
        heading("Approval and audit trail", "Decisions recorded by managers. A submission with no decision is pending; it is not an approval.")
        approvals_block(landscape_width)

    # ------------------------------------------------------------------------------------- last maintenance report
    if "last" in sections:
        page("landscape")
        heading("Latest recorded maintenance activity")
        if not data["has_activity"]:
            story.append(Paragraph(f"<b>{escape(data['message'])}</b>", body))
        else:
            order = data["work_orders"][0]
            outcome = {"approved": "Approved by a manager.", "pending_approval": "Carried out and submitted; awaiting a manager's decision. It is not approved.",
                       "rework": "Returned for rework by the manager; the work is not accepted yet.", "rejected": "Rejected by the manager.",
                       "in_progress": "In progress; the inspection is not complete.", "assigned": "Assigned; the work has not started.", "open": "Open; not yet assigned.",
                       "cancelled": "Cancelled."}.get(order["state"], _words(order["state"]))
            story.append(facts([("Work order", order["reference"]), ("Equipment", equipment(order["equipment"])), ("Description", order["description"] or _words(order["work_type"]) or None),
                                ("Priority", order["priority"]), ("Planned date", order["planned_date"]), ("Carried out", _when(order["completed_at"] or order["started_at"], True)),
                                ("Technician", order["technician"]), ("Work performed", order["work_performed"]), ("Technician remarks", order["remarks"]),
                                ("Stored report", _words(order["report_state"]) or None), ("Overall outcome", outcome), ("Site coordinates", coordinates)], landscape_width))
            story.append(Paragraph("Checklist and recorded results", h2))
            inspection_blocks(data["inspections"], landscape_width)
            story.append(Paragraph("Failed checks, defects and corrective action", h2))
            defect_table(landscape_width)
            story.append(Paragraph("Evidence", h2))
            evidence_block(landscape_width)
            story.append(Paragraph("Approval", h2))
            approvals_block(landscape_width)

    # -------------------------------------------------------------------------------------------------- summary
    page("portrait")
    heading("Overall site maintenance summary", f"Site {site['site_id']}, {data['period']['label']}. Counted from the records listed in this report.")
    latest = data["latest"]
    story.append(facts([
        ("Scheduled maintenance", summary["schedules"]), ("Completed maintenance", summary["schedules_completed"]), ("Overdue maintenance", summary["schedules_overdue"]),
        ("Upcoming maintenance", summary["schedules_upcoming"]), ("Next due date", summary["next_due"]), ("Work orders", summary["work_orders"]),
        ("Open work orders", summary["work_orders_open"]), ("Inspections", summary["inspections"]),
        ("Checklist results", f"{summary['checks_passed']} passed · {summary['checks_failed']} failed · {summary['checks_not_applicable']} not applicable"),
        ("Open defects", f"{summary['defects_open']} ({summary['defects_critical_open']} critical)"), ("Pending corrective actions", f"{summary['corrective_actions_pending']} ({summary['corrective_actions_overdue']} past target date)"),
        ("Pending approvals", f"{summary['approvals_pending']} of {summary['approvals']}"), ("Evidence files uploaded", summary["evidence_files"]),
        ("Latest recorded activity", None if latest is None else f"{latest['work_order']} · {_when(latest['at'], True) or 'no date'} · {_words(latest['state']).lower()}")], portrait_width))
    story.append(Spacer(1, 6))
    if data["source_note"]:
        story.append(Paragraph(escape(data["source_note"]), small))
    story.append(Paragraph(f"Report {escape(reference)} · generated {escape(generated)} from the KNOT database. Values shown as “{MISSING}” are not held in the database and were not filled in.", small))

    # ----------------------------------------------------------------------------------------------------- build
    def cover(canvas, _doc) -> None:
        width, height = A4
        canvas.saveState()
        canvas.setFillColor(NAVY)
        canvas.rect(0, height - 62 * mm, width, 62 * mm, stroke=0, fill=1)
        canvas.setFillColor(PURPLE)
        canvas.rect(0, height - 64 * mm, width, 2 * mm, stroke=0, fill=1)
        x, y = MARGIN, height - 36 * mm
        canvas.setFillColor(colors.white)
        canvas.roundRect(x, y, 14 * mm, 14 * mm, 3 * mm, stroke=0, fill=1)
        canvas.setLineWidth(1.6)
        canvas.setStrokeColor(colors.HexColor("#7fa6ff"))
        canvas.circle(x + 8.5 * mm, y + 7 * mm, 2.9 * mm, stroke=1, fill=0)
        canvas.setStrokeColor(NAVY)
        canvas.circle(x + 5.5 * mm, y + 7 * mm, 2.9 * mm, stroke=1, fill=0)
        canvas.setFillColor(colors.white)
        canvas.setFont(bold, 22)
        canvas.drawString(x + 19 * mm, y + 6.5 * mm, "KNOT")
        canvas.setFont(regular, 9.5)
        canvas.drawString(x + 19 * mm, y + 1.5 * mm, "KPMG Network Optimization Tool")
        canvas.setFillColor(MUTED)
        canvas.setFont(regular, 8)
        canvas.drawString(MARGIN, 12 * mm, f"{reference}  ·  Generated {generated}")
        canvas.restoreState()

    buffer = io.BytesIO()
    document = BaseDocTemplate(buffer, pagesize=A4, leftMargin=MARGIN, rightMargin=MARGIN, topMargin=18 * mm, bottomMargin=16 * mm,
                               title=f"{data['title']} - Site {site['site_id']}", author="KNOT", subject=reference)
    wide = landscape(A4)
    document.addPageTemplates([
        PageTemplate(id="cover", pagesize=A4, frames=[Frame(MARGIN, 16 * mm, portrait_width, A4[1] - 34 * mm, id="cover")], onPage=cover),
        PageTemplate(id="portrait", pagesize=A4, frames=[Frame(MARGIN, 16 * mm, portrait_width, A4[1] - 34 * mm, id="portrait")]),
        PageTemplate(id="landscape", pagesize=wide, frames=[Frame(MARGIN, 16 * mm, landscape_width, wide[1] - 34 * mm, id="landscape")]),
    ])
    meta = {"title": data["title"], "site_id": site["site_id"], "reference": reference, "generated": generated, "reference_date": data["reference_date"]}
    document.build(story, canvasmaker=lambda *args, **kwargs: _Canvas(*args, meta=meta, fonts=(regular, bold), **kwargs))
    return buffer.getvalue()
