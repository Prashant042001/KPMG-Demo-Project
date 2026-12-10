"""Site maintenance reports: the data of one site, the reporting period, the latest activity and the PDF document."""
from __future__ import annotations

import datetime as dt
import io
import re

import pypdfium2 as pdfium
from sqlalchemy import func, select

from app.inventory.models import Site
from app.maintenance.models import AuditEvent

from tests.test_maintenance_api import M, TODAY, ctx, get, ids  # noqa: F401  (ctx is the module fixture, built afresh here)

R = f"{M}/site-reports"


def other_site(ctx) -> int:
    with ctx["factory"]() as s:
        return s.scalar(select(Site.id).where(Site.site_code == "1002"))


def pdf_text(content: bytes) -> str:
    document = pdfium.PdfDocument(io.BytesIO(content))
    return "\n".join(page.get_textpage().get_text_range() for page in document)


def test_catalogue_lists_every_report_type_and_period(ctx):
    data = get(ctx, R)
    assert [k["kind"] for k in data["kinds"]] == ["complete", "preventive", "work_orders", "inspections", "defects", "equipment", "approvals", "last"]
    assert [p["period"] for p in data["periods"]] == ["all", "30d", "90d", "6m", "12m", "custom"]
    assert data["reference_date"] == TODAY.isoformat()
    assert [k["uses_period"] for k in data["kinds"]][-1] is False


def test_complete_report_holds_the_records_of_the_one_site_only(ctx):
    site = ids(ctx)["site"]
    data = get(ctx, f"{R}/{site}")
    assert data["site"]["site_id"] == "1001" and data["kind"] == "complete" and data["has_activity"]
    assert sorted(e["reference"] for e in data["equipment"]) == ["SYN-AST-0001-04", "TESTCO-1001-RECT-1"]
    summary = data["summary"]
    assert (summary["equipment_records"], summary["equipment_verified"]) == (2, 0)
    assert (summary["schedules"], summary["schedules_completed"], summary["schedules_overdue"], summary["schedules_upcoming"]) == (4, 1, 1, 2)
    assert (summary["work_orders"], summary["work_orders_open"], summary["inspections"]) == (1, 1, 1)
    assert (summary["checks_passed"], summary["checks_failed"], summary["checks_not_applicable"]) == (2, 1, 0)
    assert (summary["defects"], summary["defects_open"], summary["defects_critical_open"]) == (1, 1, 1)
    assert (summary["corrective_actions"], summary["corrective_actions_pending"], summary["corrective_actions_overdue"]) == (1, 1, 1)
    assert (summary["approvals"], summary["approvals_pending"]) == (1, 1)
    # A placeholder holds no file: it is counted apart and never as evidence.
    assert (summary["evidence_files"], summary["evidence_placeholders"], data["evidence"]["files"]) == (0, 1, [])
    # Joining results, defects and approvals to the inspection does not repeat rows.
    run = data["inspections"][0]
    assert len(data["inspections"]) == 1 and [r["result"] for r in run["results"]] == ["PASS", "FAIL", "PASS"]
    assert len(data["defects"]) == 1 and len(data["defects"][0]["actions"]) == 1 and data["defects"][0]["actions"][0]["overdue"] is True
    # Work awaiting a decision is reported as pending, not as approved or completed.
    order = data["work_orders"][0]
    assert (order["state"], order["approval"], data["approvals"][0]["decision"], data["approvals"][0]["decided_at"]) == ("pending_approval", "pending", "pending", None)
    # Maintenance stays on the equipment record it was recorded against: none is attached to the source record.
    by_ref = {e["reference"]: e for e in data["equipment"]}
    assert by_ref["TESTCO-1001-RECT-1"]["maintenance"]["work_orders"] == 0 and by_ref["SYN-AST-0001-04"]["maintenance"]["work_orders"] == 1
    source = by_ref["TESTCO-1001-RECT-1"]
    assert source["manufacturer"] == "Delta" and source["serial_number"] is None and source["is_verified"] is False
    assert data["source_note"] and "demonstration" in data["source_note"]


def test_a_site_without_maintenance_says_so_and_borrows_nothing(ctx):
    data = get(ctx, f"{R}/{other_site(ctx)}")
    assert data["site"]["site_id"] == "1002" and len(data["equipment"]) == 3
    assert data["has_activity"] is False and data["message"] and data["latest"] is None
    assert data["work_orders"] == data["inspections"] == data["defects"] == data["approvals"] == data["schedules"] == []
    assert data["summary"]["work_orders"] == data["summary"]["schedules"] == 0
    last = get(ctx, f"{R}/{other_site(ctx)}", kind="last")
    assert last["has_activity"] is False and "no" in last["message"].lower() and last["work_orders"] == []


