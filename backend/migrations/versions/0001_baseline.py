"""Baseline: an empty schema under migration control.

Revision ID: 0001
Revises:
Create Date: 2026-12-09
"""
from __future__ import annotations

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # No tables yet. This revision only puts the database under Alembic's control (the alembic_version table).
    pass


def downgrade() -> None:
    pass
