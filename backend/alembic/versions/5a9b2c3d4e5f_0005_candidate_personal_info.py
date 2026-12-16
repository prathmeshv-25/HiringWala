"""0005_candidate_personal_info

Revision ID: 5a9b2c3d4e5f
Revises: 4f8a1c2d3e4b
Create Date: 2026-10-25 15:00:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = '5a9b2c3d4e5f'
down_revision: Union[str, None] = '4f8a1c2d3e4b'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'candidate_profiles',
        sa.Column('date_of_birth', sa.Date(), nullable=True),
    )
    op.add_column(
        'candidate_profiles',
        sa.Column('gender', sa.String(length=50), nullable=True),
    )
    op.add_column(
        'candidate_profiles',
        sa.Column('languages', sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column('candidate_profiles', 'languages')
    op.drop_column('candidate_profiles', 'gender')
    op.drop_column('candidate_profiles', 'date_of_birth')