def test_reporting_period_filters_the_records(ctx):
    site = ids(ctx)["site"]
    recent = get(ctx, f"{R}/{site}", period="30d")
    assert recent["period"]["from"] == (TODAY - dt.timedelta(days=30)).isoformat() and recent["period"]["to"] == TODAY.isoformat()
    assert recent["summary"]["work_orders"] == 0 and recent["summary"]["inspections"] == 0  # the one visit was 40 days before
    assert len(recent["equipment"]) == 2  # the equipment of the site does not depend on the period
    custom = get(ctx, f"{R}/{site}", period="custom", date_from=(TODAY - dt.timedelta(days=45)).isoformat(), date_to=(TODAY - dt.timedelta(days=35)).isoformat())
    assert custom["summary"]["work_orders"] == 1 and custom["summary"]["schedules"] == 1
    client = ctx["client"]
    assert client.get(f"{R}/{site}", params={"period": "custom"}).status_code == 422
    assert client.get(f"{R}/{site}", params={"period": "custom", "date_from": "2026-12-01", "date_to": "2026-11-01"}).status_code == 422
    assert client.get(f"{R}/{site}", params={"period": "week"}).status_code == 422
    assert client.get(f"{R}/{site}", params={"kind": "salaries"}).status_code == 422
    assert client.get(f"{R}/999999").status_code == 404


def test_last_maintenance_report_is_the_latest_activity_only(ctx):
    data = get(ctx, f"{R}/{ids(ctx)['site']}", kind="last", period="30d")  # the period is not applied to the latest activity
    assert data["kind"] == "last" and data["latest"]["work_order"] == data["work_orders"][0]["reference"]
    assert len(data["work_orders"]) == 1 and len(data["inspections"]) == 1 and data["latest"]["state"] == "pending_approval"
    assert data["inspections"][0]["failed"] == 1 and len(data["defects"]) == 1


def test_each_report_type_is_a_real_pdf_scoped_to_the_site(ctx):
    site, client = ids(ctx)["site"], ctx["client"]
    with ctx["factory"]() as s:
        before = s.scalar(select(func.count()).select_from(AuditEvent).where(AuditEvent.action == "report_generated"))
    kinds = [k["kind"] for k in get(ctx, R)["kinds"]]
    for kind in kinds:
        response = client.post(f"{R}/{site}/pdf", json={"kind": kind}, headers={"X-KNOT-User": str(ctx["manager"])})
        assert response.status_code == 200, (kind, response.text)
        assert response.headers["content-type"] == "application/pdf" and response.content.startswith(b"%PDF-") and b"%%EOF" in response.content[-64:]
        name = re.search(r'filename="([^"]+)"', response.headers["content-disposition"]).group(1)
        assert re.fullmatch(rf"KNOT-SMR-1001-\d{{8}}-\d{{6}}_{kind}\.pdf", name), name
        assert response.headers["x-report-reference"] == name.rsplit("_" + kind, 1)[0]
        text = pdf_text(response.content)
        assert "Site 01" in text and "1001" in text and response.headers["x-report-reference"] in text
        assert "Site 02" not in text and "HVAC-1" not in text and "SYN-AST-0002-03" not in text  # nothing of the other site
        assert "Page 2 of" in text
    complete = pdf_text(client.post(f"{R}/{site}/pdf", json={"kind": "complete"}, headers={"X-KNOT-User": str(ctx["manager"])}).content)
    for expected in ("Executive summary", "Equipment inventory", "RECT-1", "Delta", "Not recorded", "Output voltage", "Alarm status", "SYN-WO-1",
                     "Demo Technician 01", "Output voltage low", "Critical", "Demo Manager 01", "Not verified", "Demo Manager 01"):
        assert expected in complete, expected
    assert "Pending" in complete and "not approved" in complete
    with ctx["factory"]() as s:
        events = list(s.scalars(select(AuditEvent).where(AuditEvent.action == "report_generated").order_by(AuditEvent.id)))
    assert len(events) - before == len(kinds) + 1 and events[-1].entity_type == "site" and events[-1].entity_id == site
    assert events[-1].user_name == "Demo Manager 01" and events[-1].comment.startswith("KNOT-SMR-1001-")


def test_pdf_requests_are_validated_and_an_empty_site_gets_a_stated_empty_report(ctx):
    site, client = ids(ctx)["site"], ctx["client"]
    assert client.post(f"{R}/{site}/pdf", json={"kind": "everything"}).status_code == 422
    assert client.post(f"{R}/{site}/pdf", json={"period": "custom"}).status_code == 422
    assert client.post(f"{R}/{site}/pdf", json={"period": "custom", "date_from": "2026-12-05", "date_to": "2026-12-01"}).status_code == 422
    assert client.post(f"{R}/424242/pdf", json={}).status_code == 404
    response = client.post(f"{R}/{other_site(ctx)}/pdf", json={"kind": "last"})
    assert response.status_code == 200
    text = pdf_text(response.content)
    assert "Site 02" in text and "SYN-WO-1" not in text and "Site 01" not in text
    assert get(ctx, f"{R}/{other_site(ctx)}", kind="last")["message"] in " ".join(text.split())


def test_dashboard_gives_scheduled_and_completed_maintenance_by_month(ctx):
    months = get(ctx, f"{M}/dashboard")["monthly"]
    assert [m["month"] for m in months] == sorted(m["month"] for m in months)
    assert sum(m["scheduled"] for m in months) == 4 and sum(m["completed"] for m in months) == 1
    assert all(m["completed"] <= m["scheduled"] for m in months)
