import os
import sys
from pathlib import Path

# Ensure backend root is on Python path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import psycopg
from app.core.config import get_settings

settings = get_settings()
db_url = settings.database_url

# Normalize SQLAlchemy postgresql+psycopg:// to standard postgresql://
if "+psycopg" in db_url:
    db_url = db_url.replace("postgresql+psycopg://", "postgresql://")

print(f"Connecting with Psycopg 3 to: {db_url.split('@')[-1] if '@' in db_url else 'local'}")

try:
    with psycopg.connect(db_url) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT table_name FROM information_schema.tables WHERE table_schema='public' ORDER BY table_name;")
            tables = [r[0] for r in cur.fetchall()]
            print(f"Total tables found in PostgreSQL: {len(tables)}")
            for t in tables:
                cur.execute(f"SELECT indexname FROM pg_indexes WHERE tablename='{t}';")
                idx = [r[0] for r in cur.fetchall()]
                print(f"  * {t} ({len(idx)} indexes): {idx}")
except Exception as e:
    print(f"Failed to connect to configured DB ({type(e).__name__}).")
    local_host = os.environ.get("LOCAL_PG_HOST", "127.0.0.1")
    local_port = int(os.environ.get("LOCAL_PG_PORT", "5433"))
    local_user = os.environ.get("LOCAL_PG_USER", "").strip()
    local_password = os.environ.get("LOCAL_PG_PASSWORD", "").strip()
    local_db = os.environ.get("LOCAL_PG_DB", "").strip()
    if not (local_user and local_password and local_db):
        print("Skipping local Docker fallback: set LOCAL_PG_USER, LOCAL_PG_PASSWORD, and LOCAL_PG_DB to test local fallback.")
    else:
        print(f"Attempting fallback to local docker port {local_port}...")
        try:
            with psycopg.connect(
                host=local_host,
                port=local_port,
                user=local_user,
                password=local_password,
                dbname=local_db,
            ) as conn:
                with conn.cursor() as cur:
                    cur.execute("SELECT table_name FROM information_schema.tables WHERE table_schema='public' ORDER BY table_name;")
                    tables = [r[0] for r in cur.fetchall()]
                    print(f"Total tables verified in local PostgreSQL: {len(tables)}")
        except Exception as fallback_err:
            print(f"Local fallback also unavailable ({type(fallback_err).__name__}).")
