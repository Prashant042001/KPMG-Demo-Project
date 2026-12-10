"""Maintenance workflows: users and roles, audit trail, assignments, uploaded evidence, duplicate resolution.

* 5 new tables: app_users, audit_events, work_order_assignments, evidence_files, asset_match_candidates.
* New nullable (or defaulted) columns on 9 maintenance tables, for the work the application records itself:
  descriptions, dates, owners, checklist versions and response types.

Additive only. Every existing table is extended with plain ADD COLUMN: none is dropped or rebuilt, no existing column
is altered and no existing row is changed. Added columns that point at another table are plain integers for that
reason (SQLite cannot add or remove a foreign key without rebuilding the table); the application checks them.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-10
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = '0005'
down_revision = '0004'
branch_labels = None
depends_on = None

_NOW = sa.text('(CURRENT_TIMESTAMP)')
_DATETIME = sa.DateTime(timezone=False)

# table -> columns added to it, in order.
ADDED = {
    'maintenance_technicians': [
        sa.Column('skills', sa.Text(), nullable=True),
        sa.Column('is_active', sa.Boolean(), server_default=sa.true(), nullable=False),
    ],
    'checklist_templates': [
        sa.Column('version', sa.Integer(), server_default='1', nullable=False),
        sa.Column('effective_from', sa.Date(), nullable=True),
        sa.Column('effective_to', sa.Date(), nullable=True),
    ],
    'checklist_items': [
        sa.Column('response_type', sa.String(length=20), server_default='pass_fail', nullable=False),
        sa.Column('is_mandatory', sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column('unit', sa.String(length=40), nullable=True),
        sa.Column('instructions', sa.Text(), nullable=True),
        sa.Column('is_active', sa.Boolean(), server_default=sa.true(), nullable=False),
    ],
    'maintenance_policies': [
        sa.Column('frequency', sa.String(length=20), nullable=True),
        sa.Column('lead_days', sa.Integer(), nullable=True),
    ],
    'maintenance_schedules': [
        sa.Column('frequency', sa.String(length=20), nullable=True),
        sa.Column('policy_id', sa.Integer(), nullable=True),
        sa.Column('technician_id', sa.Integer(), nullable=True),
        sa.Column('last_completed_on', sa.Date(), nullable=True),
        sa.Column('note', sa.Text(), nullable=True),
    ],
    'work_orders': [
        sa.Column('template_id', sa.Integer(), nullable=True),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('due_date', sa.Date(), nullable=True),
        sa.Column('started_at', _DATETIME, nullable=True),
        sa.Column('completed_at', _DATETIME, nullable=True),
        sa.Column('remarks', sa.Text(), nullable=True),
        sa.Column('created_by_name', sa.String(length=200), nullable=True),
    ],
    'defects': [
        sa.Column('result_id', sa.Integer(), nullable=True),
        sa.Column('owner_technician_id', sa.Integer(), nullable=True),
        sa.Column('identified_on', sa.Date(), nullable=True),
        sa.Column('target_date', sa.Date(), nullable=True),
        sa.Column('escalated', sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column('closure_note', sa.Text(), nullable=True),
        sa.Column('closed_at', _DATETIME, nullable=True),
    ],
    'corrective_actions': [
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('progress_note', sa.Text(), nullable=True),
        sa.Column('completed_at', _DATETIME, nullable=True),
        sa.Column('verified_by_name', sa.String(length=200), nullable=True),
        sa.Column('verified_at', _DATETIME, nullable=True),
    ],
    'manager_approvals': [
        sa.Column('submitted_by_name', sa.String(length=200), nullable=True),
        sa.Column('submitted_at', _DATETIME, nullable=True),
        sa.Column('rejection_reason', sa.Text(), nullable=True),
    ],
}


def upgrade() -> None:
    op.create_table('app_users',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('operator_id', sa.Integer(), nullable=True),
    sa.Column('name', sa.String(length=200), nullable=False),
    sa.Column('role', sa.String(length=20), nullable=False),
    sa.Column('technician_id', sa.Integer(), nullable=True),
    sa.Column('manager_id', sa.Integer(), nullable=True),
    sa.Column('is_active', sa.Boolean(), server_default=sa.true(), nullable=False),
    sa.Column('is_synthetic', sa.Boolean(), server_default=sa.false(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
    sa.ForeignKeyConstraint(['manager_id'], ['maintenance_managers.id'], name=op.f('fk_app_users_manager_id_maintenance_managers'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['operator_id'], ['operators.id'], name=op.f('fk_app_users_operator_id_operators'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['technician_id'], ['maintenance_technicians.id'], name=op.f('fk_app_users_technician_id_maintenance_technicians'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_app_users'))
    )
    op.create_index(op.f('ix_app_users_manager_id'), 'app_users', ['manager_id'], unique=False)
    op.create_index(op.f('ix_app_users_operator_id'), 'app_users', ['operator_id'], unique=False)
    op.create_index(op.f('ix_app_users_role'), 'app_users', ['role'], unique=False)
    op.create_index(op.f('ix_app_users_technician_id'), 'app_users', ['technician_id'], unique=False)

    op.create_table('audit_events',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('entity_type', sa.String(length=40), nullable=False),
    sa.Column('entity_id', sa.Integer(), nullable=False),
    sa.Column('action', sa.String(length=60), nullable=False),
    sa.Column('from_value', sa.String(length=200), nullable=True),
    sa.Column('to_value', sa.String(length=200), nullable=True),
    sa.Column('user_id', sa.Integer(), nullable=True),
    sa.Column('user_name', sa.String(length=200), nullable=True),
    sa.Column('user_role', sa.String(length=20), nullable=True),
    sa.Column('comment', sa.Text(), nullable=True),
    sa.Column('details', sa.JSON(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['app_users.id'], name=op.f('fk_audit_events_user_id_app_users'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_audit_events'))
    )
    op.create_index('ix_audit_events_entity', 'audit_events', ['entity_type', 'entity_id'], unique=False)
    op.create_index(op.f('ix_audit_events_user_id'), 'audit_events', ['user_id'], unique=False)

    op.create_table('work_order_assignments',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('work_order_id', sa.Integer(), nullable=False),
    sa.Column('technician_id', sa.Integer(), nullable=True),
    sa.Column('previous_technician_id', sa.Integer(), nullable=True),
    sa.Column('assigned_by_name', sa.String(length=200), nullable=True),
    sa.Column('reason', sa.Text(), nullable=True),
    sa.Column('assigned_at', sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
    sa.ForeignKeyConstraint(['previous_technician_id'], ['maintenance_technicians.id'], name=op.f('fk_work_order_assignments_previous_technician_id_maintenance_technicians'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['technician_id'], ['maintenance_technicians.id'], name=op.f('fk_work_order_assignments_technician_id_maintenance_technicians'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['work_order_id'], ['work_orders.id'], name=op.f('fk_work_order_assignments_work_order_id_work_orders'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_work_order_assignments'))
    )
    op.create_index(op.f('ix_work_order_assignments_technician_id'), 'work_order_assignments', ['technician_id'], unique=False)
    op.create_index(op.f('ix_work_order_assignments_work_order_id'), 'work_order_assignments', ['work_order_id'], unique=False)

    op.create_table('evidence_files',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('entity_type', sa.String(length=40), nullable=False),
    sa.Column('entity_id', sa.Integer(), nullable=False),
    sa.Column('work_order_id', sa.Integer(), nullable=True),
    sa.Column('category', sa.String(length=40), nullable=False),
    sa.Column('original_name', sa.String(length=255), nullable=False),
    sa.Column('stored_name', sa.String(length=120), nullable=False),
    sa.Column('content_type', sa.String(length=120), nullable=False),
    sa.Column('size_bytes', sa.Integer(), nullable=False),
    sa.Column('sha256', sa.String(length=64), nullable=False),
    sa.Column('note', sa.Text(), nullable=True),
    sa.Column('uploaded_by_name', sa.String(length=200), nullable=True),
    sa.Column('is_synthetic', sa.Boolean(), server_default=sa.false(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
    sa.ForeignKeyConstraint(['work_order_id'], ['work_orders.id'], name=op.f('fk_evidence_files_work_order_id_work_orders'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_evidence_files')),
    sa.UniqueConstraint('stored_name', name=op.f('uq_evidence_files_stored_name'))
    )
    op.create_index('ix_evidence_files_entity', 'evidence_files', ['entity_type', 'entity_id'], unique=False)
    op.create_index(op.f('ix_evidence_files_work_order_id'), 'evidence_files', ['work_order_id'], unique=False)

    op.create_table('asset_match_candidates',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('asset_id', sa.Integer(), nullable=False),
    sa.Column('candidate_asset_id', sa.Integer(), nullable=True),
    sa.Column('rule', sa.String(length=80), nullable=False),
    sa.Column('outcome', sa.String(length=40), nullable=False),
    sa.Column('basis', sa.Text(), nullable=True),
    sa.Column('evidence_type', sa.String(length=60), nullable=True),
    sa.Column('evidence_reference', sa.Text(), nullable=True),
    sa.Column('reviewed_by_name', sa.String(length=200), nullable=True),
    sa.Column('reviewed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
    sa.ForeignKeyConstraint(['asset_id'], ['assets.id'], name=op.f('fk_asset_match_candidates_asset_id_assets'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['candidate_asset_id'], ['assets.id'], name=op.f('fk_asset_match_candidates_candidate_asset_id_assets'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_asset_match_candidates')),
    sa.UniqueConstraint('asset_id', 'candidate_asset_id', name='uq_asset_match_candidates_asset_id')
    )
    op.create_index(op.f('ix_asset_match_candidates_asset_id'), 'asset_match_candidates', ['asset_id'], unique=False)
    op.create_index(op.f('ix_asset_match_candidates_candidate_asset_id'), 'asset_match_candidates', ['candidate_asset_id'], unique=False)
    op.create_index(op.f('ix_asset_match_candidates_outcome'), 'asset_match_candidates', ['outcome'], unique=False)

    # Plain ADD COLUMN: no table is rebuilt and no row is rewritten.
    for table, columns in ADDED.items():
        for column in columns:
            op.add_column(table, column._copy())


def downgrade() -> None:
    # Plain DROP COLUMN (SQLite 3.35 or later), newest first: again no table is rebuilt.
    for table, columns in reversed(ADDED.items()):
        for column in reversed(columns):
            op.execute(f'ALTER TABLE {table} DROP COLUMN {column.name}')

    for table in ('asset_match_candidates', 'evidence_files', 'work_order_assignments', 'audit_events', 'app_users'):
        op.drop_table(table)
