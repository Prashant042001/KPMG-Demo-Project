"""Network inventory: operators, regions, sites, technologies, equipment types, attribute definitions and assets.

Also inserts the three infrastructure categories. Equipment types and their attribute definitions are reference
data loaded by ``python -m app.inventory.seed`` from config/seed/inventory_reference.json, not by this migration.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-09
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('infrastructure_categories',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('code', sa.String(length=40), nullable=False),
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('description', sa.String(length=500), nullable=True),
    sa.Column('sort_order', sa.Integer(), server_default='0', nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_infrastructure_categories')),
    sa.UniqueConstraint('code', name=op.f('uq_infrastructure_categories_code')),
    sa.UniqueConstraint('name', name=op.f('uq_infrastructure_categories_name'))
    )
    op.create_table('operators',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('code', sa.String(length=32), nullable=False),
    sa.Column('name', sa.String(length=200), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_operators')),
    sa.UniqueConstraint('code', name=op.f('uq_operators_code'))
    )
    op.create_table('equipment_types',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('category_id', sa.Integer(), nullable=False),
    sa.Column('code', sa.String(length=60), nullable=False),
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('description', sa.String(length=500), nullable=True),
    sa.Column('is_active', sa.Boolean(), server_default=sa.true(), nullable=False),
    sa.Column('sort_order', sa.Integer(), server_default='0', nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.ForeignKeyConstraint(['category_id'], ['infrastructure_categories.id'], name=op.f('fk_equipment_types_category_id_infrastructure_categories'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_equipment_types')),
    sa.UniqueConstraint('code', name=op.f('uq_equipment_types_code')),
    sa.UniqueConstraint('name', name=op.f('uq_equipment_types_name'))
    )
    with op.batch_alter_table('equipment_types', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_equipment_types_category_id'), ['category_id'], unique=False)

    op.create_table('regions',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('operator_id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.ForeignKeyConstraint(['operator_id'], ['operators.id'], name=op.f('fk_regions_operator_id_operators'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_regions')),
    sa.UniqueConstraint('id', 'operator_id', name='uq_regions_id_operator_id'),
    sa.UniqueConstraint('operator_id', 'name', name='uq_regions_operator_id_name')
    )
    with op.batch_alter_table('regions', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_regions_operator_id'), ['operator_id'], unique=False)

    op.create_table('equipment_type_attributes',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('equipment_type_id', sa.Integer(), nullable=False),
    sa.Column('key', sa.String(length=64), nullable=False),
    sa.Column('label', sa.String(length=120), nullable=False),
    sa.Column('data_type', sa.Enum('text', 'integer', 'number', 'boolean', 'date', 'choice', name='attribute_type', native_enum=False, create_constraint=True, length=32), nullable=False),
    sa.Column('unit', sa.String(length=20), nullable=True),
    sa.Column('is_required', sa.Boolean(), server_default=sa.false(), nullable=False),
    sa.Column('min_value', sa.Float(), nullable=True),
    sa.Column('max_value', sa.Float(), nullable=True),
    sa.Column('choices', sa.JSON().with_variant(postgresql.JSONB(), 'postgresql'), nullable=True),
    sa.Column('description', sa.String(length=500), nullable=True),
    sa.Column('sort_order', sa.Integer(), server_default='0', nullable=False),
    sa.CheckConstraint('min_value IS NULL OR max_value IS NULL OR min_value <= max_value', name=op.f('ck_equipment_type_attributes_value_range')),
    sa.ForeignKeyConstraint(['equipment_type_id'], ['equipment_types.id'], name=op.f('fk_equipment_type_attributes_equipment_type_id_equipment_types'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_equipment_type_attributes')),
    sa.UniqueConstraint('equipment_type_id', 'key', name='uq_equipment_type_attributes_equipment_type_id_key')
    )
    with op.batch_alter_table('equipment_type_attributes', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_equipment_type_attributes_equipment_type_id'), ['equipment_type_id'], unique=False)

    op.create_table('sites',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('operator_id', sa.Integer(), nullable=False),
    sa.Column('region_id', sa.Integer(), nullable=True),
    sa.Column('site_code', sa.String(length=64), nullable=False),
    sa.Column('site_key', sa.String(length=64), nullable=False),
    sa.Column('name', sa.String(length=200), nullable=True),
    sa.Column('site_type', sa.String(length=60), nullable=True),
    sa.Column('structure_type', sa.String(length=60), nullable=True),
    sa.Column('latitude', sa.Float(), nullable=True),
    sa.Column('longitude', sa.Float(), nullable=True),
    sa.Column('address', sa.String(length=500), nullable=True),
    sa.Column('locality', sa.String(length=120), nullable=True),
    sa.Column('status', sa.Enum('planned', 'active', 'inactive', 'decommissioned', 'unknown', name='site_status', native_enum=False, create_constraint=True, length=32), server_default='unknown', nullable=False),
    sa.Column('t_number', sa.String(length=32), nullable=True),
    sa.Column('external_ids', sa.JSON().with_variant(postgresql.JSONB(), 'postgresql'), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.Column('source_file', sa.String(length=255), nullable=True),
    sa.Column('source_sheet', sa.String(length=120), nullable=True),
    sa.Column('source_row', sa.Integer(), nullable=True),
    sa.CheckConstraint('(latitude IS NULL) = (longitude IS NULL)', name=op.f('ck_sites_coordinates_paired')),
    sa.CheckConstraint('latitude IS NULL OR latitude BETWEEN -90 AND 90', name=op.f('ck_sites_latitude_range')),
    sa.CheckConstraint('longitude IS NULL OR longitude BETWEEN -180 AND 180', name=op.f('ck_sites_longitude_range')),
    sa.ForeignKeyConstraint(['operator_id'], ['operators.id'], name=op.f('fk_sites_operator_id_operators'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['region_id', 'operator_id'], ['regions.id', 'regions.operator_id'], name='fk_sites_region_id_operator_id_regions', ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_sites')),
    sa.UniqueConstraint('operator_id', 'site_key', name='uq_sites_operator_id_site_key')
    )
    with op.batch_alter_table('sites', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_sites_operator_id'), ['operator_id'], unique=False)
        batch_op.create_index('ix_sites_region_id', ['region_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_sites_t_number'), ['t_number'], unique=False)

    op.create_table('assets',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('site_id', sa.Integer(), nullable=False),
    sa.Column('equipment_type_id', sa.Integer(), nullable=False),
    sa.Column('asset_code', sa.String(length=80), nullable=False),
    sa.Column('manufacturer', sa.String(length=120), nullable=True),
    sa.Column('model', sa.String(length=120), nullable=True),
    sa.Column('serial_number', sa.String(length=120), nullable=True),
    sa.Column('installed_on', sa.Date(), nullable=True),
    sa.Column('status', sa.Enum('planned', 'in_service', 'standby', 'faulty', 'out_of_service', 'decommissioned', 'unknown', name='asset_status', native_enum=False, create_constraint=True, length=32), server_default='unknown', nullable=False),
    sa.Column('condition', sa.Enum('good', 'fair', 'poor', 'critical', 'unknown', name='asset_condition', native_enum=False, create_constraint=True, length=32), server_default='unknown', nullable=False),
    sa.Column('notes', sa.Text(), nullable=True),
    sa.Column('specs', sa.JSON().with_variant(postgresql.JSONB(), 'postgresql'), server_default='{}', nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.Column('source_file', sa.String(length=255), nullable=True),
    sa.Column('source_sheet', sa.String(length=120), nullable=True),
    sa.Column('source_row', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['equipment_type_id'], ['equipment_types.id'], name=op.f('fk_assets_equipment_type_id_equipment_types'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['site_id'], ['sites.id'], name=op.f('fk_assets_site_id_sites'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_assets')),
    sa.UniqueConstraint('site_id', 'asset_code', name='uq_assets_site_id_asset_code')
    )
    with op.batch_alter_table('assets', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_assets_equipment_type_id'), ['equipment_type_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_assets_serial_number'), ['serial_number'], unique=False)
        batch_op.create_index(batch_op.f('ix_assets_site_id'), ['site_id'], unique=False)

    op.create_table('site_technologies',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('site_id', sa.Integer(), nullable=False),
    sa.Column('technology', sa.String(length=16), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.ForeignKeyConstraint(['site_id'], ['sites.id'], name=op.f('fk_site_technologies_site_id_sites'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_site_technologies')),
    sa.UniqueConstraint('site_id', 'technology', name='uq_site_technologies_site_id_technology')
    )
    with op.batch_alter_table('site_technologies', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_site_technologies_site_id'), ['site_id'], unique=False)

    op.create_table('asset_technologies',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('asset_id', sa.Integer(), nullable=False),
    sa.Column('technology', sa.String(length=16), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.ForeignKeyConstraint(['asset_id'], ['assets.id'], name=op.f('fk_asset_technologies_asset_id_assets'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_asset_technologies')),
    sa.UniqueConstraint('asset_id', 'technology', name='uq_asset_technologies_asset_id_technology')
    )
    with op.batch_alter_table('asset_technologies', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_asset_technologies_asset_id'), ['asset_id'], unique=False)

    categories = sa.table(
        'infrastructure_categories',
        sa.column('code', sa.String), sa.column('name', sa.String), sa.column('description', sa.String),
        sa.column('sort_order', sa.Integer),
    )
    op.bulk_insert(categories, [
        {'code': 'active', 'name': 'Active Infrastructure', 'sort_order': 1,
         'description': 'Powered network equipment that carries traffic: radio, baseband, transmission and antennas.'},
        {'code': 'passive', 'name': 'Passive Infrastructure', 'sort_order': 2,
         'description': 'Structures and civil works that carry the equipment: towers, masts, shelters and earthing.'},
        {'code': 'power_environmental', 'name': 'Power & Environmental Infrastructure', 'sort_order': 3,
         'description': 'Power supply, energy storage, cooling and environmental control.'},
    ])


def downgrade() -> None:
    with op.batch_alter_table('asset_technologies', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_asset_technologies_asset_id'))

    op.drop_table('asset_technologies')
    with op.batch_alter_table('site_technologies', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_site_technologies_site_id'))

    op.drop_table('site_technologies')
    with op.batch_alter_table('assets', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_assets_site_id'))
        batch_op.drop_index(batch_op.f('ix_assets_serial_number'))
        batch_op.drop_index(batch_op.f('ix_assets_equipment_type_id'))

    op.drop_table('assets')
    with op.batch_alter_table('sites', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_sites_t_number'))
        batch_op.drop_index('ix_sites_region_id')
        batch_op.drop_index(batch_op.f('ix_sites_operator_id'))

    op.drop_table('sites')
    with op.batch_alter_table('equipment_type_attributes', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_equipment_type_attributes_equipment_type_id'))

    op.drop_table('equipment_type_attributes')
    with op.batch_alter_table('regions', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_regions_operator_id'))

    op.drop_table('regions')
    with op.batch_alter_table('equipment_types', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_equipment_types_category_id'))

    op.drop_table('equipment_types')
    op.drop_table('operators')
    op.drop_table('infrastructure_categories')
