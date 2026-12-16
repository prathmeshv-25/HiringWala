"""0015_storage_deletion_job_resource_type

Revision ID: f6a7b8c9d0e1
Revises: e5f6a7b8c9d0
Create Date: 2026-12-14 18:35:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'f6a7b8c9d0e1'
down_revision: Union[str, None] = 'e5f6a7b8c9d0'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'storage_deletion_jobs',
        sa.Column('resource_type', sa.String(length=32), nullable=True),
    )
    op.create_index(
        'ix_storage_deletion_jobs_resource_type',
        'storage_deletion_jobs',
        ['resource_type'],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index('ix_storage_deletion_jobs_resource_type', table_name='storage_deletion_jobs')
    with op.batch_alter_table('storage_deletion_jobs') as batch_op:
        batch_op.drop_column('resource_type')
