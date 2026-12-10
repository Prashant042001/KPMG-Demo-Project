"""Maintenance management API: figures, lists, the complete workflow, roles, evidence uploads and governance.

The database is built by the migrations in a temporary folder and filled with synthetic records: one source
inventory asset and one demonstration asset on the same site, a checklist, a draft policy, technicians, a manager,
one planned schedule and one imported-style work order that awaits approval.
"""
from __future__ import annotations

import datetime as dt
import io
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.config import BACKEND_DIR, get_settings
from app.db import create_db_engine, get_db
from app.inventory.models import Asset, ImportBatch, ImportIssue, ImportStatus, IssueSeverity, Operator, Region, Site
from app.inventory.seed import seed_reference_data
from app.inventory.models import EquipmentType
from app.main import app
from app.maintenance import consolidate, states as st
from app.maintenance.models import (
    AppUser, AssetMatchCandidate, AuditEvent, ChecklistItem, ChecklistTemplate, CorrectiveAction, Defect, EvidenceRecord,
    InspectionResult, InspectionRun, MaintenancePolicy, MaintenanceReport, MaintenanceSchedule, Manager, ManagerApproval,
    Technician, WorkOrder,
)

M, G, INV = "/api/maintenance", "/api/governance", "/api/inventory"
TODAY = get_settings().demo_reference_date
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


def _alembic(url: str) -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.attributes["configure_logging"] = False
    cfg.set_main_option("sqlalchemy.url", url)
    return cfg


def _fill(s: Session) -> None:
    seed_reference_data(s)
    kinds = {k.code: k for k in s.query(EquipmentType)}
    op = Operator(code="TESTCO", name="Test Operator")
    north = Region(operator=op, name="North")
    site = Site(operator=op, site_code="1001", name="Site 01", region=north, latitude=-24.0, longitude=25.0)
    other = Site(operator=op, site_code="1002", name="Site 02", region=north)
    s.add_all([op, north, site, other])
    batch = ImportBatch(operator=op, profile="maintenance_dataset", fingerprint="m" * 64, status=ImportStatus.COMPLETED)
    s.add(batch)
    s.flush()
    actual = Asset(site=site, equipment_type=kinds["rectifier"], asset_code="RECT-1", manufacturer="Delta", source_file="Register.xlsx",
                   source_sheet="Equipment", source_row=4, source_values={"row 4": {"RECTIFIER": "DELTA"}})
    twin = [Asset(site=other, equipment_type=kinds["hvac"], asset_code=f"HVAC-{n}", manufacturer="York", specs={"cooling_capacity_btu_h": 18000},
                  source_file="Register.xlsx", source_sheet="Equipment", source_row=9) for n in (1, 2)]
    demo = Asset(site=site, equipment_type=kinds["rectifier"], asset_code="SYN-AST-0001-04", is_synthetic=True,
                 source_file="dataset.sqlite", source_values={"equipment_type_id": "PWR-001"})
    lone = Asset(site=other, equipment_type=kinds["tower"], asset_code="SYN-AST-0002-03", is_synthetic=True, source_values={"equipment_type_id": "PAS-001"})
    s.add_all([actual, demo, lone, *twin])
    template = ChecklistTemplate(equipment_type=kinds["rectifier"], equipment_name="Rectifier plant", category="Power", routine_frequency="Monthly visual",
                                 detailed_frequency="quarterly detailed", source_id="PWR-001")
    template.items = [
        ChecklistItem(position=1, parameter="Alarm status", method="Visual", acceptance_criteria="No active alarms", risk_severity="High",
                      corrective_action="Clear the alarm cause", source_id="CHK-1"),
        ChecklistItem(position=2, parameter="Output voltage", method="Meter", acceptance_criteria="53 to 55 V", risk_severity="Critical",
                      corrective_action="Adjust or replace module", source_id="CHK-2", response_type="measurement", unit="V"),
        ChecklistItem(position=3, parameter="Cabinet cleanliness", method="Visual", risk_severity="Low", source_id="CHK-3", is_mandatory=False),
    ]
    s.add(template)
    s.flush()
    policy = MaintenancePolicy(operator_id=op.id, template_id=template.id, equipment_type_id=kinds["rectifier"].id, equipment_name="Rectifier plant",
                               routine_frequency="Monthly visual", criticality="Critical", status="DRAFT_REQUIRES_OPERATOR_APPROVAL",
                               source_id="POL-1", is_synthetic=True, batch_id=batch.id)
    techs = [Technician(operator_id=op.id, name=f"Demo Technician {n:02d}", region_name="North", authorisation_status="DEMO_ONLY_NOT_AUTHORISED",
                        source_id=f"TECH-{n}", is_synthetic=True, batch_id=batch.id) for n in (1, 2)]
    manager = Manager(operator_id=op.id, name="Demo Manager 01", approval_role="Network Maintenance Approver", source_id="MGR-1", is_synthetic=True, batch_id=batch.id)
    s.add_all([template, policy, manager, *techs])
    s.flush()

    def schedule(code, due, status):
        item = MaintenanceSchedule(site=site, asset=demo, due_date=due, maintenance_type="PREVENTIVE_VISUAL", status=status,
                                   source_id=code, is_synthetic=True, batch_id=batch.id)
        s.add(item)
        return item

    done = schedule("SCH-DONE", TODAY - dt.timedelta(days=40), "COMPLETED_DEMO")
    schedule("SCH-LATE", TODAY - dt.timedelta(days=5), "PLANNED_DEMO")
    schedule("SCH-NEXT", TODAY + dt.timedelta(days=10), "PLANNED_DEMO")
    schedule("SCH-FAR", TODAY + dt.timedelta(days=90), "PLANNED_DEMO")
    order = WorkOrder(schedule=done, site=site, asset=demo, technician=techs[0], work_type="PREVENTIVE_MAINTENANCE", priority="P2",
                      planned_date=done.due_date, status="COMPLETED_PENDING_APPROVAL", source_id="SYN-WO-1", is_synthetic=True, batch_id=batch.id)
    run = InspectionRun(work_order=order, site_id=site.id, asset_id=demo.id, technician_id=techs[0].id, started_at=dt.datetime(2026, 11, 1, 9),
                        completed_at=dt.datetime(2026, 11, 1, 10), status="SUBMITTED_FOR_REVIEW", source_id="SYN-RUN-1", is_synthetic=True, batch_id=batch.id)
    s.add_all([order, run])
    s.flush()
    results = [InspectionResult(run_id=run.id, checklist_item_id=item.id, parameter=item.parameter, result=result, source_id=f"RES-{item.id}",
                                is_synthetic=True, batch_id=batch.id) for item, result in zip(template.items, ("PASS", "FAIL", "PASS"))]
    defect = Defect(site_id=site.id, asset_id=demo.id, run_id=run.id, severity="Critical", description="Output voltage low", status="OPEN_DEMO",
                    source_id="SYN-DEF-1", is_synthetic=True, batch_id=batch.id)
    s.add_all([*results, defect])
    s.flush()
    s.add_all([
        CorrectiveAction(defect_id=defect.id, technician_id=techs[0].id, target_date=TODAY - dt.timedelta(days=3), status="PENDING_DEMO",
                         source_id="SYN-CA-1", is_synthetic=True, batch_id=batch.id),
        EvidenceRecord(run_id=run.id, evidence_type="PHOTO_PLACEHOLDER", file_reference="placeholder://1", is_placeholder=True,
                       source_id="SYN-EVD-1", is_synthetic=True, batch_id=batch.id),
        ManagerApproval(run_id=run.id, manager_id=manager.id, decision="PENDING", source_id="SYN-APR-1", is_synthetic=True, batch_id=batch.id),
        MaintenanceReport(work_order_id=order.id, run_id=run.id, site_id=site.id, asset_id=demo.id, generated_on=dt.date(2026, 11, 1),
                          summary="Draft", status="DRAFT_PENDING_APPROVAL", source_id="SYN-RPT-1", is_synthetic=True, batch_id=batch.id),
        ImportIssue(issue_key="k".ljust(64, "0"), batch_id=batch.id, last_batch_id=batch.id, category="data_quality", code="battery_value_unclear",
                    severity=IssueSeverity.REVIEW, subject="Site 01", message="Unclear", site=site),
    ])
    s.commit()
    consolidate.run(s, apply=True)
    s.commit()


