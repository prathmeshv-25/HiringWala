"""
Safe Supabase PostgreSQL Connection Verification Script for HiringWala.

Security:
- NEVER prints database passwords, tokens, or raw connection strings.
- Masks the host/user credentials in logs.
- Tests connectivity, SSL, session lifecycle, and schema status safely.
"""

import os
import re
import sys
from pathlib import Path

# Setup paths
backend_dir = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(backend_dir))

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings


def mask_url(url: str) -> str:
    """Masks credentials in a database URL so it can be safely logged."""
    if not url:
        return "[NOT CONFIGURED]"
    # Mask password
    masked = re.sub(r":([^/@]+)@", ":****@", url)
    return masked


def verify():
    # Clear settings cache so any updates to .env are freshly reloaded
    get_settings.cache_clear()
    settings = get_settings()
    raw_url = settings.database_url
    if raw_url:
        raw_url = raw_url.strip()
        while raw_url.lower().startswith("database_url="):
            raw_url = raw_url[len("database_url="):].strip()
        if (raw_url.startswith('"') and raw_url.endswith('"')) or (raw_url.startswith("'") and raw_url.endswith("'")):
            raw_url = raw_url[1:-1].strip()

    masked = mask_url(raw_url)

    print("=" * 60)
    print("HiringWala — Supabase PostgreSQL Connection Verification")
    print("=" * 60)
    print(f"Target Database URL: {masked}")

    is_postgres = bool(
        raw_url
        and (
            raw_url.startswith("postgresql")
            or raw_url.startswith("postgres")
        )
    )
    if not is_postgres:
        print("\n[NOTICE] DATABASE_URL is currently set to SQLite or a non-Postgres URL.")
        print("To connect to Supabase PostgreSQL, please update DATABASE_URL in backend/.env:")
        print("  Session Pooler (IPv4 compatible — Recommended):")
        print("    DATABASE_URL=postgresql+psycopg://postgres.[PROJECT_REF]:[PASSWORD]@aws-0-[REGION].pooler.supabase.com:5432/postgres?sslmode=require")
        print("  Direct Connection (requires IPv6):")
        print("    DATABASE_URL=postgresql+psycopg://postgres:[PASSWORD]@db.[PROJECT_REF].supabase.co:5432/postgres?sslmode=require")
        return False

    print("\n[Step 1] Initializing SQLAlchemy engine with Psycopg 3 driver...")
    engine_kwargs = {
        "pool_pre_ping": True,
        "echo": False,
    }

    connect_args = {}
    if "sslmode" not in raw_url and ("supabase.co" in raw_url or "supabase.com" in raw_url or "pooler.supabase" in raw_url or "neon.tech" in raw_url):
        connect_args["sslmode"] = "require"
    if connect_args:
        engine_kwargs["connect_args"] = connect_args

    try:
        engine = create_engine(raw_url, **engine_kwargs)
        print("  [PASS] SQLAlchemy engine created successfully.")
    except Exception as e:
        # Sanitize exception message so password is not leaked
        safe_msg = re.sub(r":([^/@]+)@", ":****@", str(e))
        print(f"  [FAIL] Failed to create SQLAlchemy engine: {safe_msg}")
        return False

    print("\n[Step 2] Testing basic connectivity (SELECT 1)...")
    try:
        with engine.connect() as conn:
            result = conn.execute(text("SELECT 1")).scalar()
            assert result == 1, "SELECT 1 did not return 1"
            print("  [PASS] Non-destructive query 'SELECT 1' succeeded.")

            # Diagnostic checks
            ver = conn.execute(text("SELECT version()")).scalar()
            db_name = conn.execute(text("SELECT current_database()")).scalar()
            curr_user = conn.execute(text("SELECT current_user")).scalar()
            ssl_active = conn.execute(
                text("SELECT ssl FROM pg_stat_ssl WHERE pid = pg_backend_pid()")
            ).scalar() if "sslmode" in raw_url or "supabase" in raw_url else None

            print(f"  [INFO] Database: {db_name}")
            print(f"  [INFO] Connected User: {curr_user}")
            print(f"  [INFO] SSL Active: {ssl_active if ssl_active is not None else 'N/A'}")
            print(f"  [INFO] PostgreSQL Version: {ver.split(' on ')[0] if ver else 'Unknown'}")
    except Exception as e:
        safe_msg = re.sub(r":([^/@]+)@", ":****@", str(e))
        print(f"  [FAIL] Connection failed: {safe_msg}")
        print("\nTroubleshooting guide:")
        if "11001" in safe_msg or "gaierror" in safe_msg or "nodename" in safe_msg:
            print("  - Hostname resolution error. If using direct connection db.[ref].supabase.co,")
            print("    your network might lack IPv6 support. Switch to Supabase Session Pooler:")
            print("    aws-0-[REGION].pooler.supabase.com on port 5432.")
        elif "password authentication failed" in safe_msg:
            print("  - Authentication error: Verify your database password in backend/.env.")
            print("    Remember to URL-encode special characters in password (e.g., %21 for !).")
        return False

    print("\n[Step 3] Testing ORM Session open/close lifecycle...")
    try:
        TestSession = sessionmaker(autocommit=False, autoflush=False, bind=engine)
        session = TestSession()
        res = session.execute(text("SELECT 1")).scalar()
        assert res == 1
        session.close()
        print("  [PASS] ORM Session opened, executed query, and closed cleanly.")
    except Exception as e:
        safe_msg = re.sub(r":([^/@]+)@", ":****@", str(e))
        print(f"  [FAIL] Session lifecycle test failed: {safe_msg}")
        return False

    print("\n[Step 4] Inspecting database tables and schema...")
    try:
        inspector = inspect(engine)
        existing_tables = sorted(inspector.get_table_names())
        print(f"  [INFO] Found {len(existing_tables)} tables in public schema:")
        if existing_tables:
            for t in existing_tables:
                print(f"    - {t}")
        else:
            print("    (Database is currently clean/empty. Ready for Alembic migrations.)")
    except Exception as e:
        safe_msg = re.sub(r":([^/@]+)@", ":****@", str(e))
        print(f"  [FAIL] Table inspection failed: {safe_msg}")
        return False

    engine.dispose()
    print("\n" + "=" * 60)
    print("SUCCESS: Supabase PostgreSQL connection verified completely!")
    print("=" * 60)
    return True


if __name__ == "__main__":
    success = verify()
    sys.exit(0 if success else 1)
