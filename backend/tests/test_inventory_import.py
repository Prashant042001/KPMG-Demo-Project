"""Inventory import: workbook reading, site reconciliation, equipment creation, coordinates, repeat imports.

Every workbook here is synthetic and built in a temporary folder. No operator data is used.
"""
from __future__ import annotations

import copy
import datetime as dt
import hashlib
import shutil
import subprocess
import sys
from pathlib import Path

import openpyxl
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import db
from app.config import BACKEND_DIR, get_settings
from app.db import create_db_engine
from app.inventory.importer import InventoryImportError, RepeatImportError, load_profile, record_failure, run_import
from app.inventory.importer import parsing as p
from app.inventory.importer.__main__ import main as import_command
from app.inventory.importer.report import database_counts, write_reports
from app.inventory.importer.workbooks import open_source, read_table
from app.inventory.models import (
    Asset, AssetStatus, CoordinateStatus, ImportBatch, ImportIssue, ImportStatus, IssueSeverity, IssueStatus, Operator,
    Region, Site, SiteTechnology,
)
from app.inventory.seed import seed_reference_data

SITE_HEADER = ["Site ID", "Site Name", "Location", "District", "Latitude", "Longitude", "Technology", "Antennas"]
ZONE_A_HEADER = ["Site Name", "Site Type", "Tower", "Rectifier", "Modules", "Batteries", "Base Station",
                 "Air Conditioning", "Generator", "Solar", "Power Source", "Meter Number"]
ZONE_B_HEADER = ["Site Name", "Rectifier", "Modules", "Batteries", "Base Station", "Air Conditioning", "Generator", "Solar",
                 "Power Source", "Meter Number"]

# Site ID, name, location, district, "latitude", "longitude", technology, antennas. The country box of the profile is
# latitude -27..-17 and longitude 20..30.
SITES = [
    [1001, "Alpha Hill", "Northtown", "North", 25.5, -24.5, "2G/3G/4G", 9],  # row 2: exchanged coordinates
    ["0456", "Bravo Ridge ", "Northtown ", "North", -22.0, 27.0, "3G", 3],  # row 3: as labelled; ID with a leading zero
    [1003, "Charlie Park", "Southville", "South", 95.0, 200.0, "2G", 3],  # row 4: implausible either way
    [None, "Delta Yard", "Southville", "South", 25.1, -24.1, "2G/3G", 6],  # row 5: no Site ID
    [2000, "Echo Mast", "Southville", "South", 25.2, -24.2, "2G/3G", 6],  # rows 6-7: one Site ID, two sites
    [2000, "Echo Mast Annex", "Southville", "South", 25.3, -24.3, "2G/3G", 6],
    ["0123", "Foxtrot One", "Southville", "South", 25.4, -24.4, "3G", 3],  # rows 8-9: equal once zeros are ignored
    [123, "Foxtrot Two", "Southville", "South", 25.6, -24.6, "3G", 3],
    [1010, "Golf Tower", "Eastfield", "Northh", 25.7, -24.7, "3G/4G", 6],  # row 10: district resembles "North"
    [1011, "Hotel Plaza", "Eastfield", "South", 25.8, -24.8, "3G", 3],
    [1012, "India Depot", "Eastfield", "South", 25.9, -24.9, "3G", 3],
    [1013, "Juliet Works", "Eastfield", "South", 26.0, -25.0, "3G", 3],
    [1014, "Kilo Station", "Eastfield", "South", 26.1, -25.1, "3G", 3],
    [1015, "Lima Court", "Eastfield", "South", 26.2, -25.2, "3G", 3],
]
ZONE_A = [
    [None] * 12,  # row 1
    ZONE_A_HEADER,  # row 2
    ["NORTH REGION"] + [None] * 11,  # row 3: section
    ["ALPHA HILL", "SHELTER", "TOWERCO", "HUAWEI", 2, 2, "Huawei", "2*YORK 18000BTU", "AVAILABLE", "SOLAR", "GRID", 12345],  # 4
    [None] * 12,  # 5
    ["SOUTH REGION"] + ZONE_A_HEADER[1:],  # row 6: repeated header carrying the next section
    ["bravo-ridge", "OUTDOOR", "ROOF TOP", "nil", "NIL", "NIL", "Huawei", None, "N", None, "GRID", "LOCKED"],  # 7
    ["Charly Park", "OUTDOOR", "TOWERCO", "HUAWEI", 2, 2, "Huawei", None, None, None, "GRID", 1],  # 8: close name only
    ["Zulu Nowhere", "OUTDOOR", "TOWERCO", "HUAWEI", 2, 2, "Huawei", None, None, None, "GRID", 2],  # 9: no such site
    ["Delta Yard", "OUTDOOR", "TOWERCO", "HUAWEI", 2, 2, "Huawei", None, None, None, "GRID", 3],  # 10: site is held
    ["Golf Tower", "SHELTER", "OWN", "EMMERSON 701", 3, "CUBE", "Huawei", "PANASONIC,LG 12000BTU", "20 KVA Perkins", None, "GRID", 777],  # 11
    ["Golf Tower", "SHELTER", "OWN", "EMMERSON 701", 3, "CUBE", "Huawei", "PANASONIC,LG 12000BTU", "20 KVA Perkins", None, "GRID", 777],  # 12
    ["India Depot", "OUTDOOR", "TOWERCO", "HUAWEI", 2, 2, "Huawei", None, None, None, "GRID", 4],  # 13-14: rows disagree
    ["India Depot", "OUTDOOR", "TOWERCO", "HUAWEI", 2, 4, "Huawei", None, None, None, "GRID", 4],
    ["Hotel Plaza", "OUTDOOR", "TOWERCO", "HUAWEI", 2, 2, "Huawei", None, None, None, "GRID", 5],  # 15: name shared with a held site
]
ZONE_B = [
    ZONE_B_HEADER,
    ["Juliet Works", "Com 10", 2, "3 LITHIUM", "Huawei", "Gree/12000btu", "NOT WORKING", None, "GRID", 999],  # row 2
    ["Kilo Station", "HUAWEI/ERICSON", 2, 1, "Erricson", "outdoor unit", "20 KVA Cummins", "Solar", "GRID", None],  # 3
    ["Lima Court", None, None, None, None, None, None, None, None, None],  # 4: nothing stated
]
GENERATORS = [
    ["Site Name", "Installation Date", "Make"],
    ["Alpha Hill", 2014, "Perkins"],  # row 2: year only
    ["Kilo Station", "25-06-2015", "Perkins"],  # 3: exact date; make differs from the zone sheet
    ["Juliet Works", dt.datetime(2016, 3, 1), "Cummins"],  # 4: day and month cannot be told apart
    ["Lima Court", 2017, "Lister Petter"],  # 5: the only evidence of this generator
    ["Bravo Ridge", 2018, "Perkins"],  # 6: the zone sheet says there is no generator
]
FILES = ("Site Register.xlsx", "Network Sites.xlsx", "Antenna Sites.xlsx")