@pytest.fixture(scope="module")
def ctx(tmp_path_factory):
    """Test client, session factory and the users to act as."""
    path = tmp_path_factory.mktemp("maintenance_api") / "maintenance.db"
    url = f"sqlite:///{path.as_posix()}"
    command.upgrade(_alembic(url), "head")
    engine = create_db_engine(url)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as s:
        _fill(s)
        users = {u.name: u.id for u in s.scalars(select(AppUser))}

    def _db():
        with factory() as session:
            yield session

    app.dependency_overrides[get_db] = _db
    try:
        yield {"client": TestClient(app), "factory": factory, "tech": users["Demo Technician 01"], "tech2": users["Demo Technician 02"],
               "manager": users["Demo Manager 01"], "admin": users[consolidate.ADMINISTRATOR]}
    finally:
        app.dependency_overrides.pop(get_db, None)
        engine.dispose()


def get(ctx, path: str, **params):
    response = ctx["client"].get(path, params=params)
    assert response.status_code == 200, response.text
    return response.json()


def post(ctx, path: str, body: dict | None = None, *, by: str | None = "manager", expect: int | tuple = (200, 201)):
    headers = {"X-KNOT-User": str(ctx[by])} if by else {}
    response = ctx["client"].post(path, json=body or {}, headers=headers)
    allowed = expect if isinstance(expect, tuple) else (expect,)
    assert response.status_code in allowed, f"{response.status_code}: {response.text}"
    return response.json()


def ids(ctx) -> dict[str, int]:
    with ctx["factory"]() as s:
        return {"site": s.scalar(select(Site.id).where(Site.site_code == "1001")), "demo": s.scalar(select(Asset.id).where(Asset.asset_code == "SYN-AST-0001-04")),
                "actual": s.scalar(select(Asset.id).where(Asset.asset_code == "RECT-1")), "order": s.scalar(select(WorkOrder.id).where(WorkOrder.source_id == "SYN-WO-1")),
                "late": s.scalar(select(MaintenanceSchedule.id).where(MaintenanceSchedule.source_id == "SCH-LATE")),
                "next": s.scalar(select(MaintenanceSchedule.id).where(MaintenanceSchedule.source_id == "SCH-NEXT")),
                "far": s.scalar(select(MaintenanceSchedule.id).where(MaintenanceSchedule.source_id == "SCH-FAR")),
                "policy": s.scalar(select(MaintenancePolicy.id)), "template": s.scalar(select(ChecklistTemplate.id)),
                "tech1": s.scalar(select(Technician.id).where(Technician.source_id == "TECH-1")), "tech2": s.scalar(select(Technician.id).where(Technician.source_id == "TECH-2"))}


# ------------------------------------------------------------------------------------------------- reading the data

def test_consolidation_adds_users_and_duplicate_records_once(ctx):
    with ctx["factory"]() as s:
        assert dict(s.execute(select(AppUser.role, func.count()).group_by(AppUser.role)).all()) == {"administrator": 1, "manager": 1, "technician": 2}
        outcomes = dict(s.execute(select(AssetMatchCandidate.outcome, func.count()).group_by(AssetMatchCandidate.outcome)).all())
        # demo rectifier ~ source rectifier on the same site; demo tower has nothing to compare with; the two
        # identical HVAC units come from one source row, which states several units.
        assert outcomes == {"possible_duplicate": 1, "insufficient_information": 1, "confirmed_distinct": 1}
        assert consolidate.run(s, apply=True) == {"users": {}, "match_records": {}}
        assert s.scalar(select(func.count()).select_from(Asset)) == 5 and s.scalar(select(func.count()).select_from(Asset).where(Asset.is_synthetic)) == 2


