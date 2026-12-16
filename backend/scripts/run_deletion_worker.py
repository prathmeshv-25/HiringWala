#!/usr/bin/env python
"""
HiringWala Storage Deletion Worker CLI.
Usage:
    python backend/scripts/run_deletion_worker.py [--once] [--interval SECONDS] [--cleanup-staged]
"""
import argparse
import sys
from pathlib import Path

# Add backend directory to sys.path
backend_dir = Path(__file__).resolve().parent.parent
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

from app.core.database import SessionLocal
from app.services.storage.deletion_worker import (
    claim_and_process_jobs,
    cleanup_abandoned_staged_files,
    recover_crashed_jobs,
    run_worker_loop,
)


def main():
    parser = argparse.ArgumentParser(description="HiringWala Storage Deletion Background Worker")
    parser.add_argument("--once", action="store_true", help="Run a single batch processing cycle and exit.")
    parser.add_argument("--interval", type=float, default=10.0, help="Polling interval in seconds (default: 10.0).")
    parser.add_argument("--cleanup-staged", action="store_true", help="Run cleanup of abandoned staged files only.")
    parser.add_argument("--max-age", type=int, default=1800, help="Max age in seconds for abandoned staged files (default: 1800).")
    args = parser.parse_args()

    if args.cleanup_staged:
        print(f"Cleaning up abandoned staged files older than {args.max_age}s...")
        db = SessionLocal()
        try:
            removed = cleanup_abandoned_staged_files(max_age_seconds=args.max_age, db=db)
        finally:
            db.close()
        print(f"Cleanup finished. Removed {removed} abandoned staging files.")
        return

    if args.once:
        print("Running single deletion processing pass...")
        db = SessionLocal()
        try:
            recovered = recover_crashed_jobs(db)
            stats = claim_and_process_jobs(db, batch_size=20)
            cleaned = cleanup_abandoned_staged_files(max_age_seconds=args.max_age, db=db)
            print(f"Pass complete: recovered={recovered}, processed={stats['processed']}, succeeded={stats['succeeded']}, failed={stats['failed']}, cleaned_staged={cleaned}")
        finally:
            db.close()
        return

    run_worker_loop(interval_seconds=args.interval, once=False)


if __name__ == "__main__":
    main()
