"""0010_section_embeddings_pgvector

Revision ID: a1b2c3d4e5f6
Revises: 9e4f5a6b7c8d
Create Date: 2026-11-29 22:25:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from pgvector.sqlalchemy import Vector

from app.db.models.base import GUID

# revision identifiers, used by Alembic.
revision: str = 'a1b2c3d4e5f6'
down_revision: Union[str, None] = '9e4f5a6b7c8d'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind and bind.dialect.name == "postgresql":
        op.execute("CREATE EXTENSION IF NOT EXISTS vector;")

    # ── Table: resume_section_embeddings ──────────────────────────────────────
    op.create_table(
        'resume_section_embeddings',
        sa.Column('id', GUID(), nullable=False),
        sa.Column('resume_id', GUID(), nullable=False),
        sa.Column('section_type', sa.String(length=50), nullable=False),
        sa.Column('chunk_index', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('content_hash', sa.String(length=64), nullable=False),
        sa.Column('embedding', Vector(768).with_variant(sa.JSON(), 'sqlite'), nullable=False),
        sa.Column('model_name', sa.String(length=100), nullable=False, server_default='gemini-embedding-2'),
        sa.Column('dimensions', sa.Integer(), nullable=False, server_default='768'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(['resume_id'], ['resumes.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('resume_id', 'section_type', 'chunk_index', 'model_name', name='uq_resume_section_chunk_model')
    )
    op.create_index('ix_resume_section_embeddings_resume_id', 'resume_section_embeddings', ['resume_id'], unique=False)
    op.create_index('ix_resume_section_embeddings_section_type', 'resume_section_embeddings', ['section_type'], unique=False)
    op.create_index('ix_resume_section_embeddings_content_hash', 'resume_section_embeddings', ['content_hash'], unique=False)
    op.create_index('ix_resume_embeddings_resume_section', 'resume_section_embeddings', ['resume_id', 'section_type'], unique=False)
    op.create_index('ix_resume_embeddings_model_dims', 'resume_section_embeddings', ['model_name', 'dimensions'], unique=False)

    # ── Table: job_section_embeddings ─────────────────────────────────────────
    op.create_table(
        'job_section_embeddings',
        sa.Column('id', GUID(), nullable=False),
        sa.Column('job_id', GUID(), nullable=False),
        sa.Column('section_type', sa.String(length=50), nullable=False),
        sa.Column('chunk_index', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('content_hash', sa.String(length=64), nullable=False),
        sa.Column('embedding', Vector(768).with_variant(sa.JSON(), 'sqlite'), nullable=False),
        sa.Column('model_name', sa.String(length=100), nullable=False, server_default='gemini-embedding-2'),
        sa.Column('dimensions', sa.Integer(), nullable=False, server_default='768'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(['job_id'], ['jobs.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('job_id', 'section_type', 'chunk_index', 'model_name', name='uq_job_section_chunk_model')
    )
    op.create_index('ix_job_section_embeddings_job_id', 'job_section_embeddings', ['job_id'], unique=False)
    op.create_index('ix_job_section_embeddings_section_type', 'job_section_embeddings', ['section_type'], unique=False)
    op.create_index('ix_job_section_embeddings_content_hash', 'job_section_embeddings', ['content_hash'], unique=False)
    op.create_index('ix_job_embeddings_job_section', 'job_section_embeddings', ['job_id', 'section_type'], unique=False)
    op.create_index('ix_job_embeddings_model_dims', 'job_section_embeddings', ['model_name', 'dimensions'], unique=False)

    # ── Table: embedding_jobs ─────────────────────────────────────────────────
    op.create_table(
        'embedding_jobs',
        sa.Column('id', GUID(), nullable=False),
        sa.Column('target_type', sa.String(length=20), nullable=False),
        sa.Column('target_id', GUID(), nullable=False),
        sa.Column('job_status', sa.String(length=30), nullable=False, server_default='pending'),
        sa.Column('retry_count', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('max_retries', sa.Integer(), nullable=False, server_default='3'),
        sa.Column('next_retry_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('last_error', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_embedding_jobs_job_status', 'embedding_jobs', ['job_status'], unique=False)
    op.create_index('ix_embedding_jobs_target_id', 'embedding_jobs', ['target_id'], unique=False)
    op.create_index('ix_embedding_jobs_status_next_retry', 'embedding_jobs', ['job_status', 'next_retry_at'], unique=False)
    op.create_index('ix_embedding_jobs_target', 'embedding_jobs', ['target_type', 'target_id'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_embedding_jobs_target', table_name='embedding_jobs')
    op.drop_index('ix_embedding_jobs_status_next_retry', table_name='embedding_jobs')
    op.drop_index('ix_embedding_jobs_target_id', table_name='embedding_jobs')
    op.drop_index('ix_embedding_jobs_job_status', table_name='embedding_jobs')
    op.drop_table('embedding_jobs')

    op.drop_index('ix_job_embeddings_model_dims', table_name='job_section_embeddings')
    op.drop_index('ix_job_embeddings_job_section', table_name='job_section_embeddings')
    op.drop_index('ix_job_section_embeddings_content_hash', table_name='job_section_embeddings')
    op.drop_index('ix_job_section_embeddings_section_type', table_name='job_section_embeddings')
    op.drop_index('ix_job_section_embeddings_job_id', table_name='job_section_embeddings')
    op.drop_table('job_section_embeddings')

    op.drop_index('ix_resume_embeddings_model_dims', table_name='resume_section_embeddings')
    op.drop_index('ix_resume_embeddings_resume_section', table_name='resume_section_embeddings')
    op.drop_index('ix_resume_section_embeddings_content_hash', table_name='resume_section_embeddings')
    op.drop_index('ix_resume_section_embeddings_section_type', table_name='resume_section_embeddings')
    op.drop_index('ix_resume_section_embeddings_resume_id', table_name='resume_section_embeddings')
    op.drop_table('resume_section_embeddings')
