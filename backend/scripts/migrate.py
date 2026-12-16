"""HiringWala Database Migration & Schema CLI
Manage Alembic migrations, database verification, and seeding for local and Supabase PostgreSQL environments.

Usage:
    python scripts/migrate.py up        # Upgrade to latest revision (head)
    python scripts/migrate.py down      # Roll back 1 revision
    python scripts/migrate.py status    # Print current revision and heads
    python scripts/migrate.py verify    # Verify DB connection, pooling, and table counts
    python scripts/migrate.py seed      # Seed development fixture data (disabled in production)
"""

import os
import sys
from pathlib import Path

backend_dir = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(backend_dir))

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

import re
from alembic.config import Config
from alembic import command
from sqlalchemy import create_engine, inspect, text

from app.core.config import get_settings
from app.core.database import Base, engine, get_db

settings = get_settings()

def mask_url(url: str) -> str:
    if not url:
        return "[NOT CONFIGURED]"
    return re.sub(r":([^/@]+)@", ":****@", url)

def get_alembic_config():
    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "alembic"))
    cfg.set_main_option("sqlalchemy.url", settings.database_url)
    return cfg

def cmd_up():
    print(f"Applying Alembic migrations to: {mask_url(settings.database_url)} ...")
    cfg = get_alembic_config()
    command.upgrade(cfg, "head")
    print("[SUCCESS] Migrations upgraded to HEAD.")

def cmd_down():
    print(f"Rolling back 1 migration on: {mask_url(settings.database_url)} ...")
    cfg = get_alembic_config()
    command.downgrade(cfg, "-1")
    print("[SUCCESS] Migration downgraded by 1 step.")

def cmd_status():
    cfg = get_alembic_config()
    print("=== Migration Status ===")
    print(f"Target Database: {mask_url(settings.database_url)}")
    print("Current revision:")
    command.current(cfg, verbose=True)
    print("\nAvailable heads:")
    command.heads(cfg, verbose=True)

def cmd_verify():
    print(f"=== Database Connection & Schema Verification ===")
    print(f"URL: {mask_url(settings.database_url)}")
    print(f"Environment: {settings.app_env}")
    
    inspector = inspect(engine)
    tables = sorted(inspector.get_table_names())
    print(f"Total tables detected: {len(tables)}")
    
    core_tables = [
        "users", "candidate_profiles", "organizations", "organization_memberships",
        "jobs", "resumes", "applications", "screenings", "interviews", "offers", "audit_logs"
    ]
    missing = [t for t in core_tables if t not in tables]
    if missing:
        print(f"[WARNING] Missing core tables: {missing}")
        print("Run 'python scripts/migrate.py up' to apply pending migrations.")
    else:
        print("[SUCCESS] All 11 core recruitment tables present and verified.")
        
    # Check connection pooling settings
    pool = engine.pool
    print(f"Connection Pool Class: {pool.__class__.__name__}")
    if hasattr(pool, "size"):
        print(f"Pool Size: {pool.size()}, Max Overflow: {getattr(pool, '_max_overflow', 'N/A')}")

    # Check row counts
    print("\nTable Row Counts:")
    with engine.connect() as conn:
        for t in tables:
            try:
                cnt = conn.execute(text(f"SELECT count(*) FROM {t}")).scalar()
                print(f"  - {t:<26}: {cnt}")
            except Exception as e:
                print(f"  - {t:<26}: (error: {e})")

def cmd_seed():
    app_env = (os.environ.get("APP_ENV") or getattr(settings, "app_env", "") or "").strip().lower()
    if app_env in ("production", "prod"):
        raise SystemExit("[BLOCKED] Seeding development fixture data is disabled in production.")
    print("Seeding database with development fixture data...")
    import seed_data
    seed_data.seed()
    print("[SUCCESS] Seeding routine completed.")

if __name__ == "__main__":
    action = sys.argv[1].lower() if len(sys.argv) > 1 else "verify"
    actions = {
        "up": cmd_up,
        "down": cmd_down,
        "status": cmd_status,
        "verify": cmd_verify,
        "seed": cmd_seed,
    }
    
    if action in actions:
        actions[action]()
    else:
        print(__doc__)
