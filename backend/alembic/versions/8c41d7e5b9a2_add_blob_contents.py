"""add blob_contents (database copy of uploaded files)

Revision ID: 8c41d7e5b9a2
Revises: 2fa3d5bc42c5
Create Date: 2026-12-13 20:45:00
"""

from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


revision: str = "8c41d7e5b9a2"
down_revision: Union[str, None] = "2fa3d5bc42c5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "blob_contents",
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("data", sa.LargeBinary(), nullable=False),
        sa.PrimaryKeyConstraint("sha256"),
    )


def downgrade() -> None:
    op.drop_table("blob_contents")
