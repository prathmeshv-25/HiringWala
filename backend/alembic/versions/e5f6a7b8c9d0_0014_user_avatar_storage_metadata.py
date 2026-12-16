"""0014_user_avatar_storage_metadata

Revision ID: e5f6a7b8c9d0
Revises: d4e5f6a7b8c9
Create Date: 2026-12-14 12:08:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e5f6a7b8c9d0'
down_revision: Union[str, None] = 'd4e5f6a7b8c9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'users',
        sa.Column('avatar_storage_path', sa.String(length=1000), nullable=True),
    )
    op.add_column(
        'users',
        sa.Column('avatar_storage_provider', sa.String(length=50), nullable=True),
    )
    op.add_column(
        'users',
        sa.Column('avatar_storage_bucket', sa.String(length=100), nullable=True),
    )
    op.add_column(
        'users',
        sa.Column('avatar_mime_type', sa.String(length=100), nullable=True),
    )
    op.add_column(
        'users',
        sa.Column('avatar_file_size', sa.Integer(), nullable=True),
    )
    op.add_column(
        'users',
        sa.Column('avatar_updated_at', sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    with op.batch_alter_table('users') as batch_op:
        batch_op.drop_column('avatar_updated_at')
        batch_op.drop_column('avatar_file_size')
        batch_op.drop_column('avatar_mime_type')
        batch_op.drop_column('avatar_storage_bucket')
        batch_op.drop_column('avatar_storage_provider')
        batch_op.drop_column('avatar_storage_path')
