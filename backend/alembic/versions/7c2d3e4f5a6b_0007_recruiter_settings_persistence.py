"""0007_recruiter_settings_persistence

Revision ID: 7c2d3e4f5a6b
Revises: 6b1c2d3e4f5a
Create Date: 2026-11-03 08:30:00.000000

"""
import json
import os
from pathlib import Path
from typing import Sequence, Union
import uuid

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '7c2d3e4f5a6b'
down_revision: Union[str, None] = '6b1c2d3e4f5a'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Add settings columns (PostgreSQL JSONB / SQLite JSON)
    json_col_type = sa.JSON().with_variant(postgresql.JSONB(), 'postgresql')

    with op.batch_alter_table('organizations') as batch_op:
        batch_op.add_column(sa.Column('settings', json_col_type, nullable=True))

    with op.batch_alter_table('organization_memberships') as batch_op:
        batch_op.add_column(sa.Column('settings', json_col_type, nullable=True))

    with op.batch_alter_table('users') as batch_op:
        batch_op.add_column(sa.Column('settings', json_col_type, nullable=True))

    # 2. Data Migration: Ingest existing JSON files if present
    conn = op.get_bind()

    # Search potential storage locations
    possible_roots = [
        Path(__file__).resolve().parent.parent.parent / "storage",
        Path(__file__).resolve().parent.parent.parent.parent / "storage",
        Path(os.getcwd()) / "storage",
        Path(os.getcwd()) / "backend" / "storage",
    ]

    workspace_file = None
    profiles_file = None
    for root in possible_roots:
        wf = root / "workspace_settings.json"
        pf = root / "recruiter_profiles.json"
        if wf.exists() and not workspace_file:
            workspace_file = wf
        if pf.exists() and not profiles_file:
            profiles_file = pf

    # Migrate workspace settings
    if workspace_file and workspace_file.exists():
        try:
            with open(workspace_file, "r", encoding="utf-8") as f:
                ws_data = json.load(f)

            for org_id_str, settings_dict in ws_data.items():
                try:
                    org_uuid = uuid.UUID(org_id_str)
                    conn.execute(
                        sa.text("UPDATE organizations SET settings = :settings WHERE id = :org_id"),
                        {"settings": json.dumps(settings_dict), "org_id": str(org_uuid)},
                    )
                except Exception:
                    pass
        except Exception as e:
            print(f"Notice: workspace_settings data migration skipped or failed: {e}")

    # Migrate recruiter profiles
    if profiles_file and profiles_file.exists():
        try:
            with open(profiles_file, "r", encoding="utf-8") as f:
                prof_data = json.load(f)

            for user_id_str, meta_dict in prof_data.items():
                try:
                    user_uuid = uuid.UUID(user_id_str)
                    user_settings = {
                        "department": meta_dict.get("department", "Talent Acquisition"),
                        "bio": meta_dict.get("bio", ""),
                        "linkedinUrl": meta_dict.get("linkedinUrl", ""),
                    }
                    conn.execute(
                        sa.text("UPDATE users SET settings = :settings WHERE id = :user_id"),
                        {"settings": json.dumps(user_settings), "user_id": str(user_uuid)},
                    )
                    conn.execute(
                        sa.text("UPDATE organization_memberships SET settings = :settings WHERE user_id = :user_id"),
                        {"settings": json.dumps(user_settings), "user_id": str(user_uuid)},
                    )
                except Exception:
                    pass
        except Exception as e:
            print(f"Notice: recruiter_profiles data migration skipped or failed: {e}")


def downgrade() -> None:
    with op.batch_alter_table('users') as batch_op:
        batch_op.drop_column('settings')

    with op.batch_alter_table('organization_memberships') as batch_op:
        batch_op.drop_column('settings')

    with op.batch_alter_table('organizations') as batch_op:
        batch_op.drop_column('settings')