def _save(path: Path, sheets: dict[str, list[list]]) -> None:
    book = openpyxl.Workbook()
    book.remove(book.active)
    for name, rows in sheets.items():
        sheet = book.create_sheet(name)
        for row in rows:
            sheet.append(row)
    book.save(path)


def _workbooks(folder: Path, sites=SITES, zone_a=ZONE_A, zone_b=ZONE_B, generators=GENERATORS) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    _save(folder / FILES[0], {
        "Sites": [SITE_HEADER, *sites], "Equipment A": zone_a, "Equipment B": zone_b, "Generators": generators,
        "Notes": [["Site Name"], ["Ignored Site"]],
    })
    listed = [[n, *row[1:]] for n, row in enumerate(sites, start=1)]
    listed.append([len(listed) + 1, "Hotel-Plaza", "Eastfield", "South", 25.8, -24.8, "2G/3G", 6])  # not in the Site ID list
    _save(folder / FILES[1], {"Sites": [["No", *SITE_HEADER[1:7]], *[row[:7] for row in listed]]})
    _save(folder / FILES[2], {"Sites": [["No", *SITE_HEADER[1:]], *listed]})
    return folder


@pytest.fixture(scope="module")
def profile() -> dict:
    """The generic example profile shipped with the application, under a test operator."""
    data = copy.deepcopy(load_profile())
    data["operator"] = {"code": "TESTCO", "name": "Test Operator"}
    return data


@pytest.fixture(scope="module")
def vocab(profile) -> p.Vocabulary:
    return p.Vocabulary(profile["vocabulary"])


def _alembic(url: str) -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.attributes["configure_logging"] = False
    cfg.set_main_option("sqlalchemy.url", url)
    return cfg


@pytest.fixture(scope="module")
def migrated_template(tmp_path_factory) -> Path:
    path = tmp_path_factory.mktemp("import") / "template.db"
    url = f"sqlite:///{path.as_posix()}"
    command.upgrade(_alembic(url), "head")
    engine = create_db_engine(url)
    with Session(engine) as s:
        seed_reference_data(s)
        s.commit()
    engine.dispose()
    return path


@pytest.fixture
def db_path(migrated_template, tmp_path) -> Path:
    path = tmp_path / "inventory.db"
    shutil.copy(migrated_template, path)
    return path


@pytest.fixture
def session(db_path):
    engine = create_db_engine(f"sqlite:///{db_path.as_posix()}")
    with Session(engine) as s:
        yield s
    engine.dispose()


@pytest.fixture
def source(tmp_path) -> Path:
    return _workbooks(tmp_path / "source")


@pytest.fixture
def imported(session, source, profile) -> ImportBatch:
    batch = run_import(session, source, profile)
    session.commit()
    return batch


def _site(s: Session, code: str) -> Site:
    return s.scalars(select(Site).where(Site.site_code == code)).one()


def _assets(s: Session, code: str) -> dict[str, Asset]:
    return {a.asset_code: a for a in _site(s, code).assets}


def _issues(s: Session, code: str) -> list[ImportIssue]:
    return list(s.scalars(select(ImportIssue).where(ImportIssue.code == code).order_by(ImportIssue.source_row)))


def _count(s: Session, model) -> int:
    return s.scalar(select(func.count()).select_from(model))


def _checksums(folder: Path) -> dict[str, str]:
    return {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in sorted(folder.iterdir())}


# ---------------------------------------------------------------------------------------------------- single values

def test_name_key_ignores_case_spaces_and_punctuation():
    assert p.name_key(" Alpha-Tower ") == p.name_key("alpha tower") == "alphatower"
    assert p.name_key("Alpha 2") != p.name_key("Alpha 3")
    assert p.name_key(None) == ""


@pytest.mark.parametrize("latitude, longitude, status, used", [
    (-24.5, 25.5, "original", (-24.5, 25.5)),
    (25.5, -24.5, "corrected", (-24.5, 25.5)),
    (95.0, 200.0, "needs_confirmation", (None, None)),
    (0.0, 0.0, "needs_confirmation", (None, None)),
    ("x", 25.5, "needs_confirmation", (None, None)),
    (None, None, None, (None, None)),
])
def test_coordinates_are_used_only_when_exactly_one_reading_is_plausible(profile, latitude, longitude, status, used):
    c = p.classify_coordinates(latitude, longitude, profile["country"])
    assert (c.status, (c.latitude, c.longitude)) == (status, used)
    assert (c.finding is None) == (status == "original")
    if isinstance(latitude, float):
        assert (c.source_latitude, c.source_longitude) == (latitude, longitude)  # never altered