def test_dashboard_counts_records_and_says_they_are_demonstration(ctx):
    d = get(ctx, f"{M}/dashboard")
    assert d["reference_date"] == TODAY.isoformat() and d["disclosure"]
    assert d["composition"]["work_orders"] == {"operational": 0, "demonstration": 1}
    assert (d["schedules"]["total"], d["schedules"]["overdue"], d["schedules"]["upcoming_30_days"], d["schedules"]["by_state"]) == (
        4, 1, 1, {"completed": 1, "planned": 3})
    assert (d["schedules"]["due_to_date"], d["schedules"]["completed_to_date"], d["schedules"]["completion_rate"]) == (2, 1, 50.0)
    assert d["work_orders"]["by_state"] == {"pending_approval": 1} and d["work_orders"]["by_priority"] == {"P2": 1}
    assert d["inspections"]["results"] == {"PASS": 2, "FAIL": 1} and d["inspections"]["completed"] == 1
    assert (d["defects"]["open"], d["defects"]["critical_open"], d["corrective_actions"]["overdue"], d["approvals"]["pending"]) == (1, 1, 1, 1)
    assert d["regions"][0]["name"] == "North" and d["equipment_types"][0]["name"] == "Rectifier"
    assert d["technicians"][0]["name"] == "Demo Technician 01" and d["technicians"][0]["open"] == 1
    empty = get(ctx, f"{M}/dashboard", region="Nowhere")
    assert empty["work_orders"]["total"] == 0 and empty["disclosure"] is None and empty["schedules"]["completion_rate"] is None
    assert get(ctx, f"{M}/dashboard", record_type="operational")["schedules"]["total"] == 0
    assert get(ctx, f"{M}/dashboard", date_from=(TODAY + dt.timedelta(days=1)).isoformat())["schedules"]["total"] == 2


def test_lists_filter_sort_and_page(ctx):
    s = get(ctx, f"{M}/schedules")
    assert (s["total"], s["matching"]) == (4, 4) and [r["reference"] for r in s["items"]] == ["SCH-DONE", "SCH-LATE", "SCH-NEXT", "SCH-FAR"]
    assert [r["timing"] for r in s["items"]] == [None, "overdue", "upcoming", "upcoming"]
    assert s["items"][0]["work_order"]["reference"] == "SYN-WO-1" and s["items"][0]["provenance"] == "demonstration"
    assert s["items"][0]["asset"]["provenance"] == "demonstration" and s["items"][0]["site"]["region"] == "North"
    find = lambda **f: [r["reference"] for r in get(ctx, f"{M}/schedules", **f)["items"]]  # noqa: E731
    assert find(due="overdue") == ["SCH-LATE"] and find(state="completed") == ["SCH-DONE"] and find(q="SCH-N") == ["SCH-NEXT"]
    assert find(order="desc")[0] == "SCH-FAR" and find(equipment_type="tower") == [] and find(region="North", q="Site 01", page_size=2, page=2) == ["SCH-NEXT", "SCH-FAR"]
    orders = get(ctx, f"{M}/work-orders", state="pending_approval")
    assert orders["matching"] == 1 and orders["items"][0]["technician"]["name"] == "Demo Technician 01"
    assert get(ctx, f"{M}/work-orders", state="approved")["items"] == [] and get(ctx, f"{M}/work-orders", unassigned=True)["matching"] == 0
    assert get(ctx, f"{M}/inspections", has_failures=True)["items"][0]["results"] == {"PASS": 2, "FAIL": 1}
    assert get(ctx, f"{M}/defects", severity="critical", state="open")["items"][0]["actions"] == {"total": 1, "open": 1}
    actions = get(ctx, f"{M}/corrective-actions", overdue=True)
    assert actions["matching"] == 1 and actions["items"][0]["is_overdue"] and actions["items"][0]["defect"]["severity"] == "Critical"
    approvals = get(ctx, f"{M}/approvals")
    assert approvals["matching"] == 1 and approvals["items"][0]["failed_checks"] == 1 and approvals["items"][0]["work_order"]["reference"] == "SYN-WO-1"
    assert get(ctx, f"{M}/approvals", decision="approved")["items"] == []
    for path, bad in ((f"{M}/schedules", {"state": "done"}), (f"{M}/work-orders", {"sort": "password"}), (f"{M}/defects", {"page_size": 101}), (f"{M}/approvals", {"page": 0})):
        assert ctx["client"].get(path, params=bad).status_code == 422


def test_work_order_details_show_the_whole_chain_without_dressing_up_placeholders(ctx):
    order = get(ctx, f"{M}/work-orders/{ids(ctx)['order']}")
    assert (order["reference"], order["state"], order["status_as_recorded"], order["provenance"]) == ("SYN-WO-1", "pending_approval", "COMPLETED_PENDING_APPROVAL", "demonstration")
    assert order["disclosure"] and order["schedule"]["reference"] == "SCH-DONE"
    assert order["checklist"]["reference"] == "PWR-001" and [i["parameter"] for i in order["checklist"]["items"]] == ["Alarm status", "Output voltage", "Cabinet cleanliness"]
    assert [r["result"] for r in order["inspection"]["results"]] == ["PASS", "FAIL", "PASS"] and order["inspection"]["state"] == "submitted"
    assert order["defects"][0]["severity"] == "Critical" and order["defects"][0]["actions"][0]["state"] == "pending"
    assert order["evidence"] == {"placeholders": [{"id": order["evidence"]["placeholders"][0]["id"], "reference": "SYN-EVD-1", "evidence_type": "PHOTO_PLACEHOLDER",
                                                   "is_placeholder": True, "provenance": "demonstration"}], "files": []}
    assert [a["decision"] for a in order["approvals"]] == ["pending"] and order["report"]["state"] == "draft"
    assert order["allowed_actions"] == []  # nobody is acting
    as_manager = ctx["client"].get(f"{M}/work-orders/{order['id']}", headers={"X-KNOT-User": str(ctx["manager"])}).json()
    assert "decide" in as_manager["allowed_actions"] and "start" not in as_manager["allowed_actions"]
    assert ctx["client"].get(f"{M}/work-orders/999999").status_code == 404


