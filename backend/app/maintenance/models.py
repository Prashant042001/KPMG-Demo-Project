"""Network maintenance data model.

    ChecklistTemplate ── ChecklistItem                      (what is inspected, per kind of equipment)
    MaintenancePolicy, FrequencyReference                    (how often)
    Technician, Manager                                      (who)
    Site / Asset ── MaintenanceSchedule ── WorkOrder ── InspectionRun ─┬─ InspectionResult ── ChecklistItem
                                                                      ├─ Defect ── CorrectiveAction
                                                                      ├─ EvidenceRecord
                                                                      ├─ ManagerApproval
                                                                      └─ MaintenanceReport
    Site / Asset ── ManualMaintenanceEntry

Conventions
-----------
* ``is_synthetic`` marks generated demonstration records. They are never actual maintenance, defects, evidence or
  approvals: everything that counts operational work leaves them out unless they are asked for (see ``kpis``).
* ``status`` holds the status as the record's source states it. An import never promotes it.
* ``source_id`` is the record's identifier in the system it came from, unique per table: loading the same source
  again finds the same row. ``batch_id`` is the import run that created it. Both are NULL for records made by hand.
* A NULL column means "not known".
"""
from __future__ import annotations

import datetime as dt

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, String, Text, false, true
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base
from app.inventory.models import Asset, EquipmentType, ImportBatch, Site, TimestampMixin  # noqa: F401


class RecordMixin(TimestampMixin):
    """Origin of a maintenance record: its source identifier, its import run and whether it is demonstration data."""

    source_id: Mapped[str | None] = mapped_column(String(80), unique=True)
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false(), index=True)
    batch_id: Mapped[int | None] = mapped_column(ForeignKey("import_batches.id", ondelete="RESTRICT"), index=True)


def _site() -> Mapped[int]:
    return mapped_column(ForeignKey("sites.id", ondelete="RESTRICT"), index=True)


def _asset(nullable: bool = False):
    return mapped_column(ForeignKey("assets.id", ondelete="RESTRICT"), index=True, nullable=nullable)