def test_coordinates_plausible_both_ways_are_not_used():
    country = {"name": "Square", "latitude": [-10, 10], "longitude": [-10, 10]}
    assert p.classify_coordinates(1.0, 2.0, country).status == "needs_confirmation"


@pytest.mark.parametrize("value, state, manufacturer, model", [
    ("HUawei", p.PRESENT, "Huawei", None), ("EMMERSON 701", p.PRESENT, "Emerson", "701"), ("COM10", p.PRESENT, "Com 10", None),
    ("HUAWEI/ERICSON", p.PRESENT, None, None), ("nil", p.ABSENT, None, None), (None, p.UNKNOWN, None, None),
    ("BUILT IN TOWER", p.UNCLEAR, None, None), ("Acme Power", p.UNCLEAR, None, None),
])
def test_rectifier_values(vocab, value, state, manufacturer, model):
    item = p.parse_rectifier(value, vocab)
    assert (item.state, item.manufacturer, item.model) == (state, manufacturer, model)


@pytest.mark.parametrize("value, state, specs", [
    (2, p.PRESENT, {"bank_count": 2}), ("1 batteries", p.PRESENT, {"bank_count": 1}),
    ("3 LITHIUM ", p.PRESENT, {"bank_count": 3, "chemistry": "Lithium-ion"}),
    ("3*5g Lithium", p.PRESENT, {"bank_count": 3, "chemistry": "Lithium-ion"}),
    ("5G LITHIUM", p.PRESENT, {"chemistry": "Lithium-ion"}),
    (0, p.ABSENT, {}), ("No Batteries", p.ABSENT, {}), ("NIL", p.ABSENT, {}),
    ("CUBE", p.UNCLEAR, {}), ("Battey cube", p.UNCLEAR, {}), ("plenty", p.UNCLEAR, {}), (None, p.UNKNOWN, {}),
])
def test_battery_values(vocab, value, state, specs):
    item = p.parse_battery(value, vocab)
    assert (item.state, item.specs) == (state, specs)


@pytest.mark.parametrize("value, units, codes", [
    ("2*PANASONIC 12000BTU", [("Panasonic", 12000)] * 2, []),
    ("2XLG 12000 btu", [("LG", 12000)] * 2, []),
    ("2*panasonic,national 12000btu", [("Panasonic", 12000), ("National", 12000)], []),
    ("Gree/12000btu", [("Gree", 12000)], []),
    ("LG", [("LG", None)], []),
    ("NATIONAL,PANASONIC,12000BTU", [(None, 12000)], ["aircon_multiple_makes"]),  # no quantity: one entry
    ("2*SAMSUNG 1800BTU", [("Samsung", None)] * 2, ["aircon_capacity_not_recorded"]),
    ("Pa+F292nasonic/12000btu", [(None, 12000)], ["aircon_text_not_mapped"]),
    ("outdoor unit", [], ["aircon_value_not_equipment"]),
    ("something else", [], ["aircon_value_not_recognised"]),
    (None, [], []),
])
def test_aircon_values(vocab, value, units, codes):
    _state, found, findings = p.parse_aircon(value, vocab)
    assert [(u.manufacturer, u.specs.get("cooling_capacity_btu_h")) for u in found] == units
    assert [f.code for f in findings] == codes


def test_aircon_unit_types(vocab):
    assert p.parse_aircon("SPLIT/18000BTU", vocab)[1][0].specs == {"cooling_capacity_btu_h": 18000, "unit_type": "Split"}
    assert p.parse_aircon("VENTILATION FAN", vocab)[1][0].specs == {"unit_type": "Ventilation fan"}


@pytest.mark.parametrize("value, state, manufacturer, specs, faulty", [
    ("AVAILABLE", p.PRESENT, None, {}, False), ("20 KVACummins", p.PRESENT, "Cummins", {"rated_capacity_kva": 20.0}, False),
    ("13 Kva Perkins", p.PRESENT, "Perkins", {"rated_capacity_kva": 13.0}, False), ("20 KVA", p.PRESENT, None, {"rated_capacity_kva": 20.0}, False),
    ("Lister", p.PRESENT, "Lister Petter", {}, False), ("NOT WORKING", p.PRESENT, None, {}, True),
    ("N//A", p.ABSENT, None, {}, False), (None, p.UNKNOWN, None, {}, False), ("maybe", p.UNCLEAR, None, {}, False),
])
def test_generator_values(vocab, value, state, manufacturer, specs, faulty):
    item = p.parse_genset(value, vocab)
    assert (item.state, item.manufacturer, item.specs, item.faulty) == (state, manufacturer, specs, faulty)


@pytest.mark.parametrize("value, installed_on, year, code", [
    (2014, None, 2014, None), ("25-06-2015", dt.date(2015, 6, 25), 2015, None), ("14-7-2015", dt.date(2015, 7, 14), 2015, None),
    ("03-07-2015", None, 2015, "installation_date_ambiguous"),
    (dt.datetime(2016, 3, 1), None, 2016, "installation_date_ambiguous"),
    (dt.datetime(2016, 3, 3), dt.date(2016, 3, 3), 2016, None), (dt.datetime(2016, 3, 25), dt.date(2016, 3, 25), 2016, None),
    ("last year", None, None, "installation_date_not_recognised"), (20145, None, None, "installation_date_not_recognised"),
    (None, None, None, None),
])
def test_installation_dates_are_exact_only_when_unambiguous(value, installed_on, year, code):
    date = p.parse_installation_date(value)
    assert (date.installed_on, date.year, date.finding.code if date.finding else None) == (installed_on, year, code)