def test_reference_content_and_people(ctx):
    library = get(ctx, f"{M}/checklists")
    assert (library["total"], library["parameters"]) == (1, 3) and library["items"][0]["provenance"] == "reference" and "not a record" in library["note"]
    details = get(ctx, f"{M}/checklists/{ids(ctx)['template']}")
    assert details["items"][1]["response_type"] == "measurement" and details["used_in_inspections"] == 1 and details["version"] == 1
    policies = get(ctx, f"{M}/policies")
    assert policies["items"][0]["state"] == "draft" and policies["items"][0]["frequency"] == "monthly" and not policies["items"][0]["frequency_is_set"]
    people = get(ctx, f"{M}/technicians")
    assert people["total"] == 2 and people["items"][0]["work_orders"] == 1 and people["items"][0]["provenance"] == "demonstration"
    assert get(ctx, f"{M}/technicians/{ids(ctx)['tech1']}")["recent_work_orders"][0]["reference"] == "SYN-WO-1"
    users = get(ctx, f"{M}/users")
    assert {u["role"] for u in users["items"]} == {"administrator", "manager", "technician"} and "not a sign-in" in users["notice"] and users["current"] is None
    options = get(ctx, f"{M}/options")
    assert options["frequencies"] == list(st.FREQUENCIES) and options["equipment_types"] == [{"code": "rectifier", "name": "Rectifier"}]


def test_site_and_asset_maintenance_never_attach_demonstration_work_to_source_equipment(ctx):
    i = ids(ctx)
    site = get(ctx, f"{M}/sites/{i['site']}/summary")
    assert site["schedules"]["total"] == 4 and site["defects"]["open"] == 1 and site["note"] and site["assets_with_maintenance"] == 1
    demo = get(ctx, f"{M}/assets/{i['demo']}/summary")
    assert demo["has_records"] and demo["work_orders"]["total"] == 1 and demo["checklist"]["reference"] == "PWR-001" and demo["asset"]["provenance"] == "demonstration"
    actual = get(ctx, f"{M}/assets/{i['actual']}/summary")
    assert not actual["has_records"] and actual["disclosure"] is None and actual["work_orders"]["total"] == 0 and actual["asset"]["provenance"] == "source_inventory"
    assert actual["checklist"]["reference"] == "PWR-001"  # the checklist that applies; not a record of an inspection
    with ctx["factory"]() as s:
        for model in (MaintenanceSchedule, WorkOrder, InspectionRun, Defect, MaintenanceReport):
            assert s.scalar(select(func.count()).select_from(model).join(Asset, model.asset_id == Asset.id).where(model.is_synthetic, Asset.is_synthetic.is_(False))) == 0


def test_reports_on_screen_and_as_excel(ctx):
    kinds = [r["kind"] for r in get(ctx, f"{M}/reports")["items"]]
    assert len(kinds) == 11
    for kind in kinds:
        data = get(ctx, f"{M}/reports/{kind}")
        assert data["columns"] and all(len(row) == len(data["columns"]) for row in data["rows"]), kind
        assert data["row_count"] >= len(data["rows"]) and set(data["composition"]) == {"operational", "demonstration", "of"}
    defects = get(ctx, f"{M}/reports/defects")
    assert defects["rows"][0][8] == "Open" and defects["rows"][0][-1] == "Demonstration" and defects["disclosure"]
    assert get(ctx, f"{M}/reports/compliance")["rows"][0][:5] == ["Rectifier", 2, 1, 1, 50.0]
    assert get(ctx, f"{M}/reports/overdue", region="Nowhere")["rows"] == []
    assert ctx["client"].get(f"{M}/reports/salaries").status_code == 422
    response = ctx["client"].get(f"{M}/reports/work_order_status/download")
    assert response.status_code == 200 and "attachment" in response.headers["content-disposition"]
    sheet = load_workbook(io.BytesIO(response.content)).active
    cells = [[c.value for c in row] for row in sheet.iter_rows()]
    first = [row[0] for row in cells]
    assert first[0] == "Work order status" and any("emonstration" in str(v) for v in first[:8])
    assert "Work order" in first and first[first.index("Work order") + 1] == "SYN-WO-1"


# --------------------------------------------------------------------------------------------------- roles and rules

def test_changes_need_a_user_in_the_right_role(ctx):
    i = ids(ctx)
    post(ctx, f"{M}/work-orders/{i['order']}/decision", {"decision": "approved"}, by=None, expect=401)
    post(ctx, f"{M}/work-orders/{i['order']}/decision", {"decision": "approved"}, by="tech", expect=403)
    post(ctx, f"{M}/schedules/{i['late']}/work-order", {}, by="tech", expect=403)
    post(ctx, f"{M}/checklists", {"equipment_name": "New checklist"}, by="manager", expect=403)
    post(ctx, f"{M}/technicians", {"name": "Somebody"}, by="manager", expect=403)
    post(ctx, f"{G}/assets/{i['actual']}/correct", {"model": "X", "reason": "Label", "information_source": "Photo"}, by="manager", expect=403)
    response = ctx["client"].post(f"{M}/work-orders/{i['order']}/decision", json={"decision": "approved"}, headers={"X-KNOT-User": "999"})
    assert response.status_code == 401 and response.json()["error"] == "user_required"
    assert ctx["client"].post(f"{M}/work-orders/{i['order']}/decision", json={"decision": "maybe"}, headers={"X-KNOT-User": str(ctx["manager"])}).status_code == 422


