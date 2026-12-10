"""Network inventory data model: relationships, constraints, technical specifications, migration and seed."""
from __future__ import annotations

import datetime as dt
import shutil
from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import delete, insert, inspect, select, text, update
from sqlalchemy.exc import IntegrityError, StatementError
from sqlalchemy.orm import Session

from app.config import BACKEND_DIR
from app.db import Base, create_db_engine
from app.inventory.models import (
    Asset, AssetCondition, AssetStatus, AssetTechnology, EquipmentType, EquipmentTypeAttribute,
    InfrastructureCategory, Operator, Region, Site, SiteStatus, SiteTechnology, site_key,
)
from app.inventory.seed import load_reference, seed_reference_data
from app.inventory.specs import AttributeType, SpecValidationError, missing_required, validate_specs
from app.services import gis

INVENTORY_TABLES = {
    "operators", "regions", "sites", "site_technologies", "infrastructure_categories", "equipment_types",
    "equipment_type_attributes", "assets", "asset_technologies", "import_batches", "import_issues",
}
# The whole schema at head: the inventory tables, the maintenance tables added by migration 0004 and the workflow
# tables added by migration 0005.
ALL_TABLES = INVENTORY_TABLES | {
    "maintenance_technicians", "maintenance_managers", "checklist_templates", "checklist_items", "maintenance_policies",
    "maintenance_frequency_references", "maintenance_schedules", "work_orders", "inspection_runs", "inspection_results",
    "defects", "corrective_actions", "evidence_records", "manager_approvals", "maintenance_reports",
    "manual_maintenance_entries",
    "app_users", "audit_events", "work_order_assignments", "evidence_files", "asset_match_candidates",
}


def _alembic(url: str) -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.attributes["configure_logging"] = False
    cfg.set_main_option("sqlalchemy.url", url)
    return cfg


def _url(path: Path) -> str:
    return f"sqlite:///{path.as_posix()}"


@pytest.fixture(scope="module")
def migrated_template(tmp_path_factory) -> Path:
    """A database built by the migrations (never create_all) with the reference data loaded; copied for each test."""
    path = tmp_path_factory.mktemp("inventory") / "template.db"
    command.upgrade(_alembic(_url(path)), "head")
    engine = create_db_engine(_url(path))
    with Session(engine) as s:
        seed_reference_data(s)
        s.commit()
    engine.dispose()
    return path


@pytest.fixture
def session(migrated_template, tmp_path):
    path = tmp_path / "inventory.db"
    shutil.copy(migrated_template, path)
    engine = create_db_engine(_url(path))
    with Session(engine) as s:
        yield s
    engine.dispose()


def _operator(s: Session, code: str = "OPA", name: str = "Operator A") -> Operator:
    op = Operator(code=code, name=name)
    s.add(op)
    s.flush()
    return op


def _site(s: Session, operator: Operator, code: str = "1001", **fields) -> Site:
    site = Site(operator=operator, site_code=code, **fields)
    s.add(site)
    s.flush()
    return site


def _kind(s: Session, code: str) -> EquipmentType:
    return s.scalars(select(EquipmentType).where(EquipmentType.code == code)).one()


def _asset(s: Session, site: Site, kind: str, code: str, **fields) -> Asset:
    asset = Asset(site=site, equipment_type=_kind(s, kind), asset_code=code, **fields)
    s.add(asset)
    s.flush()
    return asset


# ------------------------------------------------------------------------------------------- operators and regions

def test_operator_creation(session):
    op = _operator(session, code=" opa ", name="Operator A")
    session.commit()
    stored = session.scalars(select(Operator)).one()
    assert (stored.id, stored.code, stored.name) == (op.id, "OPA", "Operator A")
    assert stored.created_at is not None and stored.updated_at is not None


def test_operator_code_is_unique_and_required(session):
    _operator(session, code="OPA")
    with pytest.raises(ValueError):
        Operator(code="  ", name="Blank")
    session.add(Operator(code="opa", name="Duplicate"))
    with pytest.raises(IntegrityError):
        session.flush()


