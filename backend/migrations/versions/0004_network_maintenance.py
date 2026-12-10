"""Network maintenance: checklists, policies, schedules, work orders, inspections, defects, approvals and reports.

* assets: is_synthetic (generated demonstration records; existing rows become false).
* 16 new tables: maintenance_technicians, maintenance_managers, checklist_templates, checklist_items,
  maintenance_policies, maintenance_frequency_references, maintenance_schedules, work_orders, inspection_runs,
  inspection_results, defects, corrective_actions, evidence_records, manager_approvals, maintenance_reports,
  manual_maintenance_entries. Each carries source_id, is_synthetic and batch_id.

Additive only: no existing table is dropped or rebuilt and no existing row is changed.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-09
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('checklist_templates',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('equipment_type_id', sa.Integer(), nullable=True),
    sa.Column('equipment_name', sa.String(length=200), nullable=False),
    sa.Column('category', sa.String(length=120), nullable=True),
    sa.Column('sub_category', sa.String(length=120), nullable=True),
    sa.Column('routine_frequency', sa.String(length=200), nullable=True),
    sa.Column('detailed_frequency', sa.String(length=200), nullable=True),
    sa.Column('frequency_basis', sa.Text(), nullable=True),
    sa.Column('is_active', sa.Boolean(), server_default=sa.true(), nullable=False),
    sa.Column('source_id', sa.String(length=80), nullable=True),
    sa.Column('is_synthetic', sa.Boolean(), server_default=sa.false(), nullable=False),
    sa.Column('batch_id', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.ForeignKeyConstraint(['batch_id'], ['import_batches.id'], name=op.f('fk_checklist_templates_batch_id_import_batches'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['equipment_type_id'], ['equipment_types.id'], name=op.f('fk_checklist_templates_equipment_type_id_equipment_types'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_checklist_templates')),
    sa.UniqueConstraint('source_id', name=op.f('uq_checklist_templates_source_id'))
    )
    with op.batch_alter_table('checklist_templates', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_checklist_templates_batch_id'), ['batch_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_checklist_templates_equipment_type_id'), ['equipment_type_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_checklist_templates_is_synthetic'), ['is_synthetic'], unique=False)

    op.create_table('maintenance_frequency_references',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('equipment', sa.String(length=200), nullable=False),
    sa.Column('reference_interval', sa.Text(), nullable=True),
    sa.Column('baseline', sa.Text(), nullable=True),
    sa.Column('basis', sa.Text(), nullable=True),
    sa.Column('reference_ids', sa.String(length=200), nullable=True),
    sa.Column('source_id', sa.String(length=80), nullable=True),
    sa.Column('is_synthetic', sa.Boolean(), server_default=sa.false(), nullable=False),
    sa.Column('batch_id', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.ForeignKeyConstraint(['batch_id'], ['import_batches.id'], name=op.f('fk_maintenance_frequency_references_batch_id_import_batches'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_maintenance_frequency_references')),
    sa.UniqueConstraint('source_id', name=op.f('uq_maintenance_frequency_references_source_id'))
    )
    with op.batch_alter_table('maintenance_frequency_references', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_maintenance_frequency_references_batch_id'), ['batch_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_maintenance_frequency_references_is_synthetic'), ['is_synthetic'], unique=False)

    op.create_table('maintenance_managers',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('operator_id', sa.Integer(), nullable=True),
    sa.Column('name', sa.String(length=200), nullable=False),
    sa.Column('approval_role', sa.String(length=120), nullable=True),
    sa.Column('source_id', sa.String(length=80), nullable=True),
    sa.Column('is_synthetic', sa.Boolean(), server_default=sa.false(), nullable=False),
    sa.Column('batch_id', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.ForeignKeyConstraint(['batch_id'], ['import_batches.id'], name=op.f('fk_maintenance_managers_batch_id_import_batches'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['operator_id'], ['operators.id'], name=op.f('fk_maintenance_managers_operator_id_operators'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_maintenance_managers')),
    sa.UniqueConstraint('source_id', name=op.f('uq_maintenance_managers_source_id'))
    )
    with op.batch_alter_table('maintenance_managers', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_maintenance_managers_batch_id'), ['batch_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_maintenance_managers_is_synthetic'), ['is_synthetic'], unique=False)
        batch_op.create_index(batch_op.f('ix_maintenance_managers_operator_id'), ['operator_id'], unique=False)

    op.create_table('maintenance_technicians',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('operator_id', sa.Integer(), nullable=True),
    sa.Column('name', sa.String(length=200), nullable=False),
    sa.Column('region_name', sa.String(length=120), nullable=True),
    sa.Column('authorisation_status', sa.String(length=60), nullable=True),
    sa.Column('source_id', sa.String(length=80), nullable=True),
    sa.Column('is_synthetic', sa.Boolean(), server_default=sa.false(), nullable=False),
    sa.Column('batch_id', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.ForeignKeyConstraint(['batch_id'], ['import_batches.id'], name=op.f('fk_maintenance_technicians_batch_id_import_batches'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['operator_id'], ['operators.id'], name=op.f('fk_maintenance_technicians_operator_id_operators'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_maintenance_technicians')),
    sa.UniqueConstraint('source_id', name=op.f('uq_maintenance_technicians_source_id'))
    )
    with op.batch_alter_table('maintenance_technicians', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_maintenance_technicians_batch_id'), ['batch_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_maintenance_technicians_is_synthetic'), ['is_synthetic'], unique=False)
        batch_op.create_index(batch_op.f('ix_maintenance_technicians_operator_id'), ['operator_id'], unique=False)

    op.create_table('checklist_items',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('template_id', sa.Integer(), nullable=False),
    sa.Column('position', sa.Integer(), server_default='0', nullable=False),
    sa.Column('parameter', sa.String(length=300), nullable=False),
    sa.Column('method', sa.String(length=300), nullable=True),
    sa.Column('acceptance_criteria', sa.Text(), nullable=True),
    sa.Column('evidence_required', sa.String(length=300), nullable=True),
    sa.Column('risk_severity', sa.String(length=40), nullable=True),
    sa.Column('corrective_action', sa.Text(), nullable=True),
    sa.Column('reference_ids', sa.String(length=200), nullable=True),
    sa.Column('applicability', sa.Text(), nullable=True),
    sa.Column('safety_note', sa.Text(), nullable=True),
    sa.Column('source_id', sa.String(length=80), nullable=True),
    sa.Column('is_synthetic', sa.Boolean(), server_default=sa.false(), nullable=False),
    sa.Column('batch_id', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.ForeignKeyConstraint(['batch_id'], ['import_batches.id'], name=op.f('fk_checklist_items_batch_id_import_batches'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['template_id'], ['checklist_templates.id'], name=op.f('fk_checklist_items_template_id_checklist_templates'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_checklist_items')),
    sa.UniqueConstraint('source_id', name=op.f('uq_checklist_items_source_id'))
    )
    with op.batch_alter_table('checklist_items', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_checklist_items_batch_id'), ['batch_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_checklist_items_is_synthetic'), ['is_synthetic'], unique=False)
        batch_op.create_index(batch_op.f('ix_checklist_items_template_id'), ['template_id'], unique=False)

    op.create_table('maintenance_policies',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('operator_id', sa.Integer(), nullable=True),
    sa.Column('template_id', sa.Integer(), nullable=True),
    sa.Column('equipment_type_id', sa.Integer(), nullable=True),
    sa.Column('equipment_name', sa.String(length=200), nullable=False),
    sa.Column('routine_frequency', sa.String(length=200), nullable=True),
    sa.Column('detailed_frequency', sa.String(length=200), nullable=True),
    sa.Column('basis', sa.Text(), nullable=True),
    sa.Column('criticality', sa.String(length=40), nullable=True),
    sa.Column('override_rule', sa.Text(), nullable=True),
    sa.Column('status', sa.String(length=60), nullable=False),
    sa.Column('source_id', sa.String(length=80), nullable=True),
    sa.Column('is_synthetic', sa.Boolean(), server_default=sa.false(), nullable=False),
    sa.Column('batch_id', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.ForeignKeyConstraint(['batch_id'], ['import_batches.id'], name=op.f('fk_maintenance_policies_batch_id_import_batches'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['equipment_type_id'], ['equipment_types.id'], name=op.f('fk_maintenance_policies_equipment_type_id_equipment_types'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['operator_id'], ['operators.id'], name=op.f('fk_maintenance_policies_operator_id_operators'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['template_id'], ['checklist_templates.id'], name=op.f('fk_maintenance_policies_template_id_checklist_templates'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_maintenance_policies')),
    sa.UniqueConstraint('source_id', name=op.f('uq_maintenance_policies_source_id'))
    )
    with op.batch_alter_table('maintenance_policies', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_maintenance_policies_batch_id'), ['batch_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_maintenance_policies_equipment_type_id'), ['equipment_type_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_maintenance_policies_is_synthetic'), ['is_synthetic'], unique=False)
        batch_op.create_index(batch_op.f('ix_maintenance_policies_operator_id'), ['operator_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_maintenance_policies_template_id'), ['template_id'], unique=False)

    op.create_table('maintenance_schedules',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('site_id', sa.Integer(), nullable=False),
    sa.Column('asset_id', sa.Integer(), nullable=True),
    sa.Column('due_date', sa.Date(), nullable=True),
    sa.Column('maintenance_type', sa.String(length=60), nullable=True),
    sa.Column('status', sa.String(length=60), nullable=False),
    sa.Column('source_id', sa.String(length=80), nullable=True),
    sa.Column('is_synthetic', sa.Boolean(), server_default=sa.false(), nullable=False),
    sa.Column('batch_id', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.ForeignKeyConstraint(['asset_id'], ['assets.id'], name=op.f('fk_maintenance_schedules_asset_id_assets'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['batch_id'], ['import_batches.id'], name=op.f('fk_maintenance_schedules_batch_id_import_batches'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['site_id'], ['sites.id'], name=op.f('fk_maintenance_schedules_site_id_sites'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_maintenance_schedules')),
    sa.UniqueConstraint('source_id', name=op.f('uq_maintenance_schedules_source_id'))
    )
    with op.batch_alter_table('maintenance_schedules', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_maintenance_schedules_asset_id'), ['asset_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_maintenance_schedules_batch_id'), ['batch_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_maintenance_schedules_due_date'), ['due_date'], unique=False)
        batch_op.create_index(batch_op.f('ix_maintenance_schedules_is_synthetic'), ['is_synthetic'], unique=False)
        batch_op.create_index(batch_op.f('ix_maintenance_schedules_site_id'), ['site_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_maintenance_schedules_status'), ['status'], unique=False)

    op.create_table('manual_maintenance_entries',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('site_id', sa.Integer(), nullable=False),
    sa.Column('asset_id', sa.Integer(), nullable=True),
    sa.Column('technician_id', sa.Integer(), nullable=True),
    sa.Column('entered_by', sa.String(length=120), nullable=True),
    sa.Column('entry_date', sa.Date(), nullable=True),
    sa.Column('activity', sa.String(length=200), nullable=True),
    sa.Column('details', sa.Text(), nullable=True),
    sa.Column('status', sa.String(length=60), nullable=False),
    sa.Column('source_id', sa.String(length=80), nullable=True),
    sa.Column('is_synthetic', sa.Boolean(), server_default=sa.false(), nullable=False),
    sa.Column('batch_id', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.ForeignKeyConstraint(['asset_id'], ['assets.id'], name=op.f('fk_manual_maintenance_entries_asset_id_assets'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['batch_id'], ['import_batches.id'], name=op.f('fk_manual_maintenance_entries_batch_id_import_batches'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['site_id'], ['sites.id'], name=op.f('fk_manual_maintenance_entries_site_id_sites'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['technician_id'], ['maintenance_technicians.id'], name=op.f('fk_manual_maintenance_entries_technician_id_maintenance_technicians'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_manual_maintenance_entries')),
    sa.UniqueConstraint('source_id', name=op.f('uq_manual_maintenance_entries_source_id'))
    )
    with op.batch_alter_table('manual_maintenance_entries', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_manual_maintenance_entries_asset_id'), ['asset_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_manual_maintenance_entries_batch_id'), ['batch_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_manual_maintenance_entries_is_synthetic'), ['is_synthetic'], unique=False)
        batch_op.create_index(batch_op.f('ix_manual_maintenance_entries_site_id'), ['site_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_manual_maintenance_entries_status'), ['status'], unique=False)
        batch_op.create_index(batch_op.f('ix_manual_maintenance_entries_technician_id'), ['technician_id'], unique=False)

    op.create_table('work_orders',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('schedule_id', sa.Integer(), nullable=True),
    sa.Column('site_id', sa.Integer(), nullable=False),
    sa.Column('asset_id', sa.Integer(), nullable=True),
    sa.Column('technician_id', sa.Integer(), nullable=True),
    sa.Column('work_type', sa.String(length=60), nullable=True),
    sa.Column('priority', sa.String(length=20), nullable=True),
    sa.Column('planned_date', sa.Date(), nullable=True),
    sa.Column('status', sa.String(length=60), nullable=False),
    sa.Column('source_id', sa.String(length=80), nullable=True),
    sa.Column('is_synthetic', sa.Boolean(), server_default=sa.false(), nullable=False),
    sa.Column('batch_id', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.ForeignKeyConstraint(['asset_id'], ['assets.id'], name=op.f('fk_work_orders_asset_id_assets'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['batch_id'], ['import_batches.id'], name=op.f('fk_work_orders_batch_id_import_batches'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['schedule_id'], ['maintenance_schedules.id'], name=op.f('fk_work_orders_schedule_id_maintenance_schedules'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['site_id'], ['sites.id'], name=op.f('fk_work_orders_site_id_sites'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['technician_id'], ['maintenance_technicians.id'], name=op.f('fk_work_orders_technician_id_maintenance_technicians'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_work_orders')),
    sa.UniqueConstraint('source_id', name=op.f('uq_work_orders_source_id'))
    )
    with op.batch_alter_table('work_orders', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_work_orders_asset_id'), ['asset_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_work_orders_batch_id'), ['batch_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_work_orders_is_synthetic'), ['is_synthetic'], unique=False)
        batch_op.create_index(batch_op.f('ix_work_orders_planned_date'), ['planned_date'], unique=False)
        batch_op.create_index(batch_op.f('ix_work_orders_schedule_id'), ['schedule_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_work_orders_site_id'), ['site_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_work_orders_status'), ['status'], unique=False)
        batch_op.create_index(batch_op.f('ix_work_orders_technician_id'), ['technician_id'], unique=False)

    op.create_table('inspection_runs',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('work_order_id', sa.Integer(), nullable=False),
    sa.Column('site_id', sa.Integer(), nullable=False),
    sa.Column('asset_id', sa.Integer(), nullable=True),
    sa.Column('technician_id', sa.Integer(), nullable=True),
    sa.Column('started_at', sa.DateTime(), nullable=True),
    sa.Column('completed_at', sa.DateTime(), nullable=True),
    sa.Column('status', sa.String(length=60), nullable=False),
    sa.Column('comments', sa.Text(), nullable=True),
    sa.Column('source_id', sa.String(length=80), nullable=True),
    sa.Column('is_synthetic', sa.Boolean(), server_default=sa.false(), nullable=False),
    sa.Column('batch_id', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.ForeignKeyConstraint(['asset_id'], ['assets.id'], name=op.f('fk_inspection_runs_asset_id_assets'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['batch_id'], ['import_batches.id'], name=op.f('fk_inspection_runs_batch_id_import_batches'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['site_id'], ['sites.id'], name=op.f('fk_inspection_runs_site_id_sites'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['technician_id'], ['maintenance_technicians.id'], name=op.f('fk_inspection_runs_technician_id_maintenance_technicians'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['work_order_id'], ['work_orders.id'], name=op.f('fk_inspection_runs_work_order_id_work_orders'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_inspection_runs')),
    sa.UniqueConstraint('source_id', name=op.f('uq_inspection_runs_source_id'))
    )
    with op.batch_alter_table('inspection_runs', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_inspection_runs_asset_id'), ['asset_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_inspection_runs_batch_id'), ['batch_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_inspection_runs_is_synthetic'), ['is_synthetic'], unique=False)
        batch_op.create_index(batch_op.f('ix_inspection_runs_site_id'), ['site_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_inspection_runs_status'), ['status'], unique=False)
        batch_op.create_index(batch_op.f('ix_inspection_runs_technician_id'), ['technician_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_inspection_runs_work_order_id'), ['work_order_id'], unique=False)

    op.create_table('defects',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('site_id', sa.Integer(), nullable=False),
    sa.Column('asset_id', sa.Integer(), nullable=True),
    sa.Column('run_id', sa.Integer(), nullable=True),
    sa.Column('severity', sa.String(length=40), nullable=True),
    sa.Column('description', sa.Text(), nullable=True),
    sa.Column('recommended_action', sa.Text(), nullable=True),
    sa.Column('status', sa.String(length=60), nullable=False),
    sa.Column('source_id', sa.String(length=80), nullable=True),
    sa.Column('is_synthetic', sa.Boolean(), server_default=sa.false(), nullable=False),
    sa.Column('batch_id', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.ForeignKeyConstraint(['asset_id'], ['assets.id'], name=op.f('fk_defects_asset_id_assets'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['batch_id'], ['import_batches.id'], name=op.f('fk_defects_batch_id_import_batches'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['run_id'], ['inspection_runs.id'], name=op.f('fk_defects_run_id_inspection_runs'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['site_id'], ['sites.id'], name=op.f('fk_defects_site_id_sites'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_defects')),
    sa.UniqueConstraint('source_id', name=op.f('uq_defects_source_id'))
    )
    with op.batch_alter_table('defects', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_defects_asset_id'), ['asset_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_defects_batch_id'), ['batch_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_defects_is_synthetic'), ['is_synthetic'], unique=False)
        batch_op.create_index(batch_op.f('ix_defects_run_id'), ['run_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_defects_site_id'), ['site_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_defects_status'), ['status'], unique=False)

    op.create_table('evidence_records',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('run_id', sa.Integer(), nullable=False),
    sa.Column('evidence_type', sa.String(length=60), nullable=True),
    sa.Column('file_reference', sa.String(length=500), nullable=True),
    sa.Column('is_placeholder', sa.Boolean(), server_default=sa.false(), nullable=False),
    sa.Column('source_id', sa.String(length=80), nullable=True),
    sa.Column('is_synthetic', sa.Boolean(), server_default=sa.false(), nullable=False),
    sa.Column('batch_id', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.ForeignKeyConstraint(['batch_id'], ['import_batches.id'], name=op.f('fk_evidence_records_batch_id_import_batches'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['run_id'], ['inspection_runs.id'], name=op.f('fk_evidence_records_run_id_inspection_runs'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_evidence_records')),
    sa.UniqueConstraint('source_id', name=op.f('uq_evidence_records_source_id'))
    )
    with op.batch_alter_table('evidence_records', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_evidence_records_batch_id'), ['batch_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_evidence_records_is_synthetic'), ['is_synthetic'], unique=False)
        batch_op.create_index(batch_op.f('ix_evidence_records_run_id'), ['run_id'], unique=False)

    op.create_table('inspection_results',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('run_id', sa.Integer(), nullable=False),
    sa.Column('checklist_item_id', sa.Integer(), nullable=True),
    sa.Column('parameter', sa.String(length=300), nullable=True),
    sa.Column('result', sa.String(length=40), nullable=True),
    sa.Column('measured_value', sa.String(length=120), nullable=True),
    sa.Column('comments', sa.Text(), nullable=True),
    sa.Column('source_id', sa.String(length=80), nullable=True),
    sa.Column('is_synthetic', sa.Boolean(), server_default=sa.false(), nullable=False),
    sa.Column('batch_id', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.ForeignKeyConstraint(['batch_id'], ['import_batches.id'], name=op.f('fk_inspection_results_batch_id_import_batches'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['checklist_item_id'], ['checklist_items.id'], name=op.f('fk_inspection_results_checklist_item_id_checklist_items'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['run_id'], ['inspection_runs.id'], name=op.f('fk_inspection_results_run_id_inspection_runs'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_inspection_results')),
    sa.UniqueConstraint('source_id', name=op.f('uq_inspection_results_source_id'))
    )
    with op.batch_alter_table('inspection_results', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_inspection_results_batch_id'), ['batch_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_inspection_results_checklist_item_id'), ['checklist_item_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_inspection_results_is_synthetic'), ['is_synthetic'], unique=False)
        batch_op.create_index(batch_op.f('ix_inspection_results_run_id'), ['run_id'], unique=False)

    op.create_table('maintenance_reports',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('work_order_id', sa.Integer(), nullable=True),
    sa.Column('run_id', sa.Integer(), nullable=True),
    sa.Column('site_id', sa.Integer(), nullable=False),
    sa.Column('asset_id', sa.Integer(), nullable=True),
    sa.Column('generated_on', sa.Date(), nullable=True),
    sa.Column('summary', sa.Text(), nullable=True),
    sa.Column('status', sa.String(length=60), nullable=False),
    sa.Column('source_id', sa.String(length=80), nullable=True),
    sa.Column('is_synthetic', sa.Boolean(), server_default=sa.false(), nullable=False),
    sa.Column('batch_id', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.ForeignKeyConstraint(['asset_id'], ['assets.id'], name=op.f('fk_maintenance_reports_asset_id_assets'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['batch_id'], ['import_batches.id'], name=op.f('fk_maintenance_reports_batch_id_import_batches'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['run_id'], ['inspection_runs.id'], name=op.f('fk_maintenance_reports_run_id_inspection_runs'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['site_id'], ['sites.id'], name=op.f('fk_maintenance_reports_site_id_sites'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['work_order_id'], ['work_orders.id'], name=op.f('fk_maintenance_reports_work_order_id_work_orders'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_maintenance_reports')),
    sa.UniqueConstraint('source_id', name=op.f('uq_maintenance_reports_source_id'))
    )
    with op.batch_alter_table('maintenance_reports', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_maintenance_reports_asset_id'), ['asset_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_maintenance_reports_batch_id'), ['batch_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_maintenance_reports_is_synthetic'), ['is_synthetic'], unique=False)
        batch_op.create_index(batch_op.f('ix_maintenance_reports_run_id'), ['run_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_maintenance_reports_site_id'), ['site_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_maintenance_reports_status'), ['status'], unique=False)
        batch_op.create_index(batch_op.f('ix_maintenance_reports_work_order_id'), ['work_order_id'], unique=False)

    op.create_table('manager_approvals',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('run_id', sa.Integer(), nullable=False),
    sa.Column('manager_id', sa.Integer(), nullable=True),
    sa.Column('decision', sa.String(length=40), nullable=False),
    sa.Column('decided_at', sa.DateTime(), nullable=True),
    sa.Column('comments', sa.Text(), nullable=True),
    sa.Column('source_id', sa.String(length=80), nullable=True),
    sa.Column('is_synthetic', sa.Boolean(), server_default=sa.false(), nullable=False),
    sa.Column('batch_id', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.ForeignKeyConstraint(['batch_id'], ['import_batches.id'], name=op.f('fk_manager_approvals_batch_id_import_batches'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['manager_id'], ['maintenance_managers.id'], name=op.f('fk_manager_approvals_manager_id_maintenance_managers'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['run_id'], ['inspection_runs.id'], name=op.f('fk_manager_approvals_run_id_inspection_runs'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_manager_approvals')),
    sa.UniqueConstraint('source_id', name=op.f('uq_manager_approvals_source_id'))
    )
    with op.batch_alter_table('manager_approvals', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_manager_approvals_batch_id'), ['batch_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_manager_approvals_decision'), ['decision'], unique=False)
        batch_op.create_index(batch_op.f('ix_manager_approvals_is_synthetic'), ['is_synthetic'], unique=False)
        batch_op.create_index(batch_op.f('ix_manager_approvals_manager_id'), ['manager_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_manager_approvals_run_id'), ['run_id'], unique=False)

    op.create_table('corrective_actions',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('defect_id', sa.Integer(), nullable=False),
    sa.Column('technician_id', sa.Integer(), nullable=True),
    sa.Column('target_date', sa.Date(), nullable=True),
    sa.Column('status', sa.String(length=60), nullable=False),
    sa.Column('source_id', sa.String(length=80), nullable=True),
    sa.Column('is_synthetic', sa.Boolean(), server_default=sa.false(), nullable=False),
    sa.Column('batch_id', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.ForeignKeyConstraint(['batch_id'], ['import_batches.id'], name=op.f('fk_corrective_actions_batch_id_import_batches'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['defect_id'], ['defects.id'], name=op.f('fk_corrective_actions_defect_id_defects'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['technician_id'], ['maintenance_technicians.id'], name=op.f('fk_corrective_actions_technician_id_maintenance_technicians'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_corrective_actions')),
    sa.UniqueConstraint('source_id', name=op.f('uq_corrective_actions_source_id'))
    )
    with op.batch_alter_table('corrective_actions', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_corrective_actions_batch_id'), ['batch_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_corrective_actions_defect_id'), ['defect_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_corrective_actions_is_synthetic'), ['is_synthetic'], unique=False)
        batch_op.create_index(batch_op.f('ix_corrective_actions_status'), ['status'], unique=False)
        batch_op.create_index(batch_op.f('ix_corrective_actions_technician_id'), ['technician_id'], unique=False)

    # Plain ADD COLUMN: the assets table is not rebuilt and its rows are not rewritten.
    op.add_column('assets', sa.Column('is_synthetic', sa.Boolean(), server_default=sa.false(), nullable=False))
    op.create_index(op.f('ix_assets_is_synthetic'), 'assets', ['is_synthetic'], unique=False)



def downgrade() -> None:
    with op.batch_alter_table('corrective_actions', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_corrective_actions_technician_id'))
        batch_op.drop_index(batch_op.f('ix_corrective_actions_status'))
        batch_op.drop_index(batch_op.f('ix_corrective_actions_is_synthetic'))
        batch_op.drop_index(batch_op.f('ix_corrective_actions_defect_id'))
        batch_op.drop_index(batch_op.f('ix_corrective_actions_batch_id'))

    op.drop_table('corrective_actions')
    with op.batch_alter_table('manager_approvals', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_manager_approvals_run_id'))
        batch_op.drop_index(batch_op.f('ix_manager_approvals_manager_id'))
        batch_op.drop_index(batch_op.f('ix_manager_approvals_is_synthetic'))
        batch_op.drop_index(batch_op.f('ix_manager_approvals_decision'))
        batch_op.drop_index(batch_op.f('ix_manager_approvals_batch_id'))

    op.drop_table('manager_approvals')
    with op.batch_alter_table('maintenance_reports', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_maintenance_reports_work_order_id'))
        batch_op.drop_index(batch_op.f('ix_maintenance_reports_status'))
        batch_op.drop_index(batch_op.f('ix_maintenance_reports_site_id'))
        batch_op.drop_index(batch_op.f('ix_maintenance_reports_run_id'))
        batch_op.drop_index(batch_op.f('ix_maintenance_reports_is_synthetic'))
        batch_op.drop_index(batch_op.f('ix_maintenance_reports_batch_id'))
        batch_op.drop_index(batch_op.f('ix_maintenance_reports_asset_id'))

    op.drop_table('maintenance_reports')
    with op.batch_alter_table('inspection_results', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_inspection_results_run_id'))
        batch_op.drop_index(batch_op.f('ix_inspection_results_is_synthetic'))
        batch_op.drop_index(batch_op.f('ix_inspection_results_checklist_item_id'))
        batch_op.drop_index(batch_op.f('ix_inspection_results_batch_id'))

    op.drop_table('inspection_results')
    with op.batch_alter_table('evidence_records', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_evidence_records_run_id'))
        batch_op.drop_index(batch_op.f('ix_evidence_records_is_synthetic'))
        batch_op.drop_index(batch_op.f('ix_evidence_records_batch_id'))

    op.drop_table('evidence_records')
    with op.batch_alter_table('defects', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_defects_status'))
        batch_op.drop_index(batch_op.f('ix_defects_site_id'))
        batch_op.drop_index(batch_op.f('ix_defects_run_id'))
        batch_op.drop_index(batch_op.f('ix_defects_is_synthetic'))
        batch_op.drop_index(batch_op.f('ix_defects_batch_id'))
        batch_op.drop_index(batch_op.f('ix_defects_asset_id'))

    op.drop_table('defects')
    with op.batch_alter_table('inspection_runs', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_inspection_runs_work_order_id'))
        batch_op.drop_index(batch_op.f('ix_inspection_runs_technician_id'))
        batch_op.drop_index(batch_op.f('ix_inspection_runs_status'))
        batch_op.drop_index(batch_op.f('ix_inspection_runs_site_id'))
        batch_op.drop_index(batch_op.f('ix_inspection_runs_is_synthetic'))
        batch_op.drop_index(batch_op.f('ix_inspection_runs_batch_id'))
        batch_op.drop_index(batch_op.f('ix_inspection_runs_asset_id'))

    op.drop_table('inspection_runs')
    with op.batch_alter_table('work_orders', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_work_orders_technician_id'))
        batch_op.drop_index(batch_op.f('ix_work_orders_status'))
        batch_op.drop_index(batch_op.f('ix_work_orders_site_id'))
        batch_op.drop_index(batch_op.f('ix_work_orders_schedule_id'))
        batch_op.drop_index(batch_op.f('ix_work_orders_planned_date'))
        batch_op.drop_index(batch_op.f('ix_work_orders_is_synthetic'))
        batch_op.drop_index(batch_op.f('ix_work_orders_batch_id'))
        batch_op.drop_index(batch_op.f('ix_work_orders_asset_id'))

    op.drop_table('work_orders')
    with op.batch_alter_table('manual_maintenance_entries', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_manual_maintenance_entries_technician_id'))
        batch_op.drop_index(batch_op.f('ix_manual_maintenance_entries_status'))
        batch_op.drop_index(batch_op.f('ix_manual_maintenance_entries_site_id'))
        batch_op.drop_index(batch_op.f('ix_manual_maintenance_entries_is_synthetic'))
        batch_op.drop_index(batch_op.f('ix_manual_maintenance_entries_batch_id'))
        batch_op.drop_index(batch_op.f('ix_manual_maintenance_entries_asset_id'))

    op.drop_table('manual_maintenance_entries')
    with op.batch_alter_table('maintenance_schedules', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_maintenance_schedules_status'))
        batch_op.drop_index(batch_op.f('ix_maintenance_schedules_site_id'))
        batch_op.drop_index(batch_op.f('ix_maintenance_schedules_is_synthetic'))
        batch_op.drop_index(batch_op.f('ix_maintenance_schedules_due_date'))
        batch_op.drop_index(batch_op.f('ix_maintenance_schedules_batch_id'))
        batch_op.drop_index(batch_op.f('ix_maintenance_schedules_asset_id'))

    op.drop_table('maintenance_schedules')
    with op.batch_alter_table('maintenance_policies', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_maintenance_policies_template_id'))
        batch_op.drop_index(batch_op.f('ix_maintenance_policies_operator_id'))
        batch_op.drop_index(batch_op.f('ix_maintenance_policies_is_synthetic'))
        batch_op.drop_index(batch_op.f('ix_maintenance_policies_equipment_type_id'))
        batch_op.drop_index(batch_op.f('ix_maintenance_policies_batch_id'))

    op.drop_table('maintenance_policies')
    with op.batch_alter_table('checklist_items', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_checklist_items_template_id'))
        batch_op.drop_index(batch_op.f('ix_checklist_items_is_synthetic'))
        batch_op.drop_index(batch_op.f('ix_checklist_items_batch_id'))

    op.drop_table('checklist_items')
    with op.batch_alter_table('maintenance_technicians', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_maintenance_technicians_operator_id'))
        batch_op.drop_index(batch_op.f('ix_maintenance_technicians_is_synthetic'))
        batch_op.drop_index(batch_op.f('ix_maintenance_technicians_batch_id'))

    op.drop_table('maintenance_technicians')
    with op.batch_alter_table('maintenance_managers', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_maintenance_managers_operator_id'))
        batch_op.drop_index(batch_op.f('ix_maintenance_managers_is_synthetic'))
        batch_op.drop_index(batch_op.f('ix_maintenance_managers_batch_id'))

    op.drop_table('maintenance_managers')
    with op.batch_alter_table('maintenance_frequency_references', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_maintenance_frequency_references_is_synthetic'))
        batch_op.drop_index(batch_op.f('ix_maintenance_frequency_references_batch_id'))

    op.drop_table('maintenance_frequency_references')
    with op.batch_alter_table('checklist_templates', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_checklist_templates_is_synthetic'))
        batch_op.drop_index(batch_op.f('ix_checklist_templates_equipment_type_id'))
        batch_op.drop_index(batch_op.f('ix_checklist_templates_batch_id'))

    op.drop_table('checklist_templates')

    # Generated demonstration assets must not survive as ordinary assets once the flag is gone.
    op.execute("DELETE FROM assets WHERE is_synthetic")
    op.drop_index(op.f('ix_assets_is_synthetic'), table_name='assets')
    with op.batch_alter_table('assets', schema=None) as batch_op:
        batch_op.drop_column('is_synthetic')