def test_end_to_end_maintenance_workflow(ctx, tmp_path, monkeypatch):
    """Site -> equipment -> schedule -> work order -> checklist -> inspection -> defect -> corrective action ->
    completion evidence -> submission -> return for rework -> resubmission -> approval -> dashboards."""
    monkeypatch.setenv("KNOT_EVIDENCE_DIR", str(tmp_path / "evidence"))
    get_settings.cache_clear()
    i = ids(ctx)
    c = ctx["client"]
    # 1-4. The site, its equipment, the asset and its schedule.
    assets = get(ctx, f"{INV}/sites/{i['site']}/assets")["items"]
    assert [(a["asset_code"], a["provenance"]) for a in assets] == [("RECT-1", "source_inventory"), ("SYN-AST-0001-04", "demonstration")]
    upcoming = get(ctx, f"{M}/assets/{i['demo']}/summary")["upcoming_schedules"]
    assert [s["reference"] for s in upcoming] == ["SCH-LATE", "SCH-NEXT", "SCH-FAR"]

    # Automatic generation does nothing under a draft policy; approving the policy lets it run.
    nothing = post(ctx, f"{M}/schedules/generate", {"horizon_days": 0})
    assert (nothing["due_without_work_order"], nothing["raised"], nothing["not_raised_no_approved_policy"]) == (1, 0, 1)
    post(ctx, f"{M}/policies/{i['policy']}/update", {"state": "approved", "frequency": "monthly", "comment": "Agreed with operations"})
    made = post(ctx, f"{M}/schedules/generate", {"horizon_days": 0})
    assert (made["raised"], made["approved_policies"]) == (1, 1) and post(ctx, f"{M}/schedules/generate", {"horizon_days": 0})["raised"] == 0
    order_id = get(ctx, f"{M}/schedules/{i['late']}")["work_order"]["id"]
    order = get(ctx, f"{M}/work-orders/{order_id}")
    assert (order["state"], order["priority"], order["provenance"], order["technician"]) == ("open", "P1", "demonstration", None)
    assert order["checklist"]["reference"] == "PWR-001" and order["inspection"] is None

    # 5. Assignment, and what a technician may and may not do.
    post(ctx, f"{M}/work-orders/{order_id}/start", by="tech", expect=403)
    post(ctx, f"{M}/work-orders/{order_id}/assign", {"technician_id": i["tech2"]})
    post(ctx, f"{M}/work-orders/{order_id}/assign", {"technician_id": i["tech1"]}, expect=422)  # a reassignment needs its reason
    post(ctx, f"{M}/work-orders/{order_id}/assign", {"technician_id": i["tech1"], "reason": "Closer to the site"})
    post(ctx, f"{M}/work-orders/{order_id}/start", by="tech2", expect=403)
    post(ctx, f"{M}/work-orders/{order_id}/submit", by="tech", expect=409)
    post(ctx, f"{M}/work-orders/{order_id}/start", by="tech")
    order = c.get(f"{M}/work-orders/{order_id}", headers={"X-KNOT-User": str(ctx["tech"])}).json()
    assert order["state"] == "in_progress" and {"save_inspection", "submit", "raise_defect", "upload_evidence"} <= set(order["allowed_actions"])
    assert [a["technician"]["name"] for a in order["assignments"]] == ["Demo Technician 01", "Demo Technician 02"]
    items = {item["parameter"]: item["id"] for item in order["checklist"]["items"]}

    # 6-7. The checklist: validation, an incomplete submission, then the results.
    result = lambda name, outcome, **extra: {"checklist_item_id": items[name], "result": outcome, **extra}  # noqa: E731
    post(ctx, f"{M}/work-orders/{order_id}/inspection", {"results": [{"checklist_item_id": 999999, "result": "PASS"}]}, by="tech", expect=422)
    post(ctx, f"{M}/work-orders/{order_id}/inspection", {"results": [result("Output voltage", "PASS")]}, by="tech", expect=422)  # a measurement needs its value
    post(ctx, f"{M}/work-orders/{order_id}/inspection", {"results": [result("Alarm status", "FAIL")]}, by="tech")
    incomplete = post(ctx, f"{M}/work-orders/{order_id}/submit", by="tech", expect=422)
    assert incomplete["details"] == ["'Alarm status' failed: add an observation.", "No result for 'Output voltage'."]
    post(ctx, f"{M}/work-orders/{order_id}/inspection", by="tech", body={"comments": "Site visit", "results": [
        result("Alarm status", "FAIL", comments="Module 2 alarm active"), result("Output voltage", "PASS", measured_value="54.1")]})

    # 8-9. A defect from the failed check, and its corrective action.
    order = get(ctx, f"{M}/work-orders/{order_id}")
    failed = next(r for r in order["inspection"]["results"] if r["result"] == "FAIL")
    passed = next(r for r in order["inspection"]["results"] if r["result"] == "PASS")
    post(ctx, f"{M}/defects", {"result_id": passed["id"]}, by="tech", expect=409)
    defect = post(ctx, f"{M}/defects", {"result_id": failed["id"]}, by="tech")
    post(ctx, f"{M}/defects", {"result_id": failed["id"]}, by="tech", expect=409)  # once per failed check
    details = get(ctx, f"{M}/defects/{defect['id']}")
    assert (details["severity"], details["recommended_action"], details["state"], details["provenance"]) == ("High", "Clear the alarm cause", "open", "demonstration")
    assert details["owner"]["name"] == "Demo Technician 01" and details["work_order"]["id"] == order_id
    action = post(ctx, f"{M}/corrective-actions", {"defect_id": defect["id"], "description": "Replace rectifier module 2", "target_date": (TODAY + dt.timedelta(days=7)).isoformat()}, by="tech")
    assert get(ctx, f"{M}/defects/{defect['id']}")["state"] == "in_progress"
    post(ctx, f"{M}/corrective-actions/{action['id']}/update", {"state": "completed"}, by="tech", expect=422)  # what was done?
    post(ctx, f"{M}/corrective-actions/{action['id']}/update", {"state": "completed", "progress_note": "Module replaced and tested"}, by="tech")
    post(ctx, f"{M}/corrective-actions/{action['id']}/verify", {"accepted": True}, by="tech", expect=403)

    # 10. Completion evidence: only real files of the allowed kinds.
    upload = lambda name, data, by="tech", **form: c.post(f"{M}/evidence", headers={"X-KNOT-User": str(ctx[by])}, files={"file": (name, data)},  # noqa: E731
                                                           data={"entity_type": "work_order", "entity_id": order_id, "category": "completion", **form})
    assert upload("after.png", PNG).status_code == 201
    assert upload("notes.exe", b"MZ" + b"\x00" * 10).status_code == 422 and upload("fake.png", b"not an image").status_code == 422
    assert upload("after.png", PNG, by="tech2").status_code == 403 and upload("big.png", PNG + b"\x00" * (11 * 1024 * 1024)).status_code == 422
    assert c.post(f"{M}/evidence", files={"file": ("after.png", PNG)}, data={"entity_type": "work_order", "entity_id": order_id, "category": "completion"}).status_code == 401
    files = get(ctx, f"{M}/work-orders/{order_id}")["evidence"]["files"]
    assert [(f["name"], f["category"], f["uploaded_by"]) for f in files] == [("after.png", "completion", "Demo Technician 01")]
    assert "stored_name" not in files[0] and not any("evidence" in str(v) for v in files[0].values() if isinstance(v, str) and "\\" in v)
    stored = list((tmp_path / "evidence").iterdir())
    assert len(stored) == 1 and stored[0].name != "after.png"
    served = c.get(f"{M}/evidence/{files[0]['id']}/file")
    assert served.content == PNG and served.headers["content-type"] == "image/png" and c.get(f"{M}/evidence/999/file").status_code == 404

    # 11. Submission. A submitted inspection is not an approval.
    post(ctx, f"{M}/work-orders/{order_id}/submit", by="tech")
    order = get(ctx, f"{M}/work-orders/{order_id}")
    assert order["state"] == "pending_approval" and [a["decision"] for a in order["approvals"]] == ["pending"] and order["report"]["state"] == "draft"
    assert "1 failed" in order["report"]["summary"] and "1 defect raised" in order["report"]["summary"]
    post(ctx, f"{M}/work-orders/{order_id}/inspection", {"results": []}, by="tech", expect=409)

    # 12. Returned for rework (a reason is required), corrected, submitted again, then approved.
    post(ctx, f"{M}/work-orders/{order_id}/decision", {"decision": "returned"}, expect=422)
    post(ctx, f"{M}/work-orders/{order_id}/decision", {"decision": "returned", "rejection_reason": "Record the cabinet check"})
    assert get(ctx, f"{M}/work-orders/{order_id}")["state"] == "rework"
    post(ctx, f"{M}/work-orders/{order_id}/start", by="tech")
    post(ctx, f"{M}/work-orders/{order_id}/inspection", {"results": [result("Cabinet cleanliness", "PASS")]}, by="tech")
    post(ctx, f"{M}/work-orders/{order_id}/submit", by="tech")
    post(ctx, f"{M}/work-orders/{order_id}/decision", {"decision": "approved", "comments": "Complete"})
    post(ctx, f"{M}/work-orders/{order_id}/decision", {"decision": "approved"}, expect=409)
    post(ctx, f"{M}/corrective-actions/{action['id']}/verify", {"accepted": True})
    post(ctx, f"{M}/defects/{defect['id']}/update", {"state": "closed"}, expect=422)  # a closure note is required
    post(ctx, f"{M}/defects/{defect['id']}/update", {"state": "closed", "closure_note": "Module replaced; alarm cleared"})

    # 13. The final state everywhere.
    order = get(ctx, f"{M}/work-orders/{order_id}")
    assert order["state"] == "approved" and order["report"]["state"] == "final" and order["inspection"]["state"] == "approved"
    assert [(a["decision"], a["manager"] and a["manager"]["name"]) for a in order["approvals"]] == [("returned", "Demo Manager 01"), ("approved", "Demo Manager 01")]
    assert order["approvals"][0]["rejection_reason"] == "Record the cabinet check" and len(order["inspection"]["results"]) == 3
    actions = [e["action"] for e in reversed(order["history"])]
    assert actions[:4] == ["created", "assigned", "reassigned", "started"] and actions[-1] == "decision_approved" and "decision_returned" in actions
    assert all(e["user"] for e in order["history"])
    schedule = get(ctx, f"{M}/schedules/{i['late']}")
    assert (schedule["state"], schedule["last_completed_on"]) == ("completed", dt.date.today().isoformat())
    assert get(ctx, f"{M}/defects/{defect['id']}")["state"] == "closed"
    d = get(ctx, f"{M}/dashboard")
    assert d["work_orders"]["by_state"] == {"pending_approval": 1, "approved": 1} and d["schedules"]["overdue"] == 0
    assert d["approvals"]["by_decision"] == {"pending": 1, "returned": 1, "approved": 1} and d["defects"]["open"] == 1
    assert d["composition"]["work_orders"] == {"operational": 0, "demonstration": 2}  # work on a demonstration asset stays demonstration
    summary = get(ctx, f"{M}/assets/{i['demo']}/summary")
    assert summary["work_orders"]["by_state"] == {"pending_approval": 1, "approved": 1} and summary["defects"]["by_state"] == {"open": 1, "closed": 1}
    assert get(ctx, f"{M}/technicians/{i['tech1']}")["approved"] == 1
    get_settings.cache_clear()


