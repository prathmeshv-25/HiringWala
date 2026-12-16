"""0004_candidate_profile_sections

Revision ID: 4f8a1c2d3e4b
Revises: 3e7c8b9d01ef
Create Date: 2026-10-24 06:10:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = '4f8a1c2d3e4b'
down_revision: Union[str, None] = '3e7c8b9d01ef'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'candidate_profiles',
        sa.Column('experience_data', sa.Text(), nullable=True),
    )
    op.add_column(
        'candidate_profiles',
        sa.Column('projects_data', sa.Text(), nullable=True),
    )
    op.add_column(
        'candidate_profiles',
        sa.Column('certifications_data', sa.Text(), nullable=True),
    )
    op.add_column(
        'candidate_profiles',
        sa.Column('manually_edited_fields', sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column('candidate_profiles', 'manually_edited_fields')
    op.drop_column('candidate_profiles', 'certifications_data')
    op.drop_column('candidate_profiles', 'projects_data')
    op.drop_column('candidate_profiles', 'experience_data')
