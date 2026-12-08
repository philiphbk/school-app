"""Baseline: empty schema before the school data model

Revision ID: 0001
Revises:
Create Date: 2026-12-08

This revision creates alembic_version so every environment starts from a
known, versioned state. School tables arrive in later revisions.
"""
from collections.abc import Sequence

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