def test_meter_numbers_and_module_counts(vocab):
    assert p.parse_meter_number(14085118678, vocab) == ("14085118678", None)
    assert p.parse_meter_number("CCC 731338", vocab)[0] == "CCC 731338"
    assert p.parse_meter_number("NILL", vocab) == (None, None)
    assert p.parse_meter_number("LOCKED", vocab)[1].code == "meter_value_not_a_number"
    assert p.parse_module_count(3, vocab) == (3, None)
    assert p.parse_module_count("BUILT IN", vocab)[1].code == "module_count_not_a_number"
    assert p.technologies(" 2g / 3G/4G/3g ") == ["2G", "3G", "4G"]


# ------------------------------------------------------------------------------------------------ workbook reading

def test_worksheet_rows_keep_their_row_numbers_sections_and_cells(source, profile):
    rows = read_table(open_source(source, FILES[0]), profile["equipment_sheets"][0])
    assert [r.row for r in rows] == [4, 7, 8, 9, 10, 11, 12, 13, 14, 15]  # blank, section and header rows skipped
    assert (rows[0].section, rows[1].section) == ("NORTH REGION", "SOUTH REGION")
    assert rows[0].values["rectifier"] == "HUAWEI" and rows[0].values["modules"] == 2
    assert rows[1].values["aircon"] is None
    assert rows[0].pick("rectifier", "modules") == {"Rectifier": "HUAWEI", "Modules": 2}
    assert (rows[0].file, rows[0].sheet) == (FILES[0], "Equipment A")


def test_site_ids_are_read_as_written(source, profile):
    rows = read_table(open_source(source, FILES[0]), profile["site_list"])
    assert len(rows) == len(SITES)
    assert [p.text_of(r.get("site_id")) for r in rows[:2]] == ["1001", "0456"]


def test_missing_workbook_worksheet_or_column_stops_the_import(source, profile, session, tmp_path):
    with pytest.raises(InventoryImportError, match="was not found"):
        run_import(session, tmp_path / "empty", profile)
    with pytest.raises(InventoryImportError, match="was not found"):
        open_source(source, "../outside.xlsx")
    wrong = copy.deepcopy(profile)
    wrong["site_list"]["sheet"] = "No Such Sheet"
    with pytest.raises(InventoryImportError, match="Worksheet 'No Such Sheet'"):
        run_import(session, source, wrong)
    wrong = copy.deepcopy(profile)
    wrong["site_list"]["columns"]["site_id"] = "Site Code"
    with pytest.raises(InventoryImportError, match="no column 'Site Code'"):
        run_import(session, source, wrong)
    session.rollback()
    assert _count(session, Site) == 0


def test_import_needs_the_reference_data(session, source, profile):
    session.execute(Asset.__table__.delete())
    from app.inventory.models import EquipmentType
    session.delete(session.scalars(select(EquipmentType).where(EquipmentType.code == "solar_power_system")).one())
    session.flush()
    with pytest.raises(InventoryImportError, match="app.inventory.seed"):
        run_import(session, source, profile)


# ------------------------------------------------------------------------------------------------------------ sites

def test_sites_are_loaded_with_their_site_id_as_written(session, imported):
    codes = set(session.scalars(select(Site.site_code)))
    assert codes == {"1001", "0456", "1003", "1010", "1011", "1012", "1013", "1014", "1015"}
    assert imported.counts["sites"] == {"created": 9, "held": 6}
    bravo = _site(session, "0456")
    assert (bravo.site_key, bravo.name, bravo.locality, bravo.region.name) == ("456", "Bravo Ridge", "Northtown", "North")
    assert bravo.operator.code == "TESTCO"
    assert bravo.status.value == "unknown" and bravo.address is None and bravo.t_number is None


def test_site_technologies_serials_and_antenna_counts(session, imported):
    alpha = _site(session, "1001")
    assert alpha.technology_codes == ["2G", "3G", "4G"]
    assert alpha.external_ids["network_db_serial"] == "1" and alpha.external_ids["antenna_db_serial"] == "1"
    assert alpha.antenna_count == 9
    assert _count(session, SiteTechnology) == 3 + 1 + 1 + 2 + 5
    # An antenna count is a site figure: it creates no antenna assets.
    assert not [a for a in session.scalars(select(Asset)) if a.equipment_type.code == "sector_antenna"]


def test_site_rows_keep_their_source_reference_and_values(session, imported):
    bravo = _site(session, "0456")
    assert (bravo.source_file, bravo.source_sheet, bravo.source_row) == (FILES[0], "Sites", 3)
    assert bravo.source_values["Site Name"] == "Bravo Ridge " and bravo.source_values["Site ID"] == "0456"


def test_site_without_an_id_is_held_not_discarded(session, imported):
    issue, = _issues(session, "site_id_missing")
    assert (issue.subject, issue.source_sheet, issue.source_row, issue.category) == ("Delta Yard", "Sites", 5, "site_reconciliation")
    assert issue.severity is IssueSeverity.REVIEW and issue.status is IssueStatus.OPEN
    assert issue.details["source_values"]["Location"] == "Southville"
    assert session.scalar(select(Site).where(Site.name == "Delta Yard")) is None


