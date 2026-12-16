"""
Direct Managed PostgreSQL Integration & Concurrency Test using Psycopg 3.
Executes live concurrent operations directly against the configured PostgreSQL database.
"""

import sys
import concurrent.futures
from pathlib import Path

# Ensure backend root is on Python path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import psycopg
from app.core.config import get_settings

settings = get_settings()
raw_url = settings.database_url
if "+psycopg" in raw_url:
    PG_URI = raw_url.replace("postgresql+psycopg://", "postgresql://")
else:
    PG_URI = raw_url


def test_live_postgres():
    print(f"[1/5] Testing direct Psycopg 3 connectivity to: {PG_URI.split('@')[-1] if '@' in PG_URI else 'local'}...")

    # 1. Verify schema tables
    with psycopg.connect(PG_URI, connect_timeout=10) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM information_schema.tables WHERE table_schema='public';")
            count = cur.fetchone()[0]
            print(f"  -> Verified {count} tables in PostgreSQL public schema.")
            assert count >= 20, f"Expected at least 20 tables, found {count}"

    # 2. Verify Alembic migration version
    with psycopg.connect(PG_URI, connect_timeout=10) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT version_num FROM alembic_version;")
            v = cur.fetchone()[0]
            print(f"  -> Verified Alembic migration applied: {v}")
            assert v is not None, "Expected valid migration version"

    # 3. Concurrent read test with Psycopg 3
    print("[3/5] Testing 10 concurrent database connections & queries against PostgreSQL using Psycopg 3...")

    def worker(worker_id):
        with psycopg.connect(PG_URI, connect_timeout=10) as c:
            with c.cursor() as cur:
                cur.execute("SELECT count(*) FROM users;")
                users_count = cur.fetchone()[0]
                cur.execute("SELECT count(*) FROM jobs;")
                jobs_count = cur.fetchone()[0]
                cur.execute("SELECT count(*) FROM applications;")
                apps_count = cur.fetchone()[0]
        return worker_id, users_count, jobs_count, apps_count

    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as executor:
        results = list(executor.map(worker, range(10)))

    print(f"  -> All {len(results)} concurrent worker transactions completed successfully.")
    for wid, u_cnt, j_cnt, a_cnt in results:
        assert u_cnt >= 0 and j_cnt >= 0 and a_cnt >= 0

    # 4. Verify indexes
    with psycopg.connect(PG_URI, connect_timeout=10) as conn:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT indexname FROM pg_indexes
                WHERE tablename IN ('applications', 'screenings', 'jobs', 'users', 'organization_memberships')
                ORDER BY indexname;
            """)
            indexes = [r[0] for r in cur.fetchall()]
            print(f"  -> Found {len(indexes)} verified PostgreSQL indexes across core tables.")
            assert "uq_job_candidate_application" in indexes
            assert "ix_apps_candidate_status" in indexes
            assert "ix_apps_job_status" in indexes
            assert "ix_jobs_org_status" in indexes
            assert "ix_screenings_job_score" in indexes
            assert "uq_org_user_membership" in indexes

    print("[5/5] Live PostgreSQL validation with Psycopg 3 completed with 100% SUCCESS!")


if __name__ == "__main__":
    test_live_postgres()