def test_manager_decides_an_imported_work_order_and_the_original_status_is_in_the_audit_trail(ctx):
    i = ids(ctx)
    post(ctx, f"{M}/work-orders/{i['order']}/decision", {"decision": "rejected", "rejection_reason": "Voltage reading missing"})
    order = get(ctx, f"{M}/work-orders/{i['order']}")
    assert (order["state"], order["report"]["state"], order["approvals"][0]["decision"], order["provenance"]) == ("rejected", "rejected", "rejected", "demonstration")
    event = order["history"][0]
    assert (event["action"], event["from"], event["to"], event["user"], event["role"]) == ("decision_rejected", "COMPLETED_PENDING_APPROVAL", "rejected", "Demo Manager 01", "manager")
    post(ctx, f"{M}/work-orders/{i['order']}/cancel", {"reason": "Not needed"}, expect=409)


def test_work_order_on_source_equipment_is_operational_and_schedules_are_managed(ctx):
    i = ids(ctx)
    body = {"site_id": i["site"], "asset_id": i["actual"], "planned_date": TODAY.isoformat(), "priority": "P3", "description": "Quarterly check", "technician_id": i["tech2"]}
    created = post(ctx, f"{M}/work-orders", body)
    order = get(ctx, f"{M}/work-orders/{created['id']}")
    assert (order["reference"], order["state"], order["provenance"], order["disclosure"], order["asset"]["provenance"]) == (
        f"WO-{created['id']:06d}", "assigned", "operational", None, "source_inventory")
    assert get(ctx, f"{M}/dashboard", record_type="operational")["work_orders"]["total"] == 1
    post(ctx, f"{M}/work-orders", {**body, "asset_id": 999999}, expect=422)
    post(ctx, f"{M}/work-orders", {**body, "due_date": (TODAY - dt.timedelta(days=1)).isoformat()}, expect=422)
    post(ctx, f"{M}/work-orders/{created['id']}/cancel", {"reason": "Raised in error"})
    assert get(ctx, f"{M}/work-orders/{created['id']}")["state"] == "cancelled"
    post(ctx, f"{M}/work-orders/{created['id']}/assign", {"technician_id": i["tech1"], "reason": "x"}, expect=409)
    # Schedules: created, changed and cancelled with a reason; nothing is deleted.
    planned = post(ctx, f"{M}/schedules", {"site_id": i["site"], "asset_id": i["actual"], "due_date": (TODAY + dt.timedelta(days=20)).isoformat()})
    schedule = get(ctx, f"{M}/schedules/{planned['id']}")
    assert (schedule["state"], schedule["provenance"], schedule["frequency"], schedule["timing"]) == ("planned", "operational", "monthly", "upcoming")
    post(ctx, f"{M}/schedules/{planned['id']}/update", {"due_date": (TODAY + dt.timedelta(days=25)).isoformat()}, expect=422)  # reason required
    post(ctx, f"{M}/schedules/{planned['id']}/update", {"due_date": (TODAY + dt.timedelta(days=25)).isoformat(), "frequency": "quarterly", "reason": "Access window"})
    post(ctx, f"{M}/schedules/{planned['id']}/cancel", {"reason": "Equipment to be removed"})
    history = get(ctx, f"{M}/schedules/{planned['id']}")["history"]
    assert [e["action"] for e in history] == ["cancelled", "updated", "created"] and history[1]["details"]["frequency"] == ["monthly", "quarterly"]
    post(ctx, f"{M}/schedules/{planned['id']}/work-order", {}, expect=409)
    raised = post(ctx, f"{M}/schedules/{i['next']}/work-order", {"technician_id": i["tech1"], "priority": "P4"})
    assert get(ctx, f"{M}/work-orders/{raised['id']}")["state"] == "assigned" and get(ctx, f"{M}/schedules/{i['next']}")["state"] == "work_order_raised"
    post(ctx, f"{M}/schedules/{i['next']}/work-order", {}, expect=409)
    post(ctx, f"{M}/work-orders/{raised['id']}/cancel", {"reason": "Postponed"})
    assert get(ctx, f"{M}/schedules/{i['next']}")["state"] == "planned"  # the maintenance is still due


