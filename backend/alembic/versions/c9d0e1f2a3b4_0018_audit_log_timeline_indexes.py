"""0018 audit log timeline indexes

Revision ID: c9d0e1f2a3b4
Revises: b8c9d0e1f2a3
Create Date: 2026-12-26 05:00:00.000000

Adds non-destructive composite indexes on ``audit_logs`` so paginated
application timeline lookups and batch view-status queries avoid sequential scans.
"""

from typing import Sequence, Union
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c9d0e1f2a3b4"
down_revision: Union[str, Sequence[str], None] = "b8c9d0e1f2a3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index(
        "ix_audit_entity_created_at",
        "audit_logs",
        ["entity_type", "entity_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_audit_action_entity",
        "audit_logs",
        ["action", "entity_type", "entity_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_audit_action_entity", table_name="audit_logs")
    op.drop_index("ix_audit_entity_created_at", table_name="audit_logs")
