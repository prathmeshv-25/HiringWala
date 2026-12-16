"""0012_b6_2_gemini_only_provider_scope

Revision ID: c3d4e5f6a7b8
Revises: b2c3d4e5f6a7
Create Date: 2026-12-08 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c3d4e5f6a7b8'
down_revision: Union[str, None] = 'b2c3d4e5f6a7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('consents') as batch_op:
        batch_op.alter_column(
            'provider_scope',
            existing_type=sa.String(length=100),
            server_default='gemini',
            existing_nullable=False,
            nullable=False,
        )


def downgrade() -> None:
    with op.batch_alter_table('consents') as batch_op:
        batch_op.alter_column(
            'provider_scope',
            existing_type=sa.String(length=100),
            server_default='gemini,openai',
            existing_nullable=False,
            nullable=False,
        )