def test_region_belongs_to_an_operator(session):
    op = _operator(session)
    session.add_all([Region(operator=op, name="North"), Region(operator=op, name="South")])
    session.flush()
    assert [r.name for r in op.regions] == ["North", "South"]
    assert op.regions[0].operator is op


def test_region_name_is_unique_within_an_operator_only(session):
    a, b = _operator(session, "OPA"), _operator(session, "OPB", "Operator B")
    session.add_all([Region(operator=a, name="North"), Region(operator=b, name="North")])
    session.flush()
    session.add(Region(operator=a, name="North"))
    with pytest.raises(IntegrityError):
        session.flush()


# ----------------------------------------------------------------------------------------------------------- sites

def test_site_belongs_to_an_operator_and_optionally_a_region(session):
    op = _operator(session)
    north = Region(operator=op, name="North")
    site = _site(session, op, "1001", region=north, name="Hilltop")
    other = _site(session, op, "1002")
    assert site.operator is op and site in op.sites
    assert site.region is north and north.sites == [site]
    assert other.region is None


def test_site_id_is_unique_within_an_operator(session):
    op = _operator(session)
    _site(session, op, "1001")
    session.add(Site(operator=op, site_code="1001"))
    with pytest.raises(IntegrityError):
        session.flush()


@pytest.mark.parametrize("first, second", [("0123", "123"), ("x100", "X100"), ("AB 12", "AB12")])
def test_site_ids_that_differ_only_in_spelling_are_the_same_site(session, first, second):
    op = _operator(session)
    _site(session, op, first)
    session.add(Site(operator=op, site_code=second))
    with pytest.raises(IntegrityError):
        session.flush()


def test_same_site_id_is_allowed_for_different_operators(session):
    a, b = _operator(session, "OPA"), _operator(session, "OPB", "Operator B")
    _site(session, a, "1001")
    _site(session, b, "1001")
    assert session.scalars(select(Site).where(Site.site_key == "1001")).all().__len__() == 2


@pytest.mark.parametrize("code", ["0123", "123", "X100323", " t 4321 ", "000", "ab-12/E"])
def test_site_key_matches_the_master_data_site_key(code):
    assert Site(site_code=code).site_key == site_key(code) == gis.site_key(code)


def test_site_id_is_kept_as_written_and_cannot_be_blank(session):
    site = _site(session, _operator(session), " 0123 ")
    assert (site.site_code, site.site_key) == ("0123", "123")
    with pytest.raises(ValueError):
        Site(site_code="   ")


def test_site_region_must_belong_to_the_same_operator(session):
    a, b = _operator(session, "OPA"), _operator(session, "OPB", "Operator B")
    region_b = Region(operator=b, name="North")
    session.add(region_b)
    session.flush()
    session.add(Site(operator=a, site_code="1001", region_id=region_b.id))
    with pytest.raises(IntegrityError):
        session.flush()


def test_site_optional_fields_stay_null_and_status_defaults_to_unknown(session):
    op = _operator(session)
    first, second = _site(session, op, "1001"), _site(session, op, "1002")
    session.commit()
    session.expire_all()
    for site in (first, second):  # several sites without a T-number: optional identifiers are never forced
        for field in ("region_id", "name", "site_type", "structure_type", "latitude", "longitude", "address",
                      "locality", "t_number", "external_ids", "source_file", "source_sheet", "source_row"):
            assert getattr(site, field) is None, field
        assert site.status is SiteStatus.UNKNOWN
        assert site.technologies == [] and site.assets == []


def test_site_details_and_source_reference_are_stored(session):
    site = _site(
        session, _operator(session), "1001", name="Hilltop", site_type="Greenfield", structure_type="Lattice tower",
        latitude=-24.6282, longitude=25.9231, address="Plot 1, Main Road", locality="Sampletown",
        status=SiteStatus.ACTIVE, t_number="T1001", external_ids={"account_number": "ACC-77"},
        source_file="sites.xlsx", source_sheet="Sites", source_row=12,
    )
    session.commit()
    session.expire_all()
    assert (site.latitude, site.longitude, site.status) == (-24.6282, 25.9231, SiteStatus.ACTIVE)
    assert site.external_ids == {"account_number": "ACC-77"} and site.t_number == "T1001"
    assert (site.source_file, site.source_sheet, site.source_row) == ("sites.xlsx", "Sites", 12)


