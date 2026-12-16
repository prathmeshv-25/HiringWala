"""0011_b6_consent_hardening

Revision ID: b2c3d4e5f6a7
Revises: a1b2c3d4e5f6
Create Date: 2026-12-08 08:05:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b2c3d4e5f6a7'
down_revision: Union[str, None] = 'a1b2c3d4e5f6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'consents',
        sa.Column(
            'provider_scope',
            sa.String(length=100),
            nullable=False,
            server_default='gemini,openai',
        ),
    )
    op.add_column(
        'consents',
        sa.Column('granted_at', sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        'ix_consents_user_type_created',
        'consents',
        ['user_id', 'consent_type', 'created_at'],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index('ix_consents_user_type_created', table_name='consents')
    op.drop_column('consents', 'granted_at')
    op.drop_column('consents', 'provider_scope')