def test_duplicate_site_ids_are_never_merged(session, imported):
    first, second = _issues(session, "site_id_duplicate")
    assert (first.subject, second.subject) == ("Echo Mast", "Echo Mast Annex")
    assert first.details["other_rows"][0]["name"] == "Echo Mast Annex"
    assert session.scalar(select(Site).where(Site.site_key == "2000")) is None


def test_site_ids_that_collide_once_leading_zeros_are_ignored_are_held(session, imported):
    first, second = _issues(session, "site_id_normalisation_collision")
    assert {first.details["site_id"], second.details["site_id"]} == {"0123", "123"}
    assert session.scalar(select(Site).where(Site.site_key == "123")) is None


def test_site_missing_from_the_site_id_list_is_held_with_its_near_duplicate(session, imported):
    issue, = _issues(session, "site_not_in_site_id_list")
    assert (issue.subject, issue.source_file) == ("Hotel-Plaza", FILES[1])
    assert issue.details["similar_names_in_site_list"][0]["name"] == "Hotel Plaza"
    assert issue.details["also_in"] == [f"{FILES[2]} / Sites row 16"]
    assert _site(session, "1011").name == "Hotel Plaza"  # the listed site is loaded; the two are not merged


def test_region_is_loaded_as_written_and_a_likely_misspelling_is_reported(session, imported):
    assert {r.name for r in session.scalars(select(Region))} == {"North", "South", "Northh"}
    issue, = _issues(session, "region_possible_misspelling")
    assert issue.details["similar_regions"] == ["North"] and issue.site.site_code == "1010"


def test_reference_workbook_differences_are_reported(session, source, profile):
    book = openpyxl.load_workbook(source / FILES[1])
    book["Sites"]["C2"] = "Elsewhere"
    book.save(source / FILES[1])
    run_import(session, source, profile)
    issue, = _issues(session, "site_reference_differs")
    assert "locality" in issue.message and _site(session, "1001").locality == "Northtown"


# ------------------------------------------------------------------------------------------------------ coordinates

def test_exchanged_coordinates_are_corrected_and_the_source_values_kept(session, imported):
    alpha = _site(session, "1001")
    assert (alpha.source_latitude, alpha.source_longitude) == (25.5, -24.5)
    assert (alpha.latitude, alpha.longitude, alpha.coordinate_status) == (-24.5, 25.5, CoordinateStatus.CORRECTED)
    issue = next(i for i in _issues(session, "coordinates_exchanged") if i.site_id == alpha.id)
    assert issue.category == "gps" and issue.severity is IssueSeverity.NOTICE
    assert issue.details["used"] == {"latitude": -24.5, "longitude": 25.5}
    assert len(_issues(session, "coordinates_exchanged")) == imported.counts["coordinates"]["corrected"] == 7


def test_plausible_coordinates_are_used_as_supplied(session, imported):
    bravo = _site(session, "0456")
    assert (bravo.latitude, bravo.longitude, bravo.coordinate_status) == (-22.0, 27.0, CoordinateStatus.ORIGINAL)
    assert (bravo.source_latitude, bravo.source_longitude) == (-22.0, 27.0)


def test_unverifiable_coordinates_are_not_used(session, imported):
    charlie = _site(session, "1003")
    assert (charlie.latitude, charlie.longitude, charlie.coordinate_status) == (None, None, CoordinateStatus.NEEDS_CONFIRMATION)
    assert (charlie.source_latitude, charlie.source_longitude) == (95.0, 200.0)
    issue, = _issues(session, "coordinates_unconfirmed")
    assert issue.severity is IssueSeverity.REVIEW and issue.site_id == charlie.id


# -------------------------------------------------------------------------------------------------------- equipment

def test_equipment_is_linked_by_exact_normalised_name_only(session, imported):
    assert set(_assets(session, "1001")) == {"TOWER-1", "RECT-1", "BATT-1", "BTS-1", "HVAC-1", "HVAC-2", "GEN-1", "SOLAR-1"}
    assert set(_assets(session, "0456")) == {"BTS-1"}  # "bravo-ridge" equals "Bravo Ridge"
    close, = _issues(session, "equipment_site_close_match")
    assert (close.subject, close.source_row) == ("Charly Park", 8)
    assert close.details["candidates"] == [{"name": "Charlie Park", "site_id": "1003", "held": False}]
    assert _assets(session, "1003") == {}
    unmatched, = _issues(session, "equipment_site_unmatched")
    assert unmatched.subject == "Zulu Nowhere" and unmatched.details["candidates"] == []
    assert unmatched.details["source_values"]["Rectifier"] == "HUAWEI"


def test_equipment_of_a_held_site_is_held(session, imported):
    held = _issues(session, "equipment_site_held")
    assert [i.subject for i in held] == ["Delta Yard", "Hotel Plaza"]
    assert _assets(session, "1011") == {}  # "Hotel Plaza" could also be the held "Hotel-Plaza"


def test_repeated_equipment_rows_load_once_and_conflicting_rows_are_held(session, imported):
    same, = _issues(session, "duplicate_rows_identical")
    assert (same.subject, same.source_row, same.severity) == ("Golf Tower", 12, IssueSeverity.NOTICE)
    assert _assets(session, "1010")["RECT-1"].source_row == 11
    conflicts = _issues(session, "duplicate_rows_conflict")
    assert [c.source_row for c in conflicts] == [13, 14] and "Batteries" in conflicts[0].message
    assert _assets(session, "1012") == {}


