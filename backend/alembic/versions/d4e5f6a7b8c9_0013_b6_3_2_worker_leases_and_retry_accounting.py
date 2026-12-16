"""0013_b6_3_2_worker_leases_and_retry_accounting

Revision ID: d4e5f6a7b8c9
Revises: c3d4e5f6a7b8
Create Date: 2026-12-09 12:40:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

from app.db.models.base import GUID

# revision identifiers, used by Alembic.
revision: str = 'd4e5f6a7b8c9'
down_revision: Union[str, None] = 'c3d4e5f6a7b8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'embedding_jobs',
        sa.Column('infra_retry_count', sa.Integer(), nullable=False, server_default='0'),
    )
    op.add_column(
        'embedding_jobs',
        sa.Column('max_infra_retries', sa.Integer(), nullable=False, server_default='10'),
    )
    op.add_column(
        'embedding_jobs',
        sa.Column('last_failure_kind', sa.String(length=40), nullable=True),
    )
    op.add_column(
        'embedding_jobs',
        sa.Column('claim_token', GUID(), nullable=True),
    )
    op.add_column(
        'embedding_jobs',
        sa.Column('claim_generation', sa.Integer(), nullable=False, server_default='0'),
    )
    op.add_column(
        'embedding_jobs',
        sa.Column('lease_expires_at', sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        'ix_embedding_jobs_claim_lease',
        'embedding_jobs',
        ['job_status', 'lease_expires_at'],
        unique=False,
    )

    op.add_column(
        'consents',
        sa.Column(
            'embedding_enqueue_status',
            sa.String(length=30),
            nullable=False,
            server_default='not_applicable',
        ),
    )
    op.create_index(
        'ix_consents_enqueue_status',
        'consents',
        ['embedding_enqueue_status'],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index('ix_consents_enqueue_status', table_name='consents')
    with op.batch_alter_table('consents') as batch_op:
        batch_op.drop_column('embedding_enqueue_status')

    op.drop_index('ix_embedding_jobs_claim_lease', table_name='embedding_jobs')
    with op.batch_alter_table('embedding_jobs') as batch_op:
        batch_op.drop_column('lease_expires_at')
        batch_op.drop_column('claim_generation')
        batch_op.drop_column('claim_token')
        batch_op.drop_column('last_failure_kind')
        batch_op.drop_column('max_infra_retries')
        batch_op.drop_column('infra_retry_count')
