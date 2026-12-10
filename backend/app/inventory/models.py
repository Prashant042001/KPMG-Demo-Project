"""Network inventory data model.

    Operator ─┬─ Region ── Site ─┬─ SiteTechnology
              └──────────────────┘
                                 └─ Asset ─┬─ AssetTechnology
    InfrastructureCategory ── EquipmentType ─┬─ EquipmentTypeAttribute
                                             └─ Asset (specs validated against the type's attributes)
    ImportBatch ── ImportIssue (import history and the reconciliation / exception queue)

Conventions
-----------
* A NULL column means "not known". It is never evidence that something does not exist.
* Status columns default to ``unknown`` instead of assuming a value.
* Reference data (categories, equipment types, attribute definitions) lives in the database, so new equipment
  types need no code or schema change.
* Imported records keep their origin in ``source_file`` / ``source_sheet`` / ``source_row`` and the cell values
  they were derived from in ``source_values``.
* A record marked ``is_verified`` has been confirmed by a person: an import never changes a value it holds.
"""
from __future__ import annotations

import datetime as dt
import enum
from typing import Any

from sqlalchemy import (
    JSON, Boolean, CheckConstraint, Date, DateTime, Enum, Float, ForeignKey, ForeignKeyConstraint, Index, Integer,
    String, Text, UniqueConstraint, event, false, func, true,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.mutable import MutableDict
from sqlalchemy.orm import Mapped, Session, mapped_column, relationship, validates

from app.core.text import match_key
from app.db import Base
from app.inventory.specs import AttributeType, validate_specs

# ``ImportBatch.profile`` of a maintenance dataset load, as opposed to an inventory import.
MAINTENANCE_PROFILE = "maintenance_dataset"


def _json():
    """JSON column type (JSONB on PostgreSQL). A new instance per column: change tracking attaches to the instance."""
    return JSON().with_variant(JSONB(), "postgresql")


class SiteStatus(str, enum.Enum):
    PLANNED = "planned"
    ACTIVE = "active"
    INACTIVE = "inactive"
    DECOMMISSIONED = "decommissioned"
    UNKNOWN = "unknown"


class AssetStatus(str, enum.Enum):
    PLANNED = "planned"
    IN_SERVICE = "in_service"
    STANDBY = "standby"
    FAULTY = "faulty"
    OUT_OF_SERVICE = "out_of_service"
    DECOMMISSIONED = "decommissioned"
    UNKNOWN = "unknown"


class AssetCondition(str, enum.Enum):
    GOOD = "good"
    FAIR = "fair"
    POOR = "poor"
    CRITICAL = "critical"
    UNKNOWN = "unknown"


class CoordinateStatus(str, enum.Enum):
    """How a site's usable latitude / longitude relate to the values the source supplied."""

    ORIGINAL = "original"  # the source values, plausible for the operator's country as supplied
    CORRECTED = "corrected"  # the source values exchanged: plausible only that way round
    NEEDS_CONFIRMATION = "needs_confirmation"  # no usable coordinates: the source values could not be validated


class ImportStatus(str, enum.Enum):
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class IssueSeverity(str, enum.Enum):
    REVIEW = "review"  # the source row was held, or a value left out, until a person decides
    NOTICE = "notice"  # recorded for the audit trail; the import applied a documented rule


class IssueStatus(str, enum.Enum):
    OPEN = "open"
    RESOLVED = "resolved"
    IGNORED = "ignored"


def _enum(cls: type[enum.Enum], name: str) -> Enum:
    """Stored as its text value with a CHECK constraint: portable between SQLite and PostgreSQL."""
    return Enum(cls, name=name, native_enum=False, create_constraint=True, length=32, validate_strings=True,
                values_callable=lambda e: [m.value for m in e])


def site_key(site_code: object) -> str:
    """Matching key of a Site ID: upper-cased, without spaces; numeric IDs ignore leading zeros (0123 == 123).

    The same rule as ``app.services.gis.site_key``, so inventory sites line up with the sites of a master data run.
    """
    s = match_key(site_code).replace(" ", "")
    return (s.lstrip("0") or "0") if s.isdigit() else s


def technology_code(value: object) -> str:
    """Technology label in one spelling: upper-cased, without spaces ('4g' and ' 4 G ' are both '4G')."""
    return "".join(str(value or "").split()).upper()


def _required_text(field: str, value: object) -> str:
    text = str(value or "").strip()
    if not text:
        raise ValueError(f"{field} must not be blank.")
    return text


class TimestampMixin:
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class SourceMixin:
    """Where an imported record came from. All NULL for records created by hand."""

    source_file: Mapped[str | None] = mapped_column(String(255))
    source_sheet: Mapped[str | None] = mapped_column(String(120))
    source_row: Mapped[int | None] = mapped_column(Integer)


class VerificationMixin:
    """Set when a person has confirmed the record. Imports then only fill its empty fields."""

    is_verified: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    verified_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))