def test_assets_carry_category_values_and_source(session, imported):
    assets = _assets(session, "1001")
    assert {code: a.category.code for code, a in assets.items()} == {
        "TOWER-1": "passive", "BTS-1": "active", "RECT-1": "power_environmental", "BATT-1": "power_environmental",
        "HVAC-1": "power_environmental", "HVAC-2": "power_environmental", "GEN-1": "power_environmental",
        "SOLAR-1": "power_environmental",
    }
    rectifier = assets["RECT-1"]
    assert (rectifier.manufacturer, rectifier.specs) == ("Huawei", {"module_count": 2})
    assert (rectifier.source_file, rectifier.source_sheet, rectifier.source_row) == (FILES[0], "Equipment A", 4)
    assert rectifier.source_values == {"Equipment A row 4": {"Rectifier": "HUAWEI", "Modules": 2}}
    assert assets["TOWER-1"].specs == {"owner": "TowerCo"} and assets["BATT-1"].specs == {"bank_count": 2}
    assert [(assets[c].manufacturer, assets[c].specs) for c in ("HVAC-1", "HVAC-2")] == [("York", {"cooling_capacity_btu_h": 18000})] * 2
    site = _site(session, "1001")
    assert site.site_type == "Shelter" and site.external_ids["utility_meter_number"] == "12345"
    assert site.attributes == {"maintenance_zone": "Zone A", "region_section": "NORTH REGION", "power_source": "GRID",
                               "equipment_source": f"{FILES[0]} / Equipment A row 4"}


def test_nothing_is_invented_for_fields_the_source_does_not_state(session, imported):
    for asset in session.scalars(select(Asset)):
        assert asset.serial_number is None and asset.notes is None and asset.condition.value == "unknown"
    assets = _assets(session, "1001")
    assert assets["BATT-1"].manufacturer is None and assets["SOLAR-1"].specs == {} and assets["BTS-1"].model is None
    assert assets["GEN-1"].status is AssetStatus.UNKNOWN and "rated_capacity_kva" not in assets["GEN-1"].specs
    kilo = _assets(session, "1014")
    assert kilo["RECT-1"].manufacturer is None  # two makes named: none is chosen
    assert [i.source_row for i in _issues(session, "rectifier_multiple_makes")] == [3]
    assert not any(code.startswith("HVAC") for code in kilo)  # "outdoor unit" is not an air conditioner
    golf = _assets(session, "1010")
    assert "BATT-1" not in golf and [i.subject for i in _issues(session, "battery_value_unclear")] == ["Golf Tower"]
    assert (golf["HVAC-1"].manufacturer, golf["HVAC-1"].specs, "HVAC-2" in golf) == (None, {"cooling_capacity_btu_h": 12000}, False)
    assert (golf["RECT-1"].manufacturer, golf["RECT-1"].model) == ("Emerson", "701")


def test_blank_equipment_cells_do_not_mean_the_equipment_is_absent(session, imported):
    lima = _site(session, "1015")
    assert set(_assets(session, "1015")) == {"GEN-1"}
    assert "reported_absent" not in lima.attributes
    bravo = _site(session, "0456")
    assert bravo.attributes["reported_absent"] == ["battery_bank", "diesel_generator", "rectifier"]
    assert bravo.structure_type == "Roof top" and bravo.site_type == "Outdoor"
    assert "utility_meter_number" not in (bravo.external_ids or {})
    assert [i.subject for i in _issues(session, "meter_value_not_a_number")] == ["bravo-ridge"]


def test_generators_combine_the_equipment_row_and_the_installation_sheet(session, imported):
    alpha = _assets(session, "1001")["GEN-1"]
    assert (alpha.manufacturer, alpha.installed_on, alpha.specs) == ("Perkins", None, {"installation_year": 2014})
    assert alpha.source_values == {"Equipment A row 4": {"Generator": "AVAILABLE"},
                                   "Generators row 2": {"Installation Date": 2014, "Make": "Perkins"}}
    kilo = _assets(session, "1014")["GEN-1"]
    assert (kilo.manufacturer, kilo.installed_on) == (None, dt.date(2015, 6, 25))  # the two sheets name different makes
    assert kilo.specs == {"rated_capacity_kva": 20.0, "installation_year": 2015}
    assert [i.subject for i in _issues(session, "generator_make_conflict")] == ["Kilo Station"]
    juliet = _assets(session, "1013")["GEN-1"]
    assert (juliet.status, juliet.installed_on, juliet.specs) == (AssetStatus.FAULTY, None, {"installation_year": 2016})
    assert juliet.source_values["Generators row 4"]["Installation Date"] == "2016-03-01T00:00:00"
    assert [i.subject for i in _issues(session, "installation_date_ambiguous")] == ["Juliet Works"]
    lima = _assets(session, "1015")["GEN-1"]
    assert (lima.manufacturer, lima.source_sheet, lima.source_row) == ("Lister Petter", "Generators", 5)
    assert "GEN-1" not in _assets(session, "0456")
    assert [i.subject for i in _issues(session, "generator_presence_conflict")] == ["Bravo Ridge"]


def test_total_asset_count(session, imported):
    assert _count(session, Asset) == 25 == sum(imported.counts["assets_created_by_type"].values())
    assert imported.counts["assets"] == {"created": 25}


# ----------------------------------------------------------------------------------------- history and repeat runs

def test_import_history_records_files_and_counts(session, source, imported):
    assert imported.status is ImportStatus.COMPLETED and imported.finished_at is not None
    assert imported.profile == "example_inventory" and imported.operator.code == "TESTCO"
    assert {f["file"]: f["sha256"] for f in imported.source_files} == _checksums(source)
    assert imported.counts["source_rows"][f"{FILES[0]} / Equipment A"] == 10
    assert imported.counts["issues"]["new"] == _count(session, ImportIssue)


def test_the_same_files_are_not_imported_twice(session, source, profile, imported):
    with pytest.raises(RepeatImportError, match=f"import batch {imported.id}"):
        run_import(session, source, profile)
    session.rollback()
    assert _count(session, ImportBatch) == 1