@pytest.mark.parametrize("coords", [
    {"latitude": -24.6}, {"longitude": 25.9}, {"latitude": 95.0, "longitude": 25.9}, {"latitude": -24.6, "longitude": 181.0},
])
def test_site_coordinates_must_be_a_valid_pair(session, coords):
    session.add(Site(operator=_operator(session), site_code="1001", **coords))
    with pytest.raises(IntegrityError):
        session.flush()


def test_site_status_must_be_a_known_value(session):
    op = _operator(session)
    session.add(Site(operator=op, site_code="1001", status="demolished"))
    with pytest.raises((StatementError, LookupError)):
        session.flush()
    session.rollback()
    op = _operator(session)
    with pytest.raises(IntegrityError):  # the database itself also refuses it
        session.execute(text("INSERT INTO sites (operator_id, site_code, site_key, status) VALUES (:o, '1', '1', 'demolished')"),
                        {"o": op.id})


def test_site_updated_at_changes_on_update(session):
    site = _site(session, _operator(session), "1001")
    session.execute(update(Site).where(Site.id == site.id).values(updated_at=dt.datetime(2020, 1, 1)))
    session.commit()
    site.name = "Renamed"
    session.commit()
    session.refresh(site)
    assert site.updated_at.year > 2020


# ---------------------------------------------------------------------------------------------------- technologies

def test_site_supports_multiple_technologies(session):
    site = _site(session, _operator(session), "1001")
    site.technologies = [SiteTechnology(technology=t) for t in ("4g", " 2G", "5 G", "3G")]
    session.commit()
    session.expire_all()
    assert site.technology_codes == ["2G", "3G", "4G", "5G"]


def test_site_technology_is_recorded_once_per_site(session):
    op = _operator(session)
    one, two = _site(session, op, "1001"), _site(session, op, "1002")
    one.technologies.append(SiteTechnology(technology="4G"))
    two.technologies.append(SiteTechnology(technology="4G"))
    session.flush()
    one.technologies.append(SiteTechnology(technology="4g"))
    with pytest.raises(IntegrityError):
        session.flush()


def test_deleting_a_site_removes_its_technologies(session):
    site = _site(session, _operator(session), "1001")
    site.technologies = [SiteTechnology(technology="2G"), SiteTechnology(technology="4G")]
    session.commit()
    session.execute(delete(Site).where(Site.id == site.id))  # database-level cascade
    assert session.scalar(text("SELECT COUNT(*) FROM site_technologies")) == 0


# -------------------------------------------------------------------------------- categories and equipment types

def test_the_three_infrastructure_categories_exist(session):
    categories = session.scalars(select(InfrastructureCategory).order_by(InfrastructureCategory.sort_order)).all()
    assert [(c.code, c.name) for c in categories] == [
        ("active", "Active Infrastructure"),
        ("passive", "Passive Infrastructure"),
        ("power_environmental", "Power & Environmental Infrastructure"),
    ]


def test_equipment_types_belong_to_a_category(session):
    by_category = {c.code: {t.code for t in c.equipment_types} for c in session.scalars(select(InfrastructureCategory))}
    assert by_category == {
        "active": {"bts_bbu", "rru_rrh", "sector_antenna", "microwave_dish", "microwave_odu", "router_switch"},
        "passive": {"tower", "earthing_system"},
        "power_environmental": {"battery_bank", "rectifier", "diesel_generator", "hvac", "solar_power_system"},
    }
    assert _kind(session, "tower").category.code == "passive"


def test_equipment_type_can_be_added_as_data(session):
    category = session.scalars(select(InfrastructureCategory).where(InfrastructureCategory.code == "power_environmental")).one()
    solar = EquipmentType(code="solar_panel", name="Solar Panel", category=category, attributes=[
        EquipmentTypeAttribute(key="rated_power_w", label="Rated power", data_type=AttributeType.NUMBER, unit="W", min_value=0),
    ])
    session.add(solar)
    session.flush()
    asset = _asset(session, _site(session, _operator(session)), "solar_panel", "PV-01", specs={"rated_power_w": "450"})
    assert asset.specs == {"rated_power_w": 450.0} and asset.category is category