def test_checklist_library_is_versioned_and_technicians_are_managed(ctx):
    i = ids(ctx)
    post(ctx, f"{M}/checklists/{i['template']}/items", {"parameter": "Earth bond", "risk_severity": "Medium", "response_type": "pass_fail"}, by="admin")
    revised = post(ctx, f"{M}/checklists/{i['template']}/new-version", {"effective_from": "2027-01-01", "comment": "Annual review"}, by="admin")
    old, new = get(ctx, f"{M}/checklists/{i['template']}"), get(ctx, f"{M}/checklists/{revised['id']}")
    assert (old["is_active"], old["effective_to"], new["version"], new["is_active"], new["effective_from"]) == (False, "2026-12-31", 2, True, "2027-01-01")
    assert [x["parameter"] for x in new["items"]] == ["Alarm status", "Output voltage", "Cabinet cleanliness", "Earth bond"]
    assert old["used_in_inspections"] >= 1 and new["used_in_inspections"] == 0  # history stays with the version it was recorded on
    post(ctx, f"{M}/checklists/{i['template']}/new-version", {"effective_from": "2027-02-01"}, by="admin", expect=409)
    post(ctx, f"{M}/checklist-items/{new['items'][3]['id']}/update", {"is_mandatory": False, "instructions": "Check the bond is tight"}, by="admin")
    post(ctx, f"{M}/checklists/{revised['id']}/update", {"effective_to": "2026-01-01"}, by="admin", expect=422)
    assert get(ctx, f"{M}/assets/{i['actual']}/summary")["checklist"]["version"] == 2  # the active version applies from now on
    assert get(ctx, f"{M}/checklists", active=True)["matching"] == 1 and get(ctx, f"{M}/checklists")["matching"] == 2
    made = post(ctx, f"{M}/technicians", {"name": "Field Technician", "region": "North", "skills": ["rectifier", "hvac"]}, by="admin")
    row = get(ctx, f"{M}/technicians/{made['id']}")
    assert (row["skills"], row["provenance"], row["work_orders"]) == (["hvac", "rectifier"], "operational", 0)
    post(ctx, f"{M}/technicians", {"name": "Other", "skills": ["time travel"]}, by="admin", expect=422)
    post(ctx, f"{M}/technicians/{made['id']}/update", {"is_active": False}, by="admin")
    post(ctx, f"{M}/work-orders", {"site_id": i["site"], "planned_date": TODAY.isoformat(), "technician_id": made["id"]}, expect=422)
    assert any(u["name"] == "Field Technician" for u in get(ctx, f"{M}/users")["items"])
    added = post(ctx, f"{M}/users", {"name": "Regional Manager", "role": "manager"}, by="admin")
    assert added["user"]["role"] == "manager" and added["user"]["manager_id"]


# ------------------------------------------------------------------------------------------------------- governance

def test_duplicate_review_never_merges_and_needs_evidence(ctx):
    data = get(ctx, f"{G}/match-candidates")
    assert data["summary"] == {"confirmed_duplicate": 0, "confirmed_distinct": 1, "possible_duplicate": 1, "insufficient_information": 1}
    possible = get(ctx, f"{G}/match-candidates", outcome="possible_duplicate")["items"][0]
    assert (possible["asset"]["asset_ref"], possible["candidate"]["asset_ref"], possible["rule"]) == ("SYN-AST-0001-04", "TESTCO-1001-RECT-1", "same_site_and_equipment_type")
    path = f"{G}/match-candidates/{possible['id']}/review"
    post(ctx, path, {"outcome": "confirmed_duplicate"}, by="admin", expect=422)  # sharing a site and a type is not evidence
    post(ctx, path, {"outcome": "confirmed_distinct"}, by="admin", expect=422)
    post(ctx, path, {"outcome": "confirmed_distinct", "note": "Generated record; no equipment behind it"}, by="manager", expect=403)
    post(ctx, path, {"outcome": "confirmed_distinct", "note": "Generated record; no equipment behind it"}, by="admin")
    lone = get(ctx, f"{G}/match-candidates", outcome="insufficient_information")["items"][0]
    post(ctx, f"{G}/match-candidates/{lone['id']}/review", {"outcome": "confirmed_distinct", "note": "x"}, by="admin", expect=409)
    after = get(ctx, f"{G}/match-candidates", reviewed=True)
    assert after["matching"] == 1 and after["items"][0]["reviewed_by"] == consolidate.ADMINISTRATOR and after["summary"]["confirmed_distinct"] == 2
    with ctx["factory"]() as s:  # nothing was merged or relinked
        assert s.scalar(select(func.count()).select_from(Asset)) == 5
        assert s.scalar(select(func.count()).select_from(WorkOrder).where(WorkOrder.asset_id == possible["candidate"]["id"], WorkOrder.is_synthetic)) == 0


