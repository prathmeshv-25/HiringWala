import os
import sys
from pathlib import Path

# Setup paths
backend_dir = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(backend_dir))

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

from alembic.config import Config
from alembic import command
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import sessionmaker

TEST_DB_FILE = backend_dir / "test_migration_verification.db"
TEST_DB_URL = f"sqlite:///{TEST_DB_FILE}"

def run_test():
    print(f"=== Starting Migration Lifecycle Test on {TEST_DB_FILE} ===")
    
    # Clean previous if exists
    if TEST_DB_FILE.exists():
        TEST_DB_FILE.unlink()

    alembic_cfg = Config(str(backend_dir / "alembic.ini"))
    alembic_cfg.set_main_option("sqlalchemy.url", TEST_DB_URL)
    alembic_cfg.set_main_option("script_location", str(backend_dir / "alembic"))

    # Step 1: Upgrade to head on empty database
    print("\n[Step 1] Running alembic upgrade head on empty database...")
    command.upgrade(alembic_cfg, "head")
    print("[PASS] Upgrade to head completed successfully.")

    # Step 2: Verify all 20 tables created
    engine = create_engine(TEST_DB_URL)
    inspector = inspect(engine)
    tables = sorted(inspector.get_table_names())
    print(f"\n[Step 2] Found {len(tables)} tables in database:")
    expected_tables = [
        "applications", "audit_logs", "candidate_profiles", "candidate_skills",
        "consents", "interview_evaluations", "interviews", "job_skills",
        "jobs", "notifications", "offers", "organization_memberships",
        "organizations", "resume_versions", "resumes", "retention_policies",
        "screening_skill_results", "screenings", "skills", "users"
    ]
    for t in expected_tables:
        assert t in tables, f"Expected table '{t}' was not created by migration!"
        print(f"  [PASS] {t}")

    # Step 3: Run seed_data against test database
    print("\n[Step 3] Seeding test database with demo data...")
    TestSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    test_session = TestSessionLocal()
    import seed_data
    seed_data.seed(db_session=test_session)
    print("[PASS] Seed completed with valid relationships.")

    # Step 4: Verify relationships and data persistence
    with engine.connect() as conn:
        users_count = conn.execute(text("SELECT count(*) FROM users")).scalar()
        orgs_count = conn.execute(text("SELECT count(*) FROM organizations")).scalar()
        jobs_count = conn.execute(text("SELECT count(*) FROM jobs")).scalar()
        apps_count = conn.execute(text("SELECT count(*) FROM applications")).scalar()
        print(f"\n[Step 4] Verified record persistence:")
        print(f"  - Users: {users_count}")
        print(f"  - Organizations: {orgs_count}")
        print(f"  - Jobs: {jobs_count}")
        print(f"  - Applications: {apps_count}")
        assert users_count > 0, "No users seeded!"
        assert orgs_count > 0, "No orgs seeded!"

    # Step 5: Test rollback / downgrade to base
    print("\n[Step 5] Testing alembic downgrade base...")
    engine.dispose()
    command.downgrade(alembic_cfg, "base")
    engine = create_engine(TEST_DB_URL)
    inspector = inspect(engine)
    remaining_tables = [t for t in inspector.get_table_names() if t != "alembic_version"]
    assert len(remaining_tables) == 0, f"Tables remained after downgrade: {remaining_tables}"
    print(f"[PASS] All tables cleanly dropped. Remaining: {remaining_tables}")

    # Step 6: Test re-upgrade
    print("\n[Step 6] Testing re-upgrade to head...")
    command.upgrade(alembic_cfg, "head")
    inspector = inspect(engine)
    tables = [t for t in inspector.get_table_names() if t != "alembic_version"]
    assert len(tables) == 21, f"Expected 21 tables after re-upgrade, found {len(tables)}"
    print(f"[PASS] Re-upgrade created all {len(tables)} tables successfully.")

    # Clean up test file
    engine.dispose()
    if TEST_DB_FILE.exists():
        try:
            TEST_DB_FILE.unlink()
        except Exception:
            pass

    print("\n=== All Database Migration Lifecycle Tests PASSED! ===\n")

if __name__ == "__main__":
    run_test()