class Operator(TimestampMixin, Base):
    __tablename__ = "operators"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(32), unique=True)
    name: Mapped[str] = mapped_column(String(200))

    regions: Mapped[list[Region]] = relationship(back_populates="operator", order_by="Region.name")
    sites: Mapped[list[Site]] = relationship(back_populates="operator", order_by="Site.site_code")

    @validates("code")
    def _code(self, _key: str, value: object) -> str:
        return _required_text("Operator code", value).upper()

    @validates("name")
    def _name(self, _key: str, value: object) -> str:
        return _required_text("Operator name", value)


class Region(TimestampMixin, Base):
    __tablename__ = "regions"
    __table_args__ = (
        UniqueConstraint("operator_id", "name", name="uq_regions_operator_id_name"),
        # Target of the sites foreign key that keeps a site and its region under the same operator.
        UniqueConstraint("id", "operator_id", name="uq_regions_id_operator_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    operator_id: Mapped[int] = mapped_column(ForeignKey("operators.id", ondelete="RESTRICT"), index=True)
    name: Mapped[str] = mapped_column(String(120))

    operator: Mapped[Operator] = relationship(back_populates="regions")
    sites: Mapped[list[Site]] = relationship(
        back_populates="region", primaryjoin="Site.region_id == Region.id", foreign_keys="Site.region_id",
        order_by="Site.site_code",
    )

    @validates("name")
    def _name(self, _key: str, value: object) -> str:
        return _required_text("Region name", value)


class Site(TimestampMixin, SourceMixin, VerificationMixin, Base):
    __tablename__ = "sites"
    __table_args__ = (
        # A Site ID is unique within its operator; another operator may use the same one.
        UniqueConstraint("operator_id", "site_key", name="uq_sites_operator_id_site_key"),
        ForeignKeyConstraint(["region_id", "operator_id"], ["regions.id", "regions.operator_id"], ondelete="RESTRICT",
                             name="fk_sites_region_id_operator_id_regions"),
        CheckConstraint("latitude IS NULL OR latitude BETWEEN -90 AND 90", name="latitude_range"),
        CheckConstraint("longitude IS NULL OR longitude BETWEEN -180 AND 180", name="longitude_range"),
        CheckConstraint("(latitude IS NULL) = (longitude IS NULL)", name="coordinates_paired"),
        CheckConstraint("antenna_count IS NULL OR antenna_count >= 0", name="antenna_count_not_negative"),
        Index("ix_sites_region_id", "region_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    operator_id: Mapped[int] = mapped_column(ForeignKey("operators.id", ondelete="RESTRICT"), index=True)
    region_id: Mapped[int | None] = mapped_column()
    # Canonical Site ID as the operator writes it, and its matching key (set automatically; see site_key).
    site_code: Mapped[str] = mapped_column(String(64))
    site_key: Mapped[str] = mapped_column(String(64))
    name: Mapped[str | None] = mapped_column(String(200))
    site_type: Mapped[str | None] = mapped_column(String(60))  # e.g. greenfield, rooftop, indoor
    structure_type: Mapped[str | None] = mapped_column(String(60))  # e.g. lattice tower, monopole, mast
    latitude: Mapped[float | None] = mapped_column(Float)
    longitude: Mapped[float | None] = mapped_column(Float)
    # Coordinates exactly as the source labelled them. latitude / longitude above hold only validated values.
    source_latitude: Mapped[float | None] = mapped_column(Float)
    source_longitude: Mapped[float | None] = mapped_column(Float)
    coordinate_status: Mapped[CoordinateStatus | None] = mapped_column(_enum(CoordinateStatus, "coordinate_status"))
    # Number of antennas reported for the site. A site-level figure: it does not create antenna assets.
    antenna_count: Mapped[int | None] = mapped_column(Integer)
    address: Mapped[str | None] = mapped_column(String(500))
    locality: Mapped[str | None] = mapped_column(String(120))  # town, village or area
    status: Mapped[SiteStatus] = mapped_column(_enum(SiteStatus, "site_status"), default=SiteStatus.UNKNOWN,
                                               server_default=SiteStatus.UNKNOWN.value)
    # Optional identifiers used by other systems. t_number links to the master data; others go in external_ids.
    t_number: Mapped[str | None] = mapped_column(String(32), index=True)
    external_ids: Mapped[dict[str, Any] | None] = mapped_column(MutableDict.as_mutable(_json()))
    # Other site-level facts from the source that have no column of their own (power source, maintenance zone ...).
    attributes: Mapped[dict[str, Any] | None] = mapped_column(MutableDict.as_mutable(_json()))
    source_values: Mapped[dict[str, Any] | None] = mapped_column(_json())  # the source cells, unaltered

    operator: Mapped[Operator] = relationship(back_populates="sites")
    region: Mapped[Region | None] = relationship(
        back_populates="sites", primaryjoin="Site.region_id == Region.id", foreign_keys=[region_id],
    )
    technologies: Mapped[list[SiteTechnology]] = relationship(
        back_populates="site", cascade="all, delete-orphan", order_by="SiteTechnology.technology",
    )
    assets: Mapped[list[Asset]] = relationship(back_populates="site", order_by="Asset.asset_code")

    @validates("site_code")
    def _site_code(self, _key: str, value: object) -> str:
        text = _required_text("Site ID", value)
        self.site_key = site_key(text)
        return text

    @property
    def technology_codes(self) -> list[str]:
        return [t.technology for t in self.technologies]


class SiteTechnology(Base):
    """A radio technology present at a site (2G, 3G, 4G, 5G ...). One row per site and technology."""

    __tablename__ = "site_technologies"
    __table_args__ = (UniqueConstraint("site_id", "technology", name="uq_site_technologies_site_id_technology"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    site_id: Mapped[int] = mapped_column(ForeignKey("sites.id", ondelete="CASCADE"), index=True)
    technology: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    site: Mapped[Site] = relationship(back_populates="technologies")

    @validates("technology")
    def _technology(self, _key: str, value: object) -> str:
        return _required_text("Technology", technology_code(value))


class InfrastructureCategory(Base):
    __tablename__ = "infrastructure_categories"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(40), unique=True)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    description: Mapped[str | None] = mapped_column(String(500))
    sort_order: Mapped[int] = mapped_column(Integer, default=0, server_default="0")

    equipment_types: Mapped[list[EquipmentType]] = relationship(back_populates="category", order_by="EquipmentType.sort_order")


class EquipmentType(TimestampMixin, Base):
    __tablename__ = "equipment_types"

    id: Mapped[int] = mapped_column(primary_key=True)
    category_id: Mapped[int] = mapped_column(ForeignKey("infrastructure_categories.id", ondelete="RESTRICT"), index=True)
    code: Mapped[str] = mapped_column(String(60), unique=True)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    description: Mapped[str | None] = mapped_column(String(500))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    sort_order: Mapped[int] = mapped_column(Integer, default=0, server_default="0")

    category: Mapped[InfrastructureCategory] = relationship(back_populates="equipment_types")
    attributes: Mapped[list[EquipmentTypeAttribute]] = relationship(
        back_populates="equipment_type", cascade="all, delete-orphan", order_by="EquipmentTypeAttribute.sort_order",
    )
    assets: Mapped[list[Asset]] = relationship(back_populates="equipment_type")


class EquipmentTypeAttribute(Base):
    """Definition of one technical attribute of an equipment type: its key in ``Asset.specs``, type, unit and limits."""

    __tablename__ = "equipment_type_attributes"
    __table_args__ = (
        UniqueConstraint("equipment_type_id", "key", name="uq_equipment_type_attributes_equipment_type_id_key"),
        CheckConstraint("min_value IS NULL OR max_value IS NULL OR min_value <= max_value", name="value_range"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    equipment_type_id: Mapped[int] = mapped_column(ForeignKey("equipment_types.id", ondelete="CASCADE"), index=True)
    key: Mapped[str] = mapped_column(String(64))
    label: Mapped[str] = mapped_column(String(120))
    data_type: Mapped[AttributeType] = mapped_column(_enum(AttributeType, "attribute_type"))
    unit: Mapped[str | None] = mapped_column(String(20))  # the unit every stored value is in, e.g. mm, dBi, Ah
    # Expected for a complete record. Missing values are reported as gaps; they do not block saving.
    is_required: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    min_value: Mapped[float | None] = mapped_column(Float)
    max_value: Mapped[float | None] = mapped_column(Float)
    choices: Mapped[list[str] | None] = mapped_column(_json())
    description: Mapped[str | None] = mapped_column(String(500))
    sort_order: Mapped[int] = mapped_column(Integer, default=0, server_default="0")

    equipment_type: Mapped[EquipmentType] = relationship(back_populates="attributes")


class Asset(TimestampMixin, SourceMixin, VerificationMixin, Base):
    """One piece of equipment at a site. Its infrastructure category is that of its equipment type."""

    __tablename__ = "assets"
    __table_args__ = (UniqueConstraint("site_id", "asset_code", name="uq_assets_site_id_asset_code"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    site_id: Mapped[int] = mapped_column(ForeignKey("sites.id", ondelete="RESTRICT"), index=True)
    equipment_type_id: Mapped[int] = mapped_column(ForeignKey("equipment_types.id", ondelete="RESTRICT"), index=True)
    asset_code: Mapped[str] = mapped_column(String(80))  # asset identifier, unique within its site
    manufacturer: Mapped[str | None] = mapped_column(String(120))
    model: Mapped[str | None] = mapped_column(String(120))
    serial_number: Mapped[str | None] = mapped_column(String(120), index=True)
    installed_on: Mapped[dt.date | None] = mapped_column(Date)
    status: Mapped[AssetStatus] = mapped_column(_enum(AssetStatus, "asset_status"), default=AssetStatus.UNKNOWN,
                                                server_default=AssetStatus.UNKNOWN.value)
    condition: Mapped[AssetCondition] = mapped_column(_enum(AssetCondition, "asset_condition"),
                                                      default=AssetCondition.UNKNOWN,
                                                      server_default=AssetCondition.UNKNOWN.value)
    notes: Mapped[str | None] = mapped_column(Text)
    # Technical specifications keyed by EquipmentTypeAttribute.key. Only known values are stored.
    specs: Mapped[dict[str, Any]] = mapped_column(MutableDict.as_mutable(_json()), default=dict, server_default="{}")
    source_values: Mapped[dict[str, Any] | None] = mapped_column(_json())  # the source cells, unaltered
    # A generated demonstration record, not equipment known to exist. Inventory figures and pages leave these out.
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false(), index=True)

    site: Mapped[Site] = relationship(back_populates="assets")
    equipment_type: Mapped[EquipmentType] = relationship(back_populates="assets")
    technologies: Mapped[list[AssetTechnology]] = relationship(
        back_populates="asset", cascade="all, delete-orphan", order_by="AssetTechnology.technology",
    )

    @validates("asset_code")
    def _asset_code(self, _key: str, value: object) -> str:
        return _required_text("Asset identifier", value)

    @property
    def category(self) -> InfrastructureCategory | None:
        return self.equipment_type.category if self.equipment_type is not None else None

    @property
    def technology_codes(self) -> list[str]:
        return [t.technology for t in self.technologies]


class AssetTechnology(Base):
    """A radio technology an asset serves (an RRU or antenna can carry several). One row per asset and technology."""

    __tablename__ = "asset_technologies"
    __table_args__ = (UniqueConstraint("asset_id", "technology", name="uq_asset_technologies_asset_id_technology"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    asset_id: Mapped[int] = mapped_column(ForeignKey("assets.id", ondelete="CASCADE"), index=True)
    technology: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    asset: Mapped[Asset] = relationship(back_populates="technologies")

    @validates("technology")
    def _technology(self, _key: str, value: object) -> str:
        return _required_text("Technology", technology_code(value))


class ImportBatch(Base):
    """One run of an inventory import: which files were read (by checksum), when, and what it did."""

    __tablename__ = "import_batches"

    id: Mapped[int] = mapped_column(primary_key=True)
    operator_id: Mapped[int | None] = mapped_column(ForeignKey("operators.id", ondelete="RESTRICT"), index=True)
    profile: Mapped[str] = mapped_column(String(80))
    # Checksum of the import profile and of every source file: the same value means the same input.
    fingerprint: Mapped[str] = mapped_column(String(64), index=True)
    source_files: Mapped[list[dict[str, Any]]] = mapped_column(_json(), default=list, server_default="[]")
    status: Mapped[ImportStatus] = mapped_column(_enum(ImportStatus, "import_status"), default=ImportStatus.RUNNING,
                                                 server_default=ImportStatus.RUNNING.value)
    started_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    counts: Mapped[dict[str, Any] | None] = mapped_column(_json())
    message: Mapped[str | None] = mapped_column(Text)

    operator: Mapped[Operator | None] = relationship()


class ImportIssue(TimestampMixin, SourceMixin, Base):
    """A source row or value an import could not apply as it stands: the reconciliation and exception queue.

    ``issue_key`` identifies the finding (operator, code, source row, field), so repeating an import updates the
    same entry instead of adding another, and a decision recorded in ``status`` is kept.
    """

    __tablename__ = "import_issues"

    id: Mapped[int] = mapped_column(primary_key=True)
    issue_key: Mapped[str] = mapped_column(String(64), unique=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("import_batches.id", ondelete="RESTRICT"), index=True)
    last_batch_id: Mapped[int] = mapped_column(ForeignKey("import_batches.id", ondelete="RESTRICT"), index=True)
    site_id: Mapped[int | None] = mapped_column(ForeignKey("sites.id", ondelete="SET NULL"), index=True)
    category: Mapped[str] = mapped_column(String(40), index=True)
    code: Mapped[str] = mapped_column(String(60), index=True)
    severity: Mapped[IssueSeverity] = mapped_column(_enum(IssueSeverity, "issue_severity"))
    status: Mapped[IssueStatus] = mapped_column(_enum(IssueStatus, "issue_status"), default=IssueStatus.OPEN,
                                                server_default=IssueStatus.OPEN.value, index=True)
    subject: Mapped[str | None] = mapped_column(String(200))  # the site name as the source writes it
    message: Mapped[str] = mapped_column(Text)
    details: Mapped[dict[str, Any] | None] = mapped_column(_json())  # original values and candidate matches
    resolution: Mapped[str | None] = mapped_column(Text)
    resolved_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))

    batch: Mapped[ImportBatch] = relationship(foreign_keys=[batch_id])
    last_batch: Mapped[ImportBatch] = relationship(foreign_keys=[last_batch_id])
    site: Mapped[Site | None] = relationship()


@event.listens_for(Session, "before_flush")
def _validate_asset_specs(session: Session, _context, _instances) -> None:
    """Every asset saved through the ORM has its specs checked against its equipment type's attribute definitions."""
    for obj in list(session.new) + list(session.dirty):
        if not isinstance(obj, Asset):
            continue
        kind = obj.equipment_type
        if kind is None and obj.equipment_type_id is not None:
            kind = session.get(EquipmentType, obj.equipment_type_id)
        if kind is None:
            continue  # the NOT NULL / foreign key constraint reports the missing equipment type
        clean = validate_specs(kind.attributes, obj.specs)
        if clean != (obj.specs or {}) or obj.specs is None:
            obj.specs = clean
