"""0009_storage_deletion_jobs

Revision ID: 9e4f5a6b7c8d
Revises: 8d3e4f5a6b7c
Create Date: 2026-11-21 08:40:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from app.db.models.base import GUID

# revision identifiers, used by Alembic.
revision: str = '9e4f5a6b7c8d'
down_revision: Union[str, None] = '8d3e4f5a6b7c'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'storage_deletion_jobs',
        sa.Column('id', GUID(), nullable=False),
        sa.Column('storage_provider', sa.String(length=50), nullable=False, server_default='local'),
        sa.Column('storage_path', sa.String(length=1024), nullable=False),
        sa.Column('storage_bucket', sa.String(length=255), nullable=True, server_default='resumes'),
        sa.Column('job_status', sa.String(length=50), nullable=False, server_default='pending'),
        sa.Column('retry_count', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('max_retries', sa.Integer(), nullable=False, server_default='5'),
        sa.Column('next_retry_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('last_error', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(
        'ix_storage_deletion_jobs_job_status',
        'storage_deletion_jobs',
        ['job_status'],
        unique=False
    )
    op.create_index(
        'ix_storage_deletion_jobs_next_retry_at',
        'storage_deletion_jobs',
        ['next_retry_at'],
        unique=False
    )
    op.create_index(
        'ix_storage_deletion_jobs_status_next_retry',
        'storage_deletion_jobs',
        ['job_status', 'next_retry_at'],
        unique=False
    )


def downgrade() -> None:
    op.drop_index('ix_storage_deletion_jobs_status_next_retry', table_name='storage_deletion_jobs')
    op.drop_index('ix_storage_deletion_jobs_next_retry_at', table_name='storage_deletion_jobs')
    op.drop_index('ix_storage_deletion_jobs_job_status', table_name='storage_deletion_jobs')
    op.drop_table('storage_deletion_jobs')
