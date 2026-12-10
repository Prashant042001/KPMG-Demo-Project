"""Site & Infrastructure Explorer API: overview aggregates, site list, site and asset details, data quality.

The database is built by the migrations in a temporary folder and filled with synthetic records.
"""
from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.config import BACKEND_DIR
from app.db import create_db_engine, get_db
from app.inventory.models import (
    Asset, AssetStatus, CoordinateStatus, EquipmentType, ImportBatch, ImportIssue, ImportStatus, IssueSeverity,
    IssueStatus, Operator, Region, Site, SiteTechnology,
)
from app.inventory.seed import seed_reference_data
from app.main import app

SRC = Path(__file__).resolve().parents[2] / "src"
API = "/api/inventory"


def _alembic(url: str) -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.attributes["configure_logging"] = False
    cfg.set_main_option("sqlalchemy.url", url)
    return cfg


def _fill(s: Session) -> None:
    seed_reference_data(s)
    kinds = {k.code: k for k in s.query(EquipmentType)}
    op, other = Operator(code="TESTCO", name="Test Operator"), Operator(code="OTHER", name="Other Operator")
    north, south = Region(operator=op, name="North"), Region(operator=op, name="South")
    s.add_all([op, other, north, south])
    sites = []
    for n in range(1, 31):
        site = Site(operator=op, site_code=str(1000 + n), name=f"Site {n:02d}", region=north if n <= 20 else south,
                    locality="Northtown" if n <= 20 else "Southville", source_file="Site Register.xlsx",
                    source_sheet="Sites", source_row=n + 1, source_values={"Site Name": f"Site {n:02d}"},
                    source_latitude=25.0 + n / 100, source_longitude=-24.0, latitude=-24.0, longitude=25.0 + n / 100,
                    coordinate_status=CoordinateStatus.CORRECTED)
        site.technologies = [SiteTechnology(technology=t) for t in (("3G", "4G") if n % 2 == 0 else ("2G",))]
        sites.append(site)
    first, second, third = sites[0], sites[1], sites[2]
    first.site_type, first.structure_type, first.antenna_count = "Shelter", "Roof top", 9
    first.is_verified, first.verified_at = True, dt.datetime(2026, 1, 2, tzinfo=dt.timezone.utc)
    first.external_ids = {"utility_meter_number": "12345"}
    first.attributes = {"power_source": "GRID", "reported_absent": ["solar_power_system"]}
    sites[5].attributes = {"power_source": "grid", "maintenance_zone": "Zone B"}
    third.attributes = {"maintenance_zone": "Zone A"}
    third.antenna_count = 6
    second.latitude = second.longitude = None
    second.coordinate_status = CoordinateStatus.NEEDS_CONFIRMATION
    third.source_latitude, third.source_longitude, third.latitude, third.longitude = -24.0, 25.03, -24.0, 25.03
    third.coordinate_status = CoordinateStatus.ORIGINAL
    s.add_all(sites)

    def asset(site, kind, code, **fields):
        fields.setdefault("source_file", "Site Register.xlsx")
        fields.setdefault("source_sheet", "Equipment A")
        fields.setdefault("source_row", 4)
        item = Asset(site=site, equipment_type=kinds[kind], asset_code=code, **fields)
        s.add(item)
        return item

    asset(first, "bts_bbu", "BTS-1", manufacturer="Huawei", source_values={"Equipment A row 4": {"Base Station": "Huawei"}})
    asset(first, "tower", "TOWER-1", specs={"owner": "TowerCo"})
    asset(first, "battery_bank", "BATT-1", specs={"bank_count": 2})
    asset(first, "diesel_generator", "GEN-1", manufacturer="Perkins", model="P20", serial_number="SN-9",
          installed_on=dt.date(2015, 6, 25), status=AssetStatus.FAULTY, specs={"rated_capacity_kva": 20},
          is_verified=True, verified_at=dt.datetime(2026, 1, 3, tzinfo=dt.timezone.utc))
    asset(second, "rectifier", "RECT-1", manufacturer="Emerson", specs={"module_count": 3})
    # A generated demonstration asset: it must never appear in any inventory figure, list or map.
    asset(third, "tower", "DEMO-TOWER-1", manufacturer="Demo Make", is_synthetic=True, specs={"owner": "Demo"})

    elsewhere = Site(operator=other, site_code="1001", name="Other Site")
    elsewhere.technologies = [SiteTechnology(technology="5G")]
    s.add(elsewhere)
    asset(elsewhere, "bts_bbu", "BTS-1")

    batch = ImportBatch(operator=op, profile="example_inventory", fingerprint="f" * 64, status=ImportStatus.COMPLETED,
                        finished_at=dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc))
    s.add(batch)

    def issue(key, category, code, severity, subject, site=None, status=IssueStatus.OPEN, row=5):
        s.add(ImportIssue(issue_key=key.ljust(64, "0"), batch=batch, last_batch=batch, category=category, code=code,
                          severity=severity, status=status, subject=subject, message=f"{code} for {subject}", site=site,
                          source_file="Site Register.xlsx", source_sheet="Sites", source_row=row,
                          details={"source_values": {"Site Name": subject}}))

    issue("a", "site_reconciliation", "site_id_missing", IssueSeverity.REVIEW, "Delta Yard")
    issue("b", "equipment_reconciliation", "equipment_site_unmatched", IssueSeverity.REVIEW, "Zulu Nowhere", row=9)
    issue("c", "data_quality", "battery_value_unclear", IssueSeverity.REVIEW, "Site 01", site=first)
    issue("d", "gps", "coordinates_exchanged", IssueSeverity.NOTICE, "Site 01", site=first, row=2)
    issue("e", "gps", "coordinates_exchanged", IssueSeverity.NOTICE, "Site 04", site=sites[3])
    issue("f", "data_quality", "meter_value_not_a_number", IssueSeverity.NOTICE, "Site 05", site=sites[4], status=IssueStatus.RESOLVED)
    s.commit()


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    path = tmp_path_factory.mktemp("inventory_api") / "inventory.db"
    url = f"sqlite:///{path.as_posix()}"
    command.upgrade(_alembic(url), "head")
    engine = create_db_engine(url)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as s:
        _fill(s)

    def _db():
        with factory() as session:
            yield session

    app.dependency_overrides[get_db] = _db
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.pop(get_db, None)
        engine.dispose()


