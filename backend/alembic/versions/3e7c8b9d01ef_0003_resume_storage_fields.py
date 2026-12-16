"""0003_resume_storage_fields

Revision ID: 3e7c8b9d01ef
Revises: 1c4d592f39ad
Create Date: 2026-10-22 19:45:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = '3e7c8b9d01ef'
down_revision: Union[str, None] = '1c4d592f39ad'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'resumes',
        sa.Column('storage_provider', sa.String(length=50), server_default='local', nullable=False),
    )
    op.add_column(
        'resumes',
        sa.Column('storage_bucket', sa.String(length=100), server_default='resumes', nullable=True),
    )


def downgrade() -> None:
    op.drop_column('resumes', 'storage_bucket')
    op.drop_column('resumes', 'storage_provider')
