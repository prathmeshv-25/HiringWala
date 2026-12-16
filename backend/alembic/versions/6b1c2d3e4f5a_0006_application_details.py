"""0006_application_details

Revision ID: 6b1c2d3e4f5a
Revises: 5a9b2c3d4e5f
Create Date: 2026-10-26 14:00:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = '6b1c2d3e4f5a'
down_revision: Union[str, None] = '5a9b2c3d4e5f'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'applications',
        sa.Column('expected_ctc', sa.String(length=100), nullable=True),
    )
    op.add_column(
        'applications',
        sa.Column('notice_period', sa.String(length=100), nullable=True),
    )


def downgrade() -> None:
    op.drop_column('applications', 'notice_period')
    op.drop_column('applications', 'expected_ctc')
