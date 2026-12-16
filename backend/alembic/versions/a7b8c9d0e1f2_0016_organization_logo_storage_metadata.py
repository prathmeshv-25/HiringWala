"""0016_organization_logo_storage_metadata

Revision ID: a7b8c9d0e1f2
Revises: f6a7b8c9d0e1
Create Date: 2026-12-14 19:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'a7b8c9d0e1f2'
down_revision: Union[str, None] = 'f6a7b8c9d0e1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('organizations', sa.Column('logo_storage_path', sa.String(length=1000), nullable=True))
    op.add_column('organizations', sa.Column('logo_storage_provider', sa.String(length=50), nullable=True))
    op.add_column('organizations', sa.Column('logo_storage_bucket', sa.String(length=100), nullable=True))
    op.add_column('organizations', sa.Column('logo_mime_type', sa.String(length=100), nullable=True))
    op.add_column('organizations', sa.Column('logo_file_size', sa.Integer(), nullable=True))
    op.add_column('organizations', sa.Column('logo_updated_at', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('organizations') as batch_op:
        batch_op.drop_column('logo_updated_at')
        batch_op.drop_column('logo_file_size')
        batch_op.drop_column('logo_mime_type')
        batch_op.drop_column('logo_storage_bucket')
        batch_op.drop_column('logo_storage_provider')
        batch_op.drop_column('logo_storage_path')