class Technician(RecordMixin, Base):
    __tablename__ = "maintenance_technicians"

    id: Mapped[int] = mapped_column(primary_key=True)
    operator_id: Mapped[int | None] = mapped_column(ForeignKey("operators.id", ondelete="RESTRICT"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    region_name: Mapped[str | None] = mapped_column(String(120))
    authorisation_status: Mapped[str | None] = mapped_column(String(60))


class Manager(RecordMixin, Base):
    __tablename__ = "maintenance_managers"

    id: Mapped[int] = mapped_column(primary_key=True)
    operator_id: Mapped[int | None] = mapped_column(ForeignKey("operators.id", ondelete="RESTRICT"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    approval_role: Mapped[str | None] = mapped_column(String(120))


class ChecklistTemplate(RecordMixin, Base):
    """The preventive maintenance checklist of one kind of equipment. ``source_id`` is the library's equipment id."""

    __tablename__ = "checklist_templates"

    id: Mapped[int] = mapped_column(primary_key=True)
    # The KNOT equipment type the checklist applies to; NULL when the catalogue has no such type yet.
    equipment_type_id: Mapped[int | None] = mapped_column(ForeignKey("equipment_types.id", ondelete="RESTRICT"), index=True)
    equipment_name: Mapped[str] = mapped_column(String(200))
    category: Mapped[str | None] = mapped_column(String(120))
    sub_category: Mapped[str | None] = mapped_column(String(120))
    routine_frequency: Mapped[str | None] = mapped_column(String(200))
    detailed_frequency: Mapped[str | None] = mapped_column(String(200))
    frequency_basis: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())

    items: Mapped[list[ChecklistItem]] = relationship(back_populates="template", order_by="ChecklistItem.position")
    equipment_type: Mapped[EquipmentType | None] = relationship()


class ChecklistItem(RecordMixin, Base):
    """One verification parameter of a checklist."""

    __tablename__ = "checklist_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    template_id: Mapped[int] = mapped_column(ForeignKey("checklist_templates.id", ondelete="RESTRICT"), index=True)
    position: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    parameter: Mapped[str] = mapped_column(String(300))
    method: Mapped[str | None] = mapped_column(String(300))
    acceptance_criteria: Mapped[str | None] = mapped_column(Text)
    evidence_required: Mapped[str | None] = mapped_column(String(300))
    risk_severity: Mapped[str | None] = mapped_column(String(40))
    corrective_action: Mapped[str | None] = mapped_column(Text)
    reference_ids: Mapped[str | None] = mapped_column(String(200))
    applicability: Mapped[str | None] = mapped_column(Text)
    safety_note: Mapped[str | None] = mapped_column(Text)

    template: Mapped[ChecklistTemplate] = relationship(back_populates="items")


class MaintenancePolicy(RecordMixin, Base):
    __tablename__ = "maintenance_policies"

    id: Mapped[int] = mapped_column(primary_key=True)
    operator_id: Mapped[int | None] = mapped_column(ForeignKey("operators.id", ondelete="RESTRICT"), index=True)
    template_id: Mapped[int | None] = mapped_column(ForeignKey("checklist_templates.id", ondelete="RESTRICT"), index=True)
    equipment_type_id: Mapped[int | None] = mapped_column(ForeignKey("equipment_types.id", ondelete="RESTRICT"), index=True)
    equipment_name: Mapped[str] = mapped_column(String(200))
    routine_frequency: Mapped[str | None] = mapped_column(String(200))
    detailed_frequency: Mapped[str | None] = mapped_column(String(200))
    basis: Mapped[str | None] = mapped_column(Text)
    criticality: Mapped[str | None] = mapped_column(String(40))
    override_rule: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(60))


class FrequencyReference(RecordMixin, Base):
    """A published or proposed maintenance interval, kept as reference text."""

    __tablename__ = "maintenance_frequency_references"

    id: Mapped[int] = mapped_column(primary_key=True)
    equipment: Mapped[str] = mapped_column(String(200))
    reference_interval: Mapped[str | None] = mapped_column(Text)
    baseline: Mapped[str | None] = mapped_column(Text)
    basis: Mapped[str | None] = mapped_column(Text)
    reference_ids: Mapped[str | None] = mapped_column(String(200))


class MaintenanceSchedule(RecordMixin, Base):
    __tablename__ = "maintenance_schedules"

    id: Mapped[int] = mapped_column(primary_key=True)
    site_id: Mapped[int] = _site()
    asset_id: Mapped[int | None] = _asset(nullable=True)
    due_date: Mapped[dt.date | None] = mapped_column(Date, index=True)
    maintenance_type: Mapped[str | None] = mapped_column(String(60))
    status: Mapped[str] = mapped_column(String(60), index=True)

    site: Mapped[Site] = relationship()
    asset: Mapped[Asset | None] = relationship()


class WorkOrder(RecordMixin, Base):
    __tablename__ = "work_orders"

    id: Mapped[int] = mapped_column(primary_key=True)
    schedule_id: Mapped[int | None] = mapped_column(ForeignKey("maintenance_schedules.id", ondelete="RESTRICT"), index=True)
    site_id: Mapped[int] = _site()
    asset_id: Mapped[int | None] = _asset(nullable=True)
    technician_id: Mapped[int | None] = mapped_column(ForeignKey("maintenance_technicians.id", ondelete="RESTRICT"), index=True)
    work_type: Mapped[str | None] = mapped_column(String(60))
    priority: Mapped[str | None] = mapped_column(String(20))
    planned_date: Mapped[dt.date | None] = mapped_column(Date, index=True)
    status: Mapped[str] = mapped_column(String(60), index=True)

    schedule: Mapped[MaintenanceSchedule | None] = relationship()
    site: Mapped[Site] = relationship()
    asset: Mapped[Asset | None] = relationship()
    technician: Mapped[Technician | None] = relationship()


class InspectionRun(RecordMixin, Base):
    """One execution of a checklist against an asset, under a work order."""

    __tablename__ = "inspection_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    work_order_id: Mapped[int] = mapped_column(ForeignKey("work_orders.id", ondelete="RESTRICT"), index=True)
    site_id: Mapped[int] = _site()
    asset_id: Mapped[int | None] = _asset(nullable=True)
    technician_id: Mapped[int | None] = mapped_column(ForeignKey("maintenance_technicians.id", ondelete="RESTRICT"), index=True)
    started_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=False))
    completed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=False))
    status: Mapped[str] = mapped_column(String(60), index=True)
    comments: Mapped[str | None] = mapped_column(Text)

    work_order: Mapped[WorkOrder] = relationship()
    results: Mapped[list[InspectionResult]] = relationship(back_populates="run")