def test_a_forced_repeat_changes_nothing_and_creates_no_duplicates(session, source, profile, imported):
    before = {m.__name__: _count(session, m) for m in (Operator, Region, Site, SiteTechnology, Asset, ImportIssue)}
    updated = {s.id: s.updated_at for s in session.scalars(select(Site))}
    again = run_import(session, source, profile, force=True)
    session.commit()
    assert {m.__name__: _count(session, m) for m in (Operator, Region, Site, SiteTechnology, Asset, ImportIssue)} == before
    assert again.counts["sites"] == {"unchanged": 9, "held": 6} and again.counts["assets"] == {"unchanged": 25}
    assert "new" not in again.counts["issues"]
    assert {s.id: s.updated_at for s in session.scalars(select(Site))} == updated
    assert _count(session, ImportBatch) == 2
    assert all(i.batch_id == imported.id and i.last_batch_id == again.id for i in session.scalars(select(ImportIssue)))


def test_a_changed_workbook_updates_records_in_place(session, tmp_path, source, profile, imported):
    sites = copy.deepcopy(SITES)
    sites[0][2], sites[0][6] = None, "2G/3G/4G/5G"  # locality now blank; a technology added
    sites[3][0] = 1004  # Delta Yard now has a Site ID
    zone_b = copy.deepcopy(ZONE_B)
    zone_b[1][2], zone_b[1][5] = 4, None  # module count changed; air conditioning now blank
    _workbooks(source, sites=sites, zone_b=zone_b)
    batch = run_import(session, source, profile)
    session.commit()
    alpha = _site(session, "1001")
    assert alpha.locality == "Northtown"  # a blank source value does not erase a stored value
    assert alpha.technology_codes == ["2G", "3G", "4G", "5G"]
    juliet = _assets(session, "1013")
    assert juliet["RECT-1"].specs["module_count"] == 4 and juliet["HVAC-1"].manufacturer == "Gree"
    assert batch.counts["sites"]["created"] == 1 and _site(session, "1004").name == "Delta Yard"
    assert set(_assets(session, "1004")) == {"TOWER-1", "RECT-1", "BATT-1", "BTS-1"}  # its equipment row now links
    closed, = _issues(session, "site_id_missing")
    assert closed.status is IssueStatus.RESOLVED and f"batch {batch.id}" in closed.resolution
    stale, = _issues(session, "asset_not_in_source")
    assert stale.details["asset_code"] == "HVAC-1" and stale.site.site_code == "1013"
    assert _count(session, Asset) == 25 + 4


def test_a_decision_on_an_issue_survives_a_repeat_import(session, source, profile, imported):
    issue, = _issues(session, "equipment_site_unmatched")
    issue.status, issue.resolution = IssueStatus.IGNORED, "Not one of ours."
    session.commit()
    again = run_import(session, source, profile, force=True)
    session.commit()
    session.refresh(issue)
    assert (issue.status, issue.resolution, issue.last_batch_id) == (IssueStatus.IGNORED, "Not one of ours.", again.id)


def test_verified_records_are_not_overwritten(session, source, profile, imported):
    alpha = _site(session, "1001")
    alpha.name, alpha.latitude, alpha.longitude, alpha.antenna_count = "Alpha Hill (surveyed)", -24.5001, 25.5001, 12
    alpha.is_verified, alpha.verified_at = True, dt.datetime.now(dt.timezone.utc)
    rectifier = _assets(session, "1001")["RECT-1"]
    rectifier.manufacturer, rectifier.serial_number, rectifier.is_verified = "Vertiv", "SN-1", True
    rectifier.specs["module_count"] = 4
    unverified = _assets(session, "1001")["BTS-1"]
    unverified.manufacturer = "Ericsson"
    session.commit()

    run_import(session, source, profile, force=True)
    session.commit()
    session.expire_all()
    alpha = _site(session, "1001")
    assert (alpha.name, alpha.latitude, alpha.longitude, alpha.antenna_count) == ("Alpha Hill (surveyed)", -24.5001, 25.5001, 12)
    assert (alpha.source_latitude, alpha.source_longitude) == (25.5, -24.5)
    assets = _assets(session, "1001")
    assert (assets["RECT-1"].manufacturer, assets["RECT-1"].serial_number, assets["RECT-1"].specs) == ("Vertiv", "SN-1", {"module_count": 4})
    assert assets["BTS-1"].manufacturer == "Huawei"  # not verified: brought back in line with the source
    kept = {i.message.split("'")[1] for i in _issues(session, "verified_value_kept")}
    assert kept == {"name", "coordinates", "antenna_count", "manufacturer", "specs.module_count"}


def test_verified_records_still_receive_values_they_lack(session, source, profile, imported):
    alpha = _site(session, "1001")
    alpha.locality, alpha.is_verified = None, True
    session.commit()
    run_import(session, source, profile, force=True)
    assert _site(session, "1001").locality == "Northtown"


def test_source_workbooks_are_not_modified(session, source, profile):
    before = _checksums(source)
    stamps = {f.name: f.stat().st_mtime_ns for f in source.iterdir()}
    run_import(session, source, profile)
    assert _checksums(source) == before
    assert {f.name: f.stat().st_mtime_ns for f in source.iterdir()} == stamps
    assert sorted(f.name for f in source.iterdir()) == sorted(FILES)


def test_a_failed_import_is_recorded_without_source_content(session, profile):
    batch = record_failure(session, profile, KeyError("Secret Site Name"))
    assert (batch.status, batch.message) == (ImportStatus.FAILED, "KeyError")
    assert record_failure(session, profile, InventoryImportError("Worksheet 'X' was not found.")).message.startswith("Worksheet")