def test_asset_corrections_are_audited_and_keep_the_source_values(ctx):
    i = ids(ctx)
    path = f"{G}/assets/{i['actual']}/correct"
    post(ctx, path, {"model": "DPR 48/50"}, by="admin", expect=422)  # reason and source are required
    post(ctx, f"{G}/assets/{i['demo']}/correct", {"model": "X", "reason": "Label", "information_source": "Photo"}, by="admin", expect=403)
    done = post(ctx, path, {"model": "DPR 48/50", "serial_number": "SN-100", "status": "in_service", "reason": "Read from the nameplate", "information_source": "Site visit photograph"}, by="admin")
    assert done["changed"] == ["model", "serial_number", "status"]
    asset = get(ctx, f"{INV}/assets/{i['actual']}")
    assert (asset["model"], asset["serial_number"], asset["status"], asset["is_verified"], asset["manufacturer"]) == ("DPR 48/50", "SN-100", "in_service", False, "Delta")
    assert asset["source"]["values"] == {"row 4": {"RECTIFIER": "DELTA"}}  # the imported cells are untouched
    event = get(ctx, f"{G}/assets/{i['actual']}/history")["items"][0]
    assert event["details"]["changes"]["model"] == [None, "DPR 48/50"] and event["details"]["information_source"] == "Site visit photograph"
    with ctx["factory"]() as s:
        other = s.scalar(select(Asset.id).where(Asset.asset_code == "HVAC-1"))
    post(ctx, f"{G}/assets/{other}/correct", {"serial_number": "sn-100", "reason": "Label", "information_source": "Photo"}, by="admin", expect=409)
    post(ctx, path, {"installed_on": "2999-01-01", "reason": "Label", "information_source": "Photo"}, by="admin", expect=422)


def test_import_issues_are_resolved_with_a_reason(ctx):
    with ctx["factory"]() as s:
        issue = s.scalar(select(ImportIssue.id))
    post(ctx, f"{G}/issues/{issue}/resolve", {"status": "resolved", "resolution": "ok"}, by="tech", expect=403)
    post(ctx, f"{G}/issues/{issue}/resolve", {"status": "resolved", "resolution": "Confirmed with the site owner: one battery bank"})
    post(ctx, f"{G}/issues/{issue}/resolve", {"status": "resolved", "resolution": "again"}, expect=409)
    assert get(ctx, f"{INV}/issues", status="resolved")["items"][0]["resolution"].startswith("Confirmed")
    trail = get(ctx, f"{M}/audit", entity_type="import_issue")
    assert trail["items"][0]["action"] == "resolved" and trail["items"][0]["from"] == "open"


# ---------------------------------------------------------------------------------------------- safety and contract

def test_states_read_both_spellings_and_frequencies():
    assert st.state(st.WORK_ORDER, "COMPLETED_PENDING_APPROVAL") == "pending_approval" == st.state(st.WORK_ORDER, "pending_approval")
    assert st.state(st.DEFECT, "SOMETHING_NEW") == "something_new" and st.state(st.DEFECT, None) == "unknown"
    assert set(st.stored(st.SCHEDULE, "planned", "completed")) == {"planned", "PLANNED_DEMO", "completed", "COMPLETED_DEMO"}
    codes = {text: st.frequency_code(text) for text in ("Monthly visual", "Quarterly ground visual", "Weekly operational checks where staffed",
                                                         "annual routine structural", "Half-yearly", "Daily", "Before each use", None)}
    assert list(codes.values()) == ["monthly", "quarterly", "weekly", "annual", "half_yearly", "daily", None, None]
    assert st.next_due(dt.date(2026, 1, 1), "monthly") == dt.date(2026, 1, 31) and st.next_due(dt.date(2026, 1, 1), None) is None


def test_every_maintenance_response_that_lists_records_identifies_demonstration_data(ctx):
    for path in ("schedules", "work-orders", "inspections", "defects", "corrective-actions", "approvals"):
        data = get(ctx, f"{M}/{path}", **({"decision": ""} if path == "approvals" else {}))
        assert set(data["composition"]) == {"operational", "demonstration"}, path
        assert data["items"] and all(item["provenance"] in ("operational", "demonstration") for item in data["items"]), path


def test_maintenance_frontend_requests_match_the_api():
    import re
    source = (Path(__file__).resolve().parents[2] / "src" / "maintenance" / "maintenanceApi.js").read_text(encoding="utf-8")
    spec = app.openapi()["paths"]
    served = {(method.upper(), re.sub(r"\{[^}]+\}", "{id}", path)) for path, item in spec.items() if path.startswith((M, G)) for method in item}
    called = {(verb.upper(), re.sub(r"\$\{[^}]+\}", "{id}", path)) for verb, path in re.findall(r"\b(get|post|upload|file|download)\(\s*[`\"](/api/[^`\"?]+)", source)}
    called = {("POST" if verb in ("UPLOAD", "DOWNLOAD") else "GET" if verb == "FILE" else verb, path) for verb, path in called}
    assert called and called <= served, sorted(called - served)
    assert served - called == set(), sorted(served - called)  # every endpoint is reachable from the application


def test_no_endpoint_serves_files_from_disk_except_evidence_by_record():
    from fastapi.responses import FileResponse
    files = [route.path for route in app.routes if getattr(route, "response_class", None) is FileResponse and route.path.startswith((M, G))]
    assert files in ([f"{M}/evidence/{{file_id}}/file"], [])
    assert all("{path" not in p and "filename" not in p for p in app.openapi()["paths"] if p.startswith((M, G)))


def test_audit_events_are_written_with_the_change(ctx):
    with ctx["factory"]() as s:
        assert s.scalar(select(func.count()).select_from(AuditEvent)) > 20
        assert s.scalar(select(func.count()).select_from(AuditEvent).where(AuditEvent.user_name.is_(None))) == 0