class InspectionResult(RecordMixin, Base):
    __tablename__ = "inspection_results"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("inspection_runs.id", ondelete="RESTRICT"), index=True)
    checklist_item_id: Mapped[int | None] = mapped_column(ForeignKey("checklist_items.id", ondelete="RESTRICT"), index=True)
    parameter: Mapped[str | None] = mapped_column(String(300))
    result: Mapped[str | None] = mapped_column(String(40))
    measured_value: Mapped[str | None] = mapped_column(String(120))
    comments: Mapped[str | None] = mapped_column(Text)

    run: Mapped[InspectionRun] = relationship(back_populates="results")


class Defect(RecordMixin, Base):
    __tablename__ = "defects"

    id: Mapped[int] = mapped_column(primary_key=True)
    site_id: Mapped[int] = _site()
    asset_id: Mapped[int | None] = _asset(nullable=True)
    run_id: Mapped[int | None] = mapped_column(ForeignKey("inspection_runs.id", ondelete="RESTRICT"), index=True)
    severity: Mapped[str | None] = mapped_column(String(40))
    description: Mapped[str | None] = mapped_column(Text)
    recommended_action: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(60), index=True)

    actions: Mapped[list[CorrectiveAction]] = relationship(back_populates="defect")


class CorrectiveAction(RecordMixin, Base):
    __tablename__ = "corrective_actions"

    id: Mapped[int] = mapped_column(primary_key=True)
    defect_id: Mapped[int] = mapped_column(ForeignKey("defects.id", ondelete="RESTRICT"), index=True)
    technician_id: Mapped[int | None] = mapped_column(ForeignKey("maintenance_technicians.id", ondelete="RESTRICT"), index=True)
    target_date: Mapped[dt.date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(60), index=True)

    defect: Mapped[Defect] = relationship(back_populates="actions")


class EvidenceRecord(RecordMixin, Base):
    """Evidence attached to an inspection. ``is_placeholder`` rows stand for evidence that does not exist."""

    __tablename__ = "evidence_records"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("inspection_runs.id", ondelete="RESTRICT"), index=True)
    evidence_type: Mapped[str | None] = mapped_column(String(60))
    file_reference: Mapped[str | None] = mapped_column(String(500))
    is_placeholder: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())


class ManagerApproval(RecordMixin, Base):
    __tablename__ = "manager_approvals"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("inspection_runs.id", ondelete="RESTRICT"), index=True)
    manager_id: Mapped[int | None] = mapped_column(ForeignKey("maintenance_managers.id", ondelete="RESTRICT"), index=True)
    decision: Mapped[str] = mapped_column(String(40), index=True)
    decided_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=False))
    comments: Mapped[str | None] = mapped_column(Text)


class MaintenanceReport(RecordMixin, Base):
    __tablename__ = "maintenance_reports"

    id: Mapped[int] = mapped_column(primary_key=True)
    work_order_id: Mapped[int | None] = mapped_column(ForeignKey("work_orders.id", ondelete="RESTRICT"), index=True)
    run_id: Mapped[int | None] = mapped_column(ForeignKey("inspection_runs.id", ondelete="RESTRICT"), index=True)
    site_id: Mapped[int] = _site()
    asset_id: Mapped[int | None] = _asset(nullable=True)
    generated_on: Mapped[dt.date | None] = mapped_column(Date)
    summary: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(60), index=True)


class ManualMaintenanceEntry(RecordMixin, Base):
    __tablename__ = "manual_maintenance_entries"

    id: Mapped[int] = mapped_column(primary_key=True)
    site_id: Mapped[int] = _site()
    asset_id: Mapped[int | None] = _asset(nullable=True)
    technician_id: Mapped[int | None] = mapped_column(ForeignKey("maintenance_technicians.id", ondelete="RESTRICT"), index=True)
    entered_by: Mapped[str | None] = mapped_column(String(120))
    entry_date: Mapped[dt.date | None] = mapped_column(Date)
    activity: Mapped[str | None] = mapped_column(String(200))
    details: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(60), index=True)


MAINTENANCE_TABLES = (
    Technician, Manager, ChecklistTemplate, ChecklistItem, MaintenancePolicy, FrequencyReference, MaintenanceSchedule,
    WorkOrder, InspectionRun, InspectionResult, Defect, CorrectiveAction, EvidenceRecord, ManagerApproval,
    MaintenanceReport, ManualMaintenanceEntry,
)