def test_equipment_type_code_and_attribute_key_are_unique(session):
    antenna = _kind(session, "sector_antenna")
    session.add(EquipmentType(code="sector_antenna", name="Another antenna", category=antenna.category))
    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()
    antenna = _kind(session, "sector_antenna")
    antenna.attributes.append(EquipmentTypeAttribute(key="gain_dbi", label="Gain again", data_type=AttributeType.NUMBER))
    with pytest.raises(IntegrityError):
        session.flush()


# ---------------------------------------------------------------------------------------------------------- assets

def test_site_has_multiple_assets_each_with_a_category(session):
    site = _site(session, _operator(session), "1001")
    _asset(session, site, "sector_antenna", "ANT-01")
    _asset(session, site, "sector_antenna", "ANT-02")
    _asset(session, site, "battery_bank", "BAT-01")
    _asset(session, site, "tower", "TWR-01")
    session.commit()
    session.expire_all()
    assert [a.asset_code for a in site.assets] == ["ANT-01", "ANT-02", "BAT-01", "TWR-01"]
    assert [a.category.code for a in site.assets] == ["active", "active", "power_environmental", "passive"]
    assert len(_kind(session, "sector_antenna").assets) == 2


def test_asset_fields_are_stored(session):
    asset = _asset(
        session, _site(session, _operator(session)), "diesel_generator", "GEN-01", manufacturer="Acme", model="G-20",
        serial_number="SN123", installed_on=dt.date(2021, 5, 4), status=AssetStatus.IN_SERVICE,
        condition=AssetCondition.FAIR, notes="Serviced annually", source_file="assets.xlsx", source_sheet="Power", source_row=7,
    )
    session.commit()
    session.expire_all()
    assert (asset.manufacturer, asset.model, asset.serial_number) == ("Acme", "G-20", "SN123")
    assert (asset.installed_on, asset.status, asset.condition) == (dt.date(2021, 5, 4), AssetStatus.IN_SERVICE, AssetCondition.FAIR)
    assert (asset.source_file, asset.source_sheet, asset.source_row) == ("assets.xlsx", "Power", 7)


def test_asset_optional_fields_stay_null_and_nothing_is_assumed(session):
    asset = _asset(session, _site(session, _operator(session)), "rectifier", "REC-01")
    session.commit()
    session.expire_all()
    for field in ("manufacturer", "model", "serial_number", "installed_on", "notes", "source_file", "source_row"):
        assert getattr(asset, field) is None, field
    assert (asset.status, asset.condition, asset.specs) == (AssetStatus.UNKNOWN, AssetCondition.UNKNOWN, {})
    assert asset.technologies == []


def test_asset_identifier_is_unique_within_a_site(session):
    op = _operator(session)
    one, two = _site(session, op, "1001"), _site(session, op, "1002")
    _asset(session, one, "tower", "TWR-01")
    _asset(session, two, "tower", "TWR-01")
    with pytest.raises(ValueError):
        Asset(asset_code=" ")
    session.add(Asset(site=one, equipment_type=_kind(session, "tower"), asset_code="TWR-01"))
    with pytest.raises(IntegrityError):
        session.flush()


def test_asset_supports_multiple_technologies(session):
    asset = _asset(session, _site(session, _operator(session)), "rru_rrh", "RRU-01")
    asset.technologies = [AssetTechnology(technology="4G"), AssetTechnology(technology="3g")]
    session.commit()
    session.expire_all()
    assert asset.technology_codes == ["3G", "4G"]
    asset.technologies.append(AssetTechnology(technology="4g"))
    with pytest.raises(IntegrityError):
        session.flush()


# -------------------------------------------------------------------------------------------- foreign key constraints

