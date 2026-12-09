"""Inventory import support: source coordinates, verification, site attributes, import history and issue queue.

* sites: source_latitude / source_longitude (as supplied), coordinate_status, antenna_count, attributes,
  source_values, is_verified / verified_at.
* assets: source_values, is_verified / verified_at.
* import_batches: one row per import run. import_issues: the reconciliation and exception queue.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-09
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None


def _json() -> sa.types.TypeEngine:
    return sa.JSON().with_variant(postgresql.JSONB(), 'postgresql')


def _timestamp(name: str) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False)


def upgrade() -> None:
    with op.batch_alter_table('sites', schema=None) as batch_op:
        batch_op.add_column(sa.Column('source_latitude', sa.Float(), nullable=True))
        batch_op.add_column(sa.Column('source_longitude', sa.Float(), nullable=True))
        batch_op.add_column(sa.Column('coordinate_status', sa.Enum('original', 'corrected', 'needs_confirmation', name='coordinate_status', native_enum=False, create_constraint=True, length=32), nullable=True))
        batch_op.add_column(sa.Column('antenna_count', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('attributes', _json(), nullable=True))
        batch_op.add_column(sa.Column('source_values', _json(), nullable=True))
        batch_op.add_column(sa.Column('is_verified', sa.Boolean(), server_default=sa.false(), nullable=False))
        batch_op.add_column(sa.Column('verified_at', sa.DateTime(timezone=True), nullable=True))
        batch_op.create_check_constraint('antenna_count_not_negative', 'antenna_count IS NULL OR antenna_count >= 0')

    with op.batch_alter_table('assets', schema=None) as batch_op:
        batch_op.add_column(sa.Column('source_values', _json(), nullable=True))
        batch_op.add_column(sa.Column('is_verified', sa.Boolean(), server_default=sa.false(), nullable=False))
        batch_op.add_column(sa.Column('verified_at', sa.DateTime(timezone=True), nullable=True))

    op.create_table('import_batches',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('operator_id', sa.Integer(), nullable=True),
    sa.Column('profile', sa.String(length=80), nullable=False),
    sa.Column('fingerprint', sa.String(length=64), nullable=False),
    sa.Column('source_files', _json(), server_default='[]', nullable=False),
    sa.Column('status', sa.Enum('running', 'completed', 'failed', name='import_status', native_enum=False, create_constraint=True, length=32), server_default='running', nullable=False),
    _timestamp('started_at'),
    sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('counts', _json(), nullable=True),
    sa.Column('message', sa.Text(), nullable=True),
    sa.ForeignKeyConstraint(['operator_id'], ['operators.id'], name=op.f('fk_import_batches_operator_id_operators'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_import_batches'))
    )
    with op.batch_alter_table('import_batches', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_import_batches_fingerprint'), ['fingerprint'], unique=False)
        batch_op.create_index(batch_op.f('ix_import_batches_operator_id'), ['operator_id'], unique=False)

    op.create_table('import_issues',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('issue_key', sa.String(length=64), nullable=False),
    sa.Column('batch_id', sa.Integer(), nullable=False),
    sa.Column('last_batch_id', sa.Integer(), nullable=False),
    sa.Column('site_id', sa.Integer(), nullable=True),
    sa.Column('category', sa.String(length=40), nullable=False),
    sa.Column('code', sa.String(length=60), nullable=False),
    sa.Column('severity', sa.Enum('review', 'notice', name='issue_severity', native_enum=False, create_constraint=True, length=32), nullable=False),
    sa.Column('status', sa.Enum('open', 'resolved', 'ignored', name='issue_status', native_enum=False, create_constraint=True, length=32), server_default='open', nullable=False),
    sa.Column('subject', sa.String(length=200), nullable=True),
    sa.Column('message', sa.Text(), nullable=False),
    sa.Column('details', _json(), nullable=True),
    sa.Column('resolution', sa.Text(), nullable=True),
    sa.Column('resolved_at', sa.DateTime(timezone=True), nullable=True),
    _timestamp('created_at'),
    _timestamp('updated_at'),
    sa.Column('source_file', sa.String(length=255), nullable=True),
    sa.Column('source_sheet', sa.String(length=120), nullable=True),
    sa.Column('source_row', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['batch_id'], ['import_batches.id'], name=op.f('fk_import_issues_batch_id_import_batches'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['last_batch_id'], ['import_batches.id'], name=op.f('fk_import_issues_last_batch_id_import_batches'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['site_id'], ['sites.id'], name=op.f('fk_import_issues_site_id_sites'), ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_import_issues')),
    sa.UniqueConstraint('issue_key', name=op.f('uq_import_issues_issue_key'))
    )
    with op.batch_alter_table('import_issues', schema=None) as batch_op:
        for column in ('batch_id', 'last_batch_id', 'site_id', 'category', 'code', 'status'):
            batch_op.create_index(batch_op.f(f'ix_import_issues_{column}'), [column], unique=False)


def downgrade() -> None:
    op.drop_table('import_issues')
    op.drop_table('import_batches')

    with op.batch_alter_table('assets', schema=None) as batch_op:
        batch_op.drop_column('verified_at')
        batch_op.drop_column('is_verified')
        batch_op.drop_column('source_values')

    with op.batch_alter_table('sites', schema=None) as batch_op:
        batch_op.drop_constraint('antenna_count_not_negative', type_='check')
        batch_op.drop_constraint('coordinate_status', type_='check')
        for column in ('verified_at', 'is_verified', 'source_values', 'attributes', 'antenna_count',
                       'coordinate_status', 'source_longitude', 'source_latitude'):
            batch_op.drop_column(column)