# ---------------------------------------------------------------------------------------------- reports and command

def test_reports_are_written_for_review(session, source, imported, tmp_path):
    folder = write_reports(session, imported, tmp_path / "reports")
    assert {f.name for f in folder.iterdir()} == {"import_summary.md", "import_summary.json", "site_reconciliation.csv",
                                                  "data_quality_exceptions.csv", "gps_validation.csv"}
    reconciliation = (folder / "site_reconciliation.csv").read_text(encoding="utf-8-sig")
    assert "Delta Yard" in reconciliation and "Zulu Nowhere" in reconciliation and "duplicate_rows_conflict" in reconciliation
    gps = (folder / "gps_validation.csv").read_text(encoding="utf-8-sig").splitlines()
    assert len(gps) == 1 + 9 and any(line.endswith("corrected") for line in gps)
    assert "coordinates_exchanged" in (folder / "data_quality_exceptions.csv").read_text(encoding="utf-8-sig")
    summary = (folder / "import_summary.md").read_text(encoding="utf-8")
    assert "Alpha Hill" not in summary  # the summary holds counts and checksums only
    totals = database_counts(session, imported.operator_id)
    assert (totals["sites"], totals["assets"], totals["site_technologies"], totals["import_batches"]) == (9, 25, 12, 1)
    assert totals["assets_by_category"] == {"Active Infrastructure": 5, "Passive Infrastructure": 2,
                                            "Power & Environmental Infrastructure": 18}
    assert totals["open_issues"] == _count(session, ImportIssue)
    assert sum(totals["open_issues_by_severity"].values()) == totals["open_issues"]


@pytest.fixture
def configured(db_path, monkeypatch):
    monkeypatch.setenv("KNOT_DATABASE_URL", f"sqlite:///{db_path.as_posix()}")
    monkeypatch.setattr("app.inventory.importer.__main__.load_profile", lambda path=None: _test_profile())
    get_settings.cache_clear()
    db.reset_engine()
    yield
    db.reset_engine()
    get_settings.cache_clear()


def _test_profile() -> dict:
    data = copy.deepcopy(load_profile())
    data["operator"] = {"code": "TESTCO", "name": "Test Operator"}
    return data


def test_command_trial_run_saves_nothing(configured, session, source, tmp_path, capsys):
    assert import_command(["--source-dir", str(source), "--report-dir", str(tmp_path / "out"), "--dry-run"]) == 0
    assert (_count(session, Site), _count(session, Asset), _count(session, ImportBatch), _count(session, Operator)) == (0, 0, 0, 0)
    out = capsys.readouterr().out
    assert "nothing was saved" in out and "sites: 9" in out and "Alpha" not in out
    folder, = (tmp_path / "out").iterdir()
    assert folder.name.startswith("trial_") and (folder / "site_reconciliation.csv").is_file()


def test_command_imports_then_refuses_a_repeat_and_records_failures(configured, session, source, tmp_path, capsys):
    args = ["--source-dir", str(source), "--report-dir", str(tmp_path / "out")]
    assert import_command(args) == 0
    assert (_count(session, Site), _count(session, Asset), _count(session, ImportBatch)) == (9, 25, 1)
    assert import_command(args) == 3 and "already imported" in capsys.readouterr().out
    assert import_command([*args, "--force"]) == 0
    session.expire_all()
    assert (_count(session, Site), _count(session, Asset), _count(session, ImportBatch)) == (9, 25, 2)
    assert import_command(["--source-dir", str(tmp_path / "missing"), "--report-dir", str(tmp_path / "out")]) == 1
    session.expire_all()
    failed = session.scalars(select(ImportBatch).where(ImportBatch.status == ImportStatus.FAILED)).one()
    assert "was not found" in failed.message


def test_command_needs_a_migrated_database(tmp_path, monkeypatch, source, capsys):
    monkeypatch.setenv("KNOT_DATABASE_URL", f"sqlite:///{(tmp_path / 'new.db').as_posix()}")
    get_settings.cache_clear()
    db.reset_engine()
    try:
        assert import_command(["--source-dir", str(source)]) == 2
        assert "alembic upgrade head" in capsys.readouterr().err
    finally:
        db.reset_engine()
        get_settings.cache_clear()


def test_starting_the_application_does_not_import_anything():
    code = "import sys, app.main; print('app.inventory.importer' in sys.modules)"
    result = subprocess.run([sys.executable, "-c", code], cwd=BACKEND_DIR, capture_output=True, text=True, check=True)
    assert result.stdout.strip() == "False"


def test_import_profile_holds_no_site_or_equipment_records():
    profile = load_profile()
    assert set(profile) == {"_comment", "profile", "version", "operator", "country", "site_list", "site_references",
                            "equipment_sheets", "generator_sheet", "sheets_not_imported", "vocabulary"}
    assert all(isinstance(v, (list, dict)) for v in profile["vocabulary"].values())


def test_tests_and_defaults_use_the_generic_profile_and_operator_profiles_stay_out_of_git():
    from app.inventory.importer.workbooks import DEFAULT_PROFILE

    assert DEFAULT_PROFILE.name == "example_inventory.json"
    text = DEFAULT_PROFILE.read_text(encoding="utf-8").lower()
    assert load_profile()["operator"]["code"] == "EXAMPLE" and '"name": "example operator"' in text
    ignore = (BACKEND_DIR.parent / ".gitignore").read_text(encoding="utf-8")
    assert "backend/config/import/*.json" in ignore and "!backend/config/import/example_inventory.json" in ignore
