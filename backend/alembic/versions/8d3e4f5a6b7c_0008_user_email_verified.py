"""0008_user_email_verified

Revision ID: 8d3e4f5a6b7c
Revises: 7c2d3e4f5a6b
Create Date: 2026-11-20 23:05:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '8d3e4f5a6b7c'
down_revision: Union[str, None] = '7c2d3e4f5a6b'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('users') as batch_op:
        batch_op.add_column(
            sa.Column('is_verified', sa.Boolean(), nullable=False, server_default=sa.text('true'))
        )


def downgrade() -> None:
    with op.batch_alter_table('users') as batch_op:
        batch_op.drop_column('is_verified')