def test_foreign_keys_reject_references_to_missing_rows(session):
    op = _operator(session)
    site = _site(session, op, "1001")
    tower = _kind(session, "tower")
    bad_rows = [
        insert(Region.__table__).values(operator_id=9999, name="Nowhere"),
        insert(Site.__table__).values(operator_id=9999, site_code="1", site_key="1"),
        insert(Site.__table__).values(operator_id=op.id, region_id=9999, site_code="2", site_key="2"),
        insert(SiteTechnology.__table__).values(site_id=9999, technology="4G"),
        insert(Asset.__table__).values(site_id=9999, equipment_type_id=tower.id, asset_code="A"),
        insert(Asset.__table__).values(site_id=site.id, equipment_type_id=9999, asset_code="A"),
        insert(AssetTechnology.__table__).values(asset_id=9999, technology="4G"),
        insert(EquipmentType.__table__).values(category_id=9999, code="x", name="X"),
        insert(EquipmentTypeAttribute.__table__).values(equipment_type_id=9999, key="k", label="K", data_type="text"),
    ]
    for statement in bad_rows:
        with pytest.raises(IntegrityError):
            with session.begin_nested():
                session.execute(statement)


def test_rows_that_are_in_use_cannot_be_deleted(session):
    op = _operator(session)
    region = Region(operator=op, name="North")
    site = _site(session, op, "1001", region=region)
    asset = _asset(session, site, "tower", "TWR-01")
    asset.technologies.append(AssetTechnology(technology="4G"))
    session.commit()
    in_use = [
        delete(Operator).where(Operator.id == op.id),
        delete(Region).where(Region.id == region.id),
        delete(Site).where(Site.id == site.id),
        delete(EquipmentType).where(EquipmentType.id == asset.equipment_type_id),
        delete(InfrastructureCategory).where(InfrastructureCategory.code == "passive"),
    ]
    for statement in in_use:
        with pytest.raises(IntegrityError):
            with session.begin_nested():
                session.execute(statement)
    session.execute(delete(Asset).where(Asset.id == asset.id))  # its technologies go with it
    assert session.scalar(text("SELECT COUNT(*) FROM asset_technologies")) == 0
    session.execute(delete(Site).where(Site.id == site.id))


# ------------------------------------------------------------------------------------------ technical specifications

ANTENNA = {"frequency_min_mhz": 1710, "frequency_max_mhz": 2170, "gain_dbi": 17.5, "horizontal_beamwidth_deg": 65,
           "vertical_beamwidth_deg": 7, "polarisation": "Dual slant (+/-45)", "height_mm": 1300, "width_mm": 155,
           "depth_mm": 85, "port_count": 2}
DISH = {"diameter_m": 0.6, "frequency_band_ghz": 15, "gain_dbi": 36.5, "polarisation": "Vertical"}
BATTERY = {"chemistry": "Lithium-ion", "nominal_voltage_v": 48, "capacity_ah": 100}
GENERATOR = {"rated_capacity_kva": 20, "fuel_type": "Diesel", "fuel_tank_capacity_l": 200, "running_hours": 1532.5}


def test_each_equipment_type_stores_its_own_specifications(session):
    site = _site(session, _operator(session), "1001")
    for kind, code, specs in (("sector_antenna", "ANT-01", ANTENNA), ("microwave_dish", "MW-01", DISH),
                              ("battery_bank", "BAT-01", BATTERY), ("diesel_generator", "GEN-01", GENERATOR)):
        _asset(session, site, kind, code, specs=specs)
    session.commit()
    session.expire_all()
    stored = {a.asset_code: a.specs for a in site.assets}
    assert stored == {"ANT-01": ANTENNA, "MW-01": DISH, "BAT-01": BATTERY, "GEN-01": GENERATOR}
    assert set(stored["ANT-01"]).isdisjoint({"diameter_m", "capacity_ah"})