def _get(client, path: str, **params):
    response = client.get(f"{API}{path}", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def _site_id(client, code: str) -> int:
    return _get(client, "/sites", q=code, operator="TESTCO")["items"][0]["id"]


def _asset_id(client, site_code: str, asset_code: str) -> int:
    items = _get(client, f"/sites/{_site_id(client, site_code)}/assets")["items"]
    return next(a["id"] for a in items if a["asset_code"] == asset_code)


# --------------------------------------------------------------------------------------------------------- overview

def test_overview_aggregates_come_from_the_database(client):
    data = _get(client, "/overview", operator="TESTCO")
    assert data["sites"] == {"total": 30, "with_equipment": 2, "without_equipment": 28, "verified": 1, "unverified": 29,
                             "with_coordinates": 29, "regions": 2}
    # `records` counts every equipment record held, the generated one included; the inventory figures do not.
    assert data["assets"] == {"total": 5, "verified": 1, "unverified": 4, "records": 6}
    assert data["technologies"] == [{"technology": "2G", "sites": 15}, {"technology": "3G", "sites": 15}, {"technology": "4G", "sites": 15}]
    assert {c["code"]: c["assets"] for c in data["categories"]} == {"active": 1, "passive": 1, "power_environmental": 3}
    assert [c["name"] for c in data["categories"]] == ["Active Infrastructure", "Passive Infrastructure", "Power & Environmental Infrastructure"]
    types = {t["code"]: t["assets"] for t in data["equipment_types"]}
    assert len(types) == 13 and types["bts_bbu"] == 1 and types["sector_antenna"] == 0  # types without records show zero
    assert data["coordinates"] == {"original": 1, "corrected": 28, "needs_confirmation": 1, "none": 0}
    assert data["issues"] == {"review": 3, "notice": 2}  # open only; notices are counted apart from decisions
    assert data["last_import"]["status"] == "completed"


def test_overview_covers_all_operators_unless_one_is_chosen(client):
    everything = _get(client, "/overview")
    assert (everything["sites"]["total"], everything["assets"]["total"]) == (31, 6)
    assert [o["code"] for o in everything["operators"]] == ["OTHER", "TESTCO"]
    other = _get(client, "/overview", operator="other")
    assert (other["sites"]["total"], other["assets"]["total"], other["issues"]) == (1, 1, {"review": 0, "notice": 0})
    assert client.get(f"{API}/overview", params={"operator": "NOBODY"}).status_code == 404


def test_filter_options_list_what_the_data_holds(client):
    data = _get(client, "/options", operator="TESTCO")
    assert data["regions"] == ["North", "South"] and data["technologies"] == ["2G", "3G", "4G"]
    assert data["site_types"] == ["Shelter"] and data["structure_types"] == ["Roof top"]
    assert [c["code"] for c in data["categories"]] == ["active", "passive", "power_environmental"]
    assert {"code": "site_id_missing", "severity": "review", "category": "site_reconciliation"} in data["issue_codes"]


# ------------------------------------------------------------------------------------------------------- site list

def test_site_list_is_paged_on_the_server(client):
    first = _get(client, "/sites", operator="TESTCO", page_size=10)
    assert (first["total"], first["matching"], first["page"], first["pages"], first["page_size"]) == (30, 30, 1, 3, 10)
    assert [s["site_id"] for s in first["items"]] == [str(n) for n in range(1001, 1011)]
    last = _get(client, "/sites", operator="TESTCO", page_size=10, page=3)
    assert [s["site_id"] for s in last["items"]] == [str(n) for n in range(1021, 1031)]
    beyond = _get(client, "/sites", operator="TESTCO", page_size=10, page=99)
    assert beyond["page"] == 3 and len(beyond["items"]) == 10
    assert client.get(f"{API}/sites", params={"page_size": 101}).status_code == 422  # the whole table cannot be requested
    assert client.get(f"{API}/sites", params={"page": 0}).status_code == 422


def test_site_list_rows_carry_the_repository_columns(client):
    row = _get(client, "/sites", operator="TESTCO", q="1001")["items"][0]
    assert row == {
        "id": row["id"], "site_id": "1001", "name": "Site 01", "region": "North", "locality": "Northtown",
        "site_type": "Shelter", "structure_type": "Roof top", "technologies": ["2G"], "antenna_count": 9,
        "power_source": "GRID", "maintenance_zone": None, "latitude": -24.0,
        "longitude": 25.01, "coordinate_status": "corrected", "asset_count": 4, "equipment_records": 4, "is_verified": True,
    }
    blank = _get(client, "/sites", operator="TESTCO", q="1002")["items"][0]
    assert (blank["site_type"], blank["latitude"], blank["coordinate_status"], blank["is_verified"]) == (None, None, "needs_confirmation", False)


def test_site_list_search_by_site_id_and_name(client):
    assert [s["site_id"] for s in _get(client, "/sites", operator="TESTCO", q="1017")["items"]] == ["1017"]
    assert [s["name"] for s in _get(client, "/sites", operator="TESTCO", q="site 2", page_size=100)["items"]] == [f"Site {n}" for n in range(20, 30)]
    assert _get(client, "/sites", operator="TESTCO", q="%")["matching"] == 0  # wildcards are searched literally
    assert _get(client, "/sites", operator="TESTCO", q="_ite")["matching"] == 0
    assert _get(client, "/sites", operator="TESTCO", q="nothing here") == {
        "total": 30, "matching": 0, "page": 1, "pages": 1, "page_size": 25, "items": []}


def test_site_list_filters(client):
    count = lambda **f: _get(client, "/sites", operator="TESTCO", **f)["matching"]  # noqa: E731
    assert (count(region="South"), count(region="North"), count(region="Nowhere")) == (10, 20, 0)
    assert (count(technology="4g"), count(technology="2G"), count(technology="5G")) == (15, 15, 0)
    assert (count(has_equipment=True), count(has_equipment=False)) == (2, 28)
    assert (count(verified=True), count(verified=False)) == (1, 29)
    assert (count(site_type="Shelter"), count(structure_type="Roof top")) == (1, 1)
    assert (count(coordinate_status="needs_confirmation"), count(coordinate_status="original"), count(coordinate_status="none")) == (1, 1, 0)
    assert count(region="South", technology="4G", q="Site 2") == 4  # filters combine: 22, 24, 26, 28
    assert client.get(f"{API}/sites", params={"coordinate_status": "guessed"}).status_code == 422


def test_site_list_sorting(client):
    by_assets = _get(client, "/sites", operator="TESTCO", sort="assets", order="desc", page_size=3)["items"]
    assert [(s["site_id"], s["asset_count"]) for s in by_assets] == [("1001", 4), ("1002", 1), ("1003", 0)]
    by_name = _get(client, "/sites", operator="TESTCO", sort="name", order="desc", page_size=1)["items"]
    assert by_name[0]["name"] == "Site 30"
    assert client.get(f"{API}/sites", params={"sort": "password"}).status_code == 422


# ---------------------------------------------------------------------------------------------------- site details

def test_site_details(client):
    data = _get(client, f"/sites/{_site_id(client, '1001')}")
    assert (data["site_id"], data["name"], data["region"], data["locality"], data["operator"]["code"]) == ("1001", "Site 01", "North", "Northtown", "TESTCO")
    assert (data["site_type"], data["structure_type"], data["antenna_count"], data["technologies"]) == ("Shelter", "Roof top", 9, ["2G"])
    assert data["coordinates"] == {"latitude": -24.0, "longitude": 25.01, "status": "corrected",
                                   "source_latitude": 25.01, "source_longitude": -24.0}
    assert data["asset_count"] == 4
    assert {c["code"]: c["assets"] for c in data["categories"]} == {"active": 1, "passive": 1, "power_environmental": 2}
    assert data["source"] == {"file": "Site Register.xlsx", "sheet": "Sites", "row": 2, "values": {"Site Name": "Site 01"}}
    assert data["verification"]["is_verified"] is True and data["verification"]["verified_at"].startswith("2026-01-02")
    assert data["external_ids"] == {"utility_meter_number": "12345"} and data["attributes"] == {"power_source": "GRID"}
    assert data["reported_absent"] == [{"code": "solar_power_system", "name": "Solar Power System"}]
    assert data["data_quality"] == {"missing_fields": ["address"], "open_issues": {"review": 1, "notice": 1}}


def test_site_details_report_missing_and_unverified_data(client):
    data = _get(client, f"/sites/{_site_id(client, '1002')}")
    assert data["status"] is None and data["address"] is None and data["antenna_count"] is None  # unknown stays empty
    assert data["coordinates"]["latitude"] is None and data["coordinates"]["status"] == "needs_confirmation"
    assert data["coordinates"]["source_latitude"] == 25.02  # the source value is still shown
    assert data["verification"] == {"is_verified": False, "verified_at": None}
    assert data["data_quality"]["missing_fields"] == ["site_type", "structure_type", "address", "coordinates"]
    assert data["reported_absent"] == [] and data["attributes"] == {}
    empty = _get(client, f"/sites/{_site_id(client, '1010')}")
    assert empty["asset_count"] == 0 and all(c["assets"] == 0 for c in empty["categories"])


@pytest.mark.parametrize("path, status", [
    ("/sites/999999", 404), ("/sites/0", 422), ("/sites/abc", 422), ("/sites/-1", 422), ("/sites/99999999999999999999", 422),
    ("/sites/999999/assets", 404), ("/assets/999999", 404), ("/assets/0", 422), ("/assets/1.5", 422), ("/assets/x' OR 1=1", 422),
])
def test_invalid_site_and_asset_ids(client, path, status):
    response = client.get(f"{API}{path}")
    assert response.status_code == status
    body = response.json()
    assert set(body) == {"error", "message", "details"} and "Traceback" not in response.text
    if status == 404:
        assert body["error"] == "not_found"


# ------------------------------------------------------------------------------------------------------- equipment

def test_site_equipment_is_filtered_by_category(client):
    site = _site_id(client, "1001")
    everything = _get(client, f"/sites/{site}/assets")
    assert everything["matching"] == 4 and everything["category"] is None and everything["site"]["site_id"] == "1001"
    codes = lambda category: [a["asset_code"] for a in _get(client, f"/sites/{site}/assets", category=category)["items"]]  # noqa: E731
    assert codes("active") == ["BTS-1"]
    assert codes("passive") == ["TOWER-1"]
    assert codes("power_environmental") == ["BATT-1", "GEN-1"]
    power = _get(client, f"/sites/{site}/assets", category="power_environmental")
    assert power["category"] == {"code": "power_environmental", "name": "Power & Environmental Infrastructure"}
    assert all(a["category"]["code"] == "power_environmental" for a in power["items"])
    assert client.get(f"{API}/sites/{site}/assets", params={"category": "furniture"}).status_code == 404


def test_site_equipment_never_includes_another_sites_assets(client):
    assert [a["asset_code"] for a in _get(client, f"/sites/{_site_id(client, '1002')}/assets")["items"]] == ["RECT-1"]
    assert _get(client, f"/sites/{_site_id(client, '1002')}/assets", category="active")["items"] == []
    assert _get(client, f"/sites/{_site_id(client, '1010')}/assets")["matching"] == 0
    paged = _get(client, f"/sites/{_site_id(client, '1001')}/assets", page_size=3, page=2)
    assert (paged["pages"], len(paged["items"])) == (2, 1)


def test_asset_details(client):
    data = _get(client, f"/assets/{_asset_id(client, '1001', 'GEN-1')}")
    assert data["equipment_type"] == {"code": "diesel_generator", "name": "Diesel Generator"}
    assert (data["asset_code"], data["manufacturer"], data["model"], data["serial_number"]) == ("GEN-1", "Perkins", "P20", "SN-9")
    assert (data["installed_on"], data["status"], data["condition"]) == ("2015-06-25", "faulty", None)
    assert data["site"] == {"id": _site_id(client, "1001"), "site_id": "1001", "name": "Site 01", "region": "North"}
    assert data["source"]["file"] == "Site Register.xlsx" and (data["source"]["sheet"], data["source"]["row"]) == ("Equipment A", 4)
    assert data["verification"]["is_verified"] is True
    assert data["missing_fields"] == ["condition"]


def test_asset_specifications_are_those_of_its_equipment_type_only(client):
    generator = _get(client, f"/assets/{_asset_id(client, '1001', 'GEN-1')}")
    assert [s["key"] for s in generator["specifications"]] == [
        "rated_capacity_kva", "fuel_type", "fuel_tank_capacity_l", "running_hours", "installation_year"]
    rated = generator["specifications"][0]
    assert rated == {"key": "rated_capacity_kva", "label": "Rated capacity", "unit": "kVA", "data_type": "number", "value": 20}
    assert [s["value"] for s in generator["specifications"][1:]] == [None, None, None, None]  # not in the source: not invented
    battery = _get(client, f"/assets/{_asset_id(client, '1001', 'BATT-1')}")
    assert {s["key"]: s["value"] for s in battery["specifications"]} == {
        "chemistry": None, "nominal_voltage_v": None, "capacity_ah": None, "bank_count": 2}
    assert not {s["key"] for s in battery["specifications"]} & {"rated_capacity_kva", "owner", "diameter_m"}
    assert (generator["specifications_recorded"], generator["specifications_defined"]) == (1, 5)


def test_asset_details_report_missing_and_unverified_data(client):
    data = _get(client, f"/assets/{_asset_id(client, '1001', 'TOWER-1')}")
    assert (data["manufacturer"], data["model"], data["serial_number"], data["installed_on"], data["status"], data["condition"]) == (None,) * 6
    assert data["missing_fields"] == ["manufacturer", "model", "serial_number", "installed_on", "status", "condition"]
    assert data["verification"] == {"is_verified": False, "verified_at": None}
    assert {s["key"]: s["value"] for s in data["specifications"]} == {"owner": "TowerCo", "structure_type": None, "height_m": None}
    assert data["notes"] is None and data["technologies"] == []


# ---------------------------------------------------------------------------------------------------- data quality

def test_issues_keep_notices_apart_from_decisions(client):
    review = _get(client, "/issues", operator="TESTCO", severity="review")
    assert review["counts"] == {"review": 3, "notice": 2} and review["matching"] == 3
    assert {i["severity"] for i in review["items"]} == {"review"}
    assert [i["code"] for i in review["items"]] == ["battery_value_unclear", "equipment_site_unmatched", "site_id_missing"]
    notice = _get(client, "/issues", operator="TESTCO", severity="notice")
    assert notice["matching"] == 2 and {i["code"] for i in notice["items"]} == {"coordinates_exchanged"}
    assert notice["codes"] == [{"code": "coordinates_exchanged", "category": "gps", "count": 2}]


def test_issue_rows_show_source_and_linked_site(client):
    held = _get(client, "/issues", code="site_id_missing")["items"][0]
    assert (held["subject"], held["site"], held["status"], held["category"]) == ("Delta Yard", None, "open", "site_reconciliation")
    assert held["source"] == {"file": "Site Register.xlsx", "sheet": "Sites", "row": 5}
    assert held["details"] == {"source_values": {"Site Name": "Delta Yard"}}
    linked = _get(client, "/issues", code="battery_value_unclear")["items"][0]
    assert linked["site"]["site_id"] == "1001"


def test_issue_filters_and_paging(client):
    count = lambda **f: _get(client, "/issues", operator="TESTCO", **f)["matching"]  # noqa: E731
    assert (count(), count(status="resolved"), count(status="all"), count(status="ignored")) == (5, 1, 6, 0)
    assert (count(category="gps"), count(code="site_id_missing"), count(q="zulu"), count(q="site_id_missing")) == (2, 1, 1, 1)
    assert count(site_id=_site_id(client, "1001")) == 2 and count(site_id=_site_id(client, "1001"), severity="notice") == 1
    page = _get(client, "/issues", operator="TESTCO", page_size=2, page=3)
    assert (page["pages"], len(page["items"])) == (3, 1)
    assert client.get(f"{API}/issues", params={"severity": "fatal"}).status_code == 422
    assert client.get(f"{API}/issues", params={"page_size": 500}).status_code == 422


def test_data_quality_summary(client):
    data = _get(client, "/data-quality", operator="TESTCO")
    assert data["issues"] == {"review": 3, "notice": 2}
    assert data["unverified"] == {"sites": 29, "sites_total": 30, "assets": 4, "assets_total": 5}
    assert data["coordinates"] == {"original": 1, "corrected": 28, "needs_confirmation": 1, "none": 0}
    by_code = {e["code"]: e for e in data["equipment"]}
    assert len(by_code) == 13
    generator = by_code["diesel_generator"]
    assert generator["assets"] == 1 and set(generator["missing"].values()) == {0, 1} and generator["missing"]["condition"] == 1
    assert by_code["tower"]["missing"] == {"manufacturer": 1, "model": 1, "serial_number": 1, "installed_on": 1, "status": 1, "condition": 1}
    assert {s["key"]: s["recorded"] for s in by_code["battery_bank"]["specifications"]} == {
        "chemistry": 0, "nominal_voltage_v": 0, "capacity_ah": 0, "bank_count": 1}
    limits = data["limitations"]
    assert "Sector Antenna" in limits["equipment_types_without_records"] and "Tower" not in limits["equipment_types_without_records"]
    assert (limits["sites_without_equipment"], limits["sites_without_usable_coordinates"], limits["sites_with_unknown_status"]) == (28, 1, 30)
    assert (limits["site_rows_held"], limits["equipment_rows_held"]) == (1, 1)


# ------------------------------------------------------------------- overview distributions, map, equipment register

def test_overview_distributions(client):
    data = _get(client, "/overview", operator="TESTCO")
    assert data["regions"] == [{"region": "North", "sites": 20, "assets": 5}, {"region": "South", "sites": 10, "assets": 0}]  # the demonstration asset is not counted
    assert data["manufacturers"] == {"assets": 3, "distinct": 3, "items": [
        {"manufacturer": "Emerson", "assets": 1}, {"manufacturer": "Huawei", "assets": 1}, {"manufacturer": "Perkins", "assets": 1}]}
    assert data["site_types"] == [{"site_type": "Shelter", "sites": 1}, {"site_type": None, "sites": 29}]
    # Values that differ only in case are one value, labelled as most often written.
    assert data["power_sources"][0]["sites"] == 2 and data["power_sources"][0]["power_source"].casefold() == "grid"
    assert data["power_sources"][-1] == {"power_source": None, "sites": 28}
    assert data["maintenance_zones"] == [{"maintenance_zone": "Zone A", "sites": 1}, {"maintenance_zone": "Zone B", "sites": 1},
                                         {"maintenance_zone": None, "sites": 28}]
    assert data["antennas"] == {"reported": 15, "sites_reporting": 2, "by_count": [{"antennas": 6, "sites": 1}, {"antennas": 9, "sites": 1}]}
    coverage = {c["code"]: (c["sites"], c["assets"]) for c in data["coverage"]}
    assert len(coverage) == 13 and coverage["tower"] == (1, 1) and coverage["rectifier"] == (1, 1) and coverage["sector_antenna"] == (0, 0)


def test_filter_options_for_the_new_filters(client):
    data = _get(client, "/options", operator="TESTCO")
    assert [v.casefold() for v in data["power_sources"]] == ["grid"] and data["maintenance_zones"] == ["Zone A", "Zone B"]
    assert data["manufacturers"] == ["Emerson", "Huawei", "Perkins"]  # the demonstration make is not offered
    assert "faulty" in data["asset_statuses"]


def test_site_list_attribute_filters_sorting_and_columns(client):
    count = lambda **f: _get(client, "/sites", operator="TESTCO", **f)["matching"]  # noqa: E731
    assert (count(power_source="grid"), count(power_source="GRID"), count(power_source="solar")) == (2, 2, 0)
    assert (count(maintenance_zone="Zone A"), count(maintenance_zone="zone b"), count(maintenance_zone="Zone C")) == (1, 1, 0)
    assert count(power_source="grid", maintenance_zone="Zone B") == 1
    by_antennas = _get(client, "/sites", operator="TESTCO", sort="antennas", order="desc", page_size=2)["items"]
    assert [(s["site_id"], s["antenna_count"]) for s in by_antennas] == [("1001", 9), ("1003", 6)]
    by_locality = _get(client, "/sites", operator="TESTCO", sort="locality", order="desc", page_size=1)["items"]
    assert by_locality[0]["locality"] == "Southville"
    third = _get(client, "/sites", operator="TESTCO", q="1003")["items"][0]
    assert (third["maintenance_zone"], third["power_source"], third["asset_count"]) == ("Zone A", None, 0)  # demo asset not counted


def test_site_details_equipment_summary_and_neighbours(client):
    first = _get(client, f"/sites/{_site_id(client, '1001')}")
    assert [(t["code"], t["assets"]) for t in first["equipment_types"]] == [("bts_bbu", 1), ("tower", 1), ("battery_bank", 1), ("diesel_generator", 1)]
    assert first["position"]["index"] == 1 and first["position"]["of"] == 30 and first["position"]["previous"] is None
    assert first["position"]["next"]["site_id"] == "1002"
    last = _get(client, f"/sites/{_site_id(client, '1030')}")
    assert last["position"]["previous"]["site_id"] == "1029" and last["position"]["next"] is None  # stays within the operator
    third = _get(client, f"/sites/{_site_id(client, '1003')}")
    assert third["asset_count"] == 0 and third["equipment_types"] == []  # only a demonstration asset is there


def test_network_map(client):
    data = _get(client, "/map", operator="TESTCO")
    assert (data["total"], data["matching"], data["mapped"], data["not_mapped"]) == (30, 30, 29, 1)
    points = {p["site_id"]: p for p in data["points"]}
    assert "1002" not in points  # no usable coordinates: counted, not placed
    assert points["1001"] == {"id": points["1001"]["id"], "site_id": "1001", "name": "Site 01", "region": "North",
                              "latitude": -24.0, "longitude": 25.01, "coordinate_status": "corrected",
                              "technologies": ["2G"], "asset_count": 4}
    assert points["1003"]["asset_count"] == 0
    south = _get(client, "/map", operator="TESTCO", region="South", technology="4G")
    assert (south["matching"], south["mapped"]) == (5, 5) and {p["region"] for p in south["points"]} == {"South"}
    assert _get(client, "/map", operator="TESTCO", q="nothing here")["points"] == []
    assert client.get(f"{API}/map", params={"coordinate_status": "guessed"}).status_code == 422


def test_equipment_register_lists_source_records_and_marks_demonstration_assets(client):
    data = _get(client, "/assets", operator="TESTCO", record_type="source_inventory")
    assert (data["total"], data["matching"], data["page"], data["pages"]) == (5, 5, 1, 1)
    assert [(a["site"]["site_id"], a["asset_code"]) for a in data["items"]] == [
        ("1001", "BTS-1"), ("1001", "TOWER-1"), ("1001", "BATT-1"), ("1001", "GEN-1"), ("1002", "RECT-1")]
    assert {a["provenance"] for a in data["items"]} == {"source_inventory"}
    assert [a["asset_ref"] for a in data["items"]][:2] == ["TESTCO-1001-BTS-1", "TESTCO-1001-TOWER-1"]
    # One register: the demonstration asset is listed, marked, and counted apart from the inventory total.
    both = _get(client, "/assets", operator="TESTCO")
    assert (both["total"], both["demonstration_total"], both["matching"], both["matching_demonstration"]) == (5, 1, 6, 1)
    demo = [a for a in both["items"] if a["provenance"] == "demonstration"]
    assert [(a["asset_code"], a["asset_ref"], a["is_verified"]) for a in demo] == [("DEMO-TOWER-1", "DEMO-TOWER-1", False)]
    only = _get(client, "/assets", record_type="demonstration")
    assert [a["asset_code"] for a in only["items"]] == ["DEMO-TOWER-1"] and both["demonstration_label"] == "Demonstration – Not Verified"
    references = [a["asset_ref"] for a in _get(client, "/assets", page_size=100)["items"]]
    assert len(references) == len(set(references))  # no duplicate canonical asset identifiers
    row = data["items"][3]
    assert (row["equipment_type"]["code"], row["category"]["code"], row["manufacturer"], row["status"], row["installation_year"]) == (
        "diesel_generator", "power_environmental", "Perkins", "faulty", 2015)
    assert row["site"] == {"id": row["site"]["id"], "site_id": "1001", "name": "Site 01", "region": "North"}
    assert _get(client, "/assets")["total"] == 6  # every operator, still without the demonstration asset


def test_equipment_register_search_filters_sorting_and_paging(client):
    find = lambda **f: [a["asset_code"] for a in _get(client, "/assets", operator="TESTCO", record_type="source_inventory", **f)["items"]]  # noqa: E731
    assert find(q="perkins") == ["GEN-1"] and find(q="1002") == ["RECT-1"] and find(q="Site 01") == ["BTS-1", "TOWER-1", "BATT-1", "GEN-1"]
    assert find(q="Demo") == [] and find(manufacturer="Demo Make") == [] and find(q="%") == []
    assert find(category="power_environmental") == ["BATT-1", "GEN-1", "RECT-1"] and find(category="passive") == ["TOWER-1"]
    assert find(equipment_type="tower") == ["TOWER-1"] and find(equipment_type="sector_antenna") == []
    assert find(manufacturer="huawei") == ["BTS-1"] and find(region="South") == []
    assert find(status="faulty") == ["GEN-1"] and len(find(status="unknown")) == 4
    assert find(has_manufacturer=False) == ["TOWER-1", "BATT-1"] and len(find(has_manufacturer=True)) == 3
    assert find(has_specifications=False) == ["BTS-1"] and len(find(has_specifications=True)) == 4
    assert find(category="power_environmental", has_manufacturer=True, q="Site 01") == ["GEN-1"]
    assert find(sort="manufacturer", order="desc")[0] == "GEN-1" and find(sort="equipment_type", order="desc")[0] == "GEN-1"
    assert find(sort="site_id", order="desc")[0] == "RECT-1"
    page = _get(client, "/assets", operator="TESTCO", record_type="source_inventory", page_size=2, page=3)
    assert (page["pages"], [a["asset_code"] for a in page["items"]]) == (3, ["RECT-1"])
    for bad in ({"status": "stolen"}, {"sort": "password"}, {"page_size": 101}, {"page": 0}, {"record_type": "actual"}):
        assert client.get(f"{API}/assets", params=bad).status_code == 422


def test_installation_year_is_shown_when_the_source_has_no_date(client):
    session = next(app.dependency_overrides[get_db]())
    site = session.query(Site).filter_by(site_code="1004").one()
    kind = session.query(EquipmentType).filter_by(code="diesel_generator").one()
    session.add(Asset(site=site, equipment_type=kind, asset_code="GEN-1", specs={"installation_year": 2016},
                      source_file="Site Register.xlsx", source_sheet="Generators", source_row=7))
    session.commit()
    try:
        year_only = _get(client, f"/assets/{_asset_id(client, '1004', 'GEN-1')}")
        assert (year_only["installed_on"], year_only["installation_year"]) == (None, 2016)
        dated = _get(client, f"/assets/{_asset_id(client, '1001', 'GEN-1')}")
        assert (dated["installed_on"], dated["installation_year"]) == ("2015-06-25", 2015)
        assert _get(client, f"/assets/{_asset_id(client, '1001', 'TOWER-1')}")["installation_year"] is None  # nothing is invented
    finally:
        session.query(Asset).filter_by(site_id=site.id).delete()
        session.commit()
        session.close()


def test_issue_region_filter_and_distribution(client):
    north = _get(client, "/issues", operator="TESTCO", status="all", region="North")
    assert north["matching"] == 4 and all(i["site"] for i in north["items"])
    assert _get(client, "/issues", operator="TESTCO", region="South")["matching"] == 0
    spread = _get(client, "/data-quality", operator="TESTCO")["distribution"]
    assert {(c["code"], c["severity"], c["issues"]) for c in spread["codes"]} == {
        ("coordinates_exchanged", "notice", 2), ("site_id_missing", "review", 1), ("equipment_site_unmatched", "review", 1),
        ("battery_value_unclear", "review", 1)}
    assert {c["category"]: (c["review"], c["notice"]) for c in spread["categories"]} == {
        "gps": (0, 2), "site_reconciliation": (1, 0), "equipment_reconciliation": (1, 0), "data_quality": (1, 0)}
    assert {r["region"]: (r["review"], r["notice"]) for r in spread["regions"]} == {"North": (1, 2), None: (2, 0)}


def test_demonstration_assets_stay_out_of_every_inventory_figure(client):
    everything = _get(client, "/overview")
    assert everything["assets"]["total"] == 6 and everything["manufacturers"]["assets"] == 3
    assert all(m["manufacturer"] != "Demo Make" for m in everything["manufacturers"]["items"])
    assert {c["code"]: c["assets"] for c in everything["coverage"]}["tower"] == 1
    quality = {e["code"]: e["assets"] for e in _get(client, "/data-quality")["equipment"]}
    assert quality["tower"] == 1
    # Under its site the demonstration asset is listed after the source records and marked; the site's count leaves it out.
    third = next(s for s in _get(client, "/sites", q="1003")["items"])
    site = _get(client, f"/sites/{third['id']}")
    assert (third["asset_count"], site["asset_count"], site["demonstration_assets"]) == (0, 0, 1)
    listed = _get(client, f"/sites/{third['id']}/assets")
    assert [(a["asset_code"], a["provenance"]) for a in listed["items"]] == [("DEMO-TOWER-1", "demonstration")] and listed["demonstration"] == 1
    assert _get(client, f"/sites/{third['id']}/assets", record_type="source_inventory")["items"] == []
    details = _get(client, f"/assets/{listed['items'][0]['id']}")
    assert (details["provenance"], details["provenance_label"], details["verification"]["is_verified"]) == ("demonstration", "Demonstration – Not Verified", False)


# --------------------------------------------------------------------------------------------- safety and contract

def test_inventory_api_is_read_only_and_serves_no_files():
    paths = {path: set(methods) for path, methods in app.openapi()["paths"].items() if path.startswith(API)}
    assert set(paths) == {f"{API}{p}" for p in ("/overview", "/options", "/sites", "/map", "/sites/{site_id}",
                                                "/sites/{site_id}/assets", "/assets", "/assets/{asset_id}", "/issues",
                                                "/data-quality")}
    assert all(methods == {"get"} for methods in paths.values())
    static = [r for r in app.routes if type(r).__name__ == "Mount"]
    assert static == []  # no folder (database, workbooks, reports) is served


@pytest.mark.parametrize("path", ["/data/knot.db", "/api/inventory/data/knot.db", "/api/inventory/../data/knot.db",
                                  "/api/inventory/import_reports", "/config/import/example_inventory.json"])
def test_database_and_source_files_are_not_reachable(client, path):
    assert client.get(path).status_code == 404


def test_inventory_api_reports_a_database_that_is_not_set_up(tmp_path):
    engine = create_db_engine(f"sqlite:///{(tmp_path / 'empty.db').as_posix()}")
    factory = sessionmaker(bind=engine)

    def _db():
        with factory() as session:
            yield session

    previous = app.dependency_overrides.get(get_db)
    app.dependency_overrides[get_db] = _db
    try:
        response = TestClient(app).get(f"{API}/overview")
        assert response.status_code == 503 and response.json()["error"] == "inventory_unavailable"
    finally:
        if previous is None:
            app.dependency_overrides.pop(get_db, None)
        else:
            app.dependency_overrides[get_db] = previous
        engine.dispose()


def test_existing_api_paths_are_unchanged():
    added = (API, "/api/maintenance", "/api/governance")  # each has its own tests
    paths = {p for p in app.openapi()["paths"] if not p.startswith(added)}
    assert paths == {
        "/api/health", "/api/config", "/api/validate", "/api/process", "/api/jobs/{job_id}", "/api/jobs/{job_id}/records",
        "/api/gis", "/api/jobs/{job_id}/gis", "/api/jobs/{job_id}/gis/sites/{site_id}", "/api/invoices/validate",
        "/api/jobs/{job_id}/invoices", "/api/jobs/{job_id}/download/invoices", "/api/analytics",
        "/api/jobs/{job_id}/analytics", "/api/jobs/{job_id}/analytics/query", "/api/jobs/{job_id}/download/master",
        "/api/jobs/{job_id}/download/mapping", "/api/jobs/{job_id}/download/exceptions",
    }


def _inventory_sources() -> dict[str, str]:
    return {f.name: f.read_text(encoding="utf-8") for f in sorted((SRC / "inventory").iterdir()) if f.is_file()}


def test_frontend_inventory_requests_match_the_api():
    api_js = _inventory_sources()["inventoryApi.js"]
    spec = app.openapi()["paths"]
    called = set(re.findall(r'get\(\s*[`"]([^`"?]+)', api_js))
    normalised = {re.sub(r"\$\{[^}]+\}", "{id}", path) for path in called}
    served = {re.sub(r"\{[^}]+\}", "{id}", p.removeprefix(API)) for p in spec if p.startswith(API)}
    assert normalised == served
    allowed = {p["name"] for path in spec if path.startswith(API) for p in spec[path]["get"].get("parameters", [])}
    sent = set(re.findall(r"\b([a-z_]+): ", "\n".join(re.findall(r"query\(\{([^}]*)\}", api_js))))
    assert sent and sent <= allowed, sent - allowed


def test_frontend_inventory_holds_no_client_records():
    sources = _inventory_sources()
    assert {"inventoryApi.js", "NetworkOverview.jsx", "SiteRepository.jsx", "SiteDetails.jsx", "AssetDetails.jsx",
            "DataQuality.jsx", "EquipmentRegister.jsx", "NetworkMap.jsx"} <= set(sources)
    combined = "\n".join(sources.values())
    # Names an operator profile kept on this machine uses (those files are not in Git), and equipment makes.
    words = {"Huawei", "Perkins", "Ericsson"}
    for path in (BACKEND_DIR / "config" / "import").glob("*.json"):
        profile = json.loads(path.read_text(encoding="utf-8"))
        if path.name != "example_inventory.json":
            words |= {profile["operator"]["code"], profile["operator"]["name"], profile["country"]["name"]}
    for word in words:
        assert word.casefold() not in combined.casefold(), word
    assert "Not available in source" in combined
    assert "fetch(" not in "".join(v for k, v in sources.items() if k != "inventoryApi.js")  # one place talks to the API


def test_inventory_pages_are_in_the_existing_navigation():
    app_jsx = (SRC / "App.jsx").read_text(encoding="utf-8")
    for page in ('id: "network"', 'id: "sites"', 'id: "equipment"', 'id: "quality"', "./inventory/NetworkOverview.jsx",
                 "./inventory/SiteRepository.jsx", "./inventory/EquipmentRegister.jsx", "./inventory/DataQuality.jsx"):
        assert page in app_jsx, page
    for page in ('id: "overview"', 'id: "master"', 'id: "gis"', 'id: "invoices"'):
        assert page in app_jsx, page