def test_antenna_dimensions_and_dish_diameter_are_distinct_attributes(session):
    keys = lambda code: {a.key for a in _kind(session, code).attributes}  # noqa: E731
    assert {"height_mm", "width_mm", "depth_mm"} <= keys("sector_antenna") and "diameter_m" not in keys("sector_antenna")
    assert "diameter_m" in keys("microwave_dish") and not {"height_mm", "width_mm", "depth_mm"} & keys("microwave_dish")
    site = _site(session, _operator(session), "1001")
    for kind, specs in (("sector_antenna", {"diameter_m": 0.6}), ("microwave_dish", {"height_mm": 1300})):
        session.add(Asset(site=site, equipment_type=_kind(session, kind), asset_code=f"X-{kind}", specs=specs))
        with pytest.raises(SpecValidationError):
            session.flush()
        session.expunge_all()


def test_attribute_definitions_carry_units(session):
    units = {a.key: a.unit for a in _kind(session, "sector_antenna").attributes}
    assert units["height_mm"] == "mm" and units["gain_dbi"] == "dBi" and units["frequency_min_mhz"] == "MHz"
    assert {a.key: a.unit for a in _kind(session, "battery_bank").attributes}["capacity_ah"] == "Ah"
    assert {a.key: a.unit for a in _kind(session, "diesel_generator").attributes}["rated_capacity_kva"] == "kVA"


def test_specifications_are_converted_and_blanks_are_dropped(session):
    asset = _asset(session, _site(session, _operator(session)), "sector_antenna", "ANT-01", specs={
        "gain_dbi": "17.5", "port_count": "4", "polarisation": "vertical", "height_mm": None, "width_mm": "  ",
    })
    assert asset.specs == {"gain_dbi": 17.5, "port_count": 4, "polarisation": "Vertical"}


@pytest.mark.parametrize("kind, specs", [
    ("sector_antenna", {"gain": 17}),  # not a defined attribute
    ("sector_antenna", {"gain_dbi": "high"}),
    ("sector_antenna", {"port_count": 2.5}),
    ("sector_antenna", {"port_count": 0}),  # below the minimum
    ("sector_antenna", {"horizontal_beamwidth_deg": 400}),  # above the maximum
    ("sector_antenna", {"polarisation": "Diagonal"}),
    ("battery_bank", {"capacity_ah": -5}),
    ("diesel_generator", {"fuel_type": "Coal"}),
    ("tower", {"height_ft": 45}),  # the tower type defines height_m, not height_ft
])
def test_invalid_specifications_are_rejected(session, kind, specs):
    session.add(Asset(site=_site(session, _operator(session)), equipment_type=_kind(session, kind), asset_code="A-1", specs=specs))
    with pytest.raises(SpecValidationError):
        session.flush()


def test_specifications_are_checked_again_when_changed(session):
    asset = _asset(session, _site(session, _operator(session)), "battery_bank", "BAT-01", specs={"capacity_ah": 100})
    session.commit()
    asset.specs["nominal_voltage_v"] = "48"  # a change inside the stored object is tracked
    session.commit()
    session.expire_all()
    assert asset.specs == {"capacity_ah": 100, "nominal_voltage_v": 48.0}
    asset.specs["capacity_ah"] = -1
    with pytest.raises(SpecValidationError):
        session.commit()


def test_specifications_are_checked_when_only_the_type_id_is_given(session):
    site = _site(session, _operator(session), "1001")
    session.add(Asset(site_id=site.id, equipment_type_id=_kind(session, "battery_bank").id, asset_code="B", specs={"capacity_ah": "x"}))
    with pytest.raises(SpecValidationError):
        session.flush()


def test_required_attributes_are_reported_as_gaps_not_errors():
    class Def:
        def __init__(self, key, data_type, **kw):
            self.key, self.label, self.data_type = key, key.title(), AttributeType(data_type)
            self.unit, self.is_required = kw.get("unit"), kw.get("required", False)
            self.min_value, self.max_value, self.choices = kw.get("min"), kw.get("max"), kw.get("choices")

    defs = [Def("capacity_ah", "number", unit="Ah", required=True, min=0), Def("sealed", "boolean"),
            Def("made_on", "date"), Def("label", "text")]
    assert validate_specs(defs, {"sealed": "Yes", "made_on": dt.date(2020, 2, 1), "label": 42}) == {
        "sealed": True, "made_on": "2020-02-01", "label": "42"}
    assert validate_specs(defs, None) == {}
    assert missing_required(defs, {"capacity_ah": ""}) == ["capacity_ah"]
    assert missing_required(defs, {"capacity_ah": 100}) == []
    with pytest.raises(SpecValidationError) as exc:
        validate_specs(defs, {"sealed": True}, require_complete=True)
    assert exc.value.errors == ["Capacity_Ah (capacity_ah) is required"]
    for bad in ({"sealed": "maybe"}, {"made_on": "01/02/2020"}, {"capacity_ah": True}, {"capacity_ah": "nan"}, {"label": ["a"]}):
        with pytest.raises(SpecValidationError):
            validate_specs(defs, bad)
    with pytest.raises(SpecValidationError):
        validate_specs(defs, ["capacity_ah"])


# -------------------------------------------------------------------------------------------------- reference data

def test_reference_data_load_is_repeatable_and_keeps_additions(session):
    types_before = session.scalar(text("SELECT COUNT(*) FROM equipment_types"))
    attrs_before = session.scalar(text("SELECT COUNT(*) FROM equipment_type_attributes"))
    assert types_before == len(load_reference()["equipment_types"]) == 13
    tower, antenna = _kind(session, "tower"), _kind(session, "sector_antenna")
    tower.attributes.append(EquipmentTypeAttribute(key="foundation_type", label="Foundation", data_type=AttributeType.TEXT))
    antenna.attributes[0].label = "changed by hand"
    session.flush()
    assert seed_reference_data(session) == {"equipment_types_created": 0, "attributes_created": 0}
    assert session.scalar(text("SELECT COUNT(*) FROM equipment_types")) == types_before
    assert session.scalar(text("SELECT COUNT(*) FROM equipment_type_attributes")) == attrs_before + 1
    session.expire_all()
    assert _kind(session, "sector_antenna").attributes[0].label == "Frequency range: lower limit"


@pytest.mark.parametrize("entry", [
    {"code": "x", "name": "X", "category": "nonexistent"},
    {"code": "x", "name": "X", "category": "active", "attributes": [{"key": "k", "label": "K", "data_type": "choice"}]},
    {"code": "x", "name": "X", "category": "active", "attributes": [{"key": "k", "label": "K", "data_type": "text", "min_value": 1}]},
    {"code": "x", "name": "X", "category": "active", "attributes": [{"key": "k", "label": "K", "data_type": "colour"}]},
])
def test_reference_data_with_errors_is_refused(session, entry):
    with pytest.raises(ValueError):
        seed_reference_data(session, {"equipment_types": [entry]})


def test_reference_file_holds_no_operator_site_or_asset_data():
    assert set(load_reference()) == {"_comment", "equipment_types"}


# ------------------------------------------------------------------------------------------------------ migrations

def test_inventory_migration_upgrade_and_downgrade(tmp_path):
    url = _url(tmp_path / "migrate.db")
    cfg = _alembic(url)
    engine = create_db_engine(url)
    tables = lambda: set(inspect(engine).get_table_names()) - {"alembic_version"}  # noqa: E731
    try:
        command.upgrade(cfg, "0001")
        assert tables() == set()
        command.upgrade(cfg, "head")
        assert tables() == ALL_TABLES
        with engine.connect() as conn:
            assert conn.scalar(text("SELECT COUNT(*) FROM infrastructure_categories")) == 3
        command.downgrade(cfg, "0001")
        assert tables() == set()
        command.upgrade(cfg, "head")
        assert tables() == ALL_TABLES
        command.downgrade(cfg, "base")
        assert tables() == set()
    finally:
        engine.dispose()


def test_models_and_migrations_describe_the_same_schema(migrated_template):
    assert set(Base.metadata.tables) == ALL_TABLES
    engine = create_db_engine(_url(migrated_template))
    try:
        with engine.connect() as conn:
            context = MigrationContext.configure(conn, opts={"compare_type": True, "render_as_batch": True})
            assert compare_metadata(context, Base.metadata) == []
    finally:
        engine.dispose()
