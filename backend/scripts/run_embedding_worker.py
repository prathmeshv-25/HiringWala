#!/usr/bin/env python
"""
HiringWala Embedding Background Worker CLI.
Usage:
    python backend/scripts/run_embedding_worker.py [--once] [--interval SECONDS] [--batch-size N]
"""

import argparse
import asyncio
import logging
import signal
import sys
from pathlib import Path
from typing import Any, Optional

# Add backend directory to sys.path
backend_dir = Path(__file__).resolve().parent.parent
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

from app.core.database import SessionLocal
from app.core.logging_config import setup_logging
from app.services.embedding_worker import run_embedding_worker_loop

logger = logging.getLogger("hiringwala.embeddings.cli")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="HiringWala Gemini Embedding Background Worker")
    parser.add_argument(
        "--once",
        action="store_true",
        help="Run a single recovery + claim/process batch pass and exit.",
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=15.0,
        help="Polling interval in seconds between worker cycles (default: 15.0).",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=10,
        help="Maximum embedding jobs claimed per cycle (default: 10).",
    )
    parser.add_argument(
        "--crash-timeout",
        type=int,
        default=300,
        help="Seconds before an in-progress job is considered stale for crash recovery (default: 300).",
    )
    parser.add_argument(
        "--recovery-interval",
        type=float,
        default=60.0,
        help="Minimum interval in seconds between periodic stale-job recovery scans (default: 60.0).",
    )
    return parser


async def _execute_worker(
    args: argparse.Namespace,
    *,
    session_factory=None,
) -> list[dict[str, Any]]:
    resolved_factory = session_factory if session_factory is not None else SessionLocal
    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()

    def _request_shutdown(_signum=None, _frame=None) -> None:
        if not stop_event.is_set():
            logger.info("Shutdown signal received; stopping embedding worker after current cycle.")
            try:
                loop.call_soon_threadsafe(stop_event.set)
            except RuntimeError:
                pass

    prev_int = signal.getsignal(signal.SIGINT)
    prev_term = signal.getsignal(signal.SIGTERM) if hasattr(signal, "SIGTERM") else None
    try:
        signal.signal(signal.SIGINT, _request_shutdown)
        if hasattr(signal, "SIGTERM"):
            signal.signal(signal.SIGTERM, _request_shutdown)
    except (ValueError, OSError):
        pass

    try:
        return await run_embedding_worker_loop(
            interval_seconds=args.interval,
            batch_size=args.batch_size,
            crash_timeout_seconds=args.crash_timeout,
            recovery_interval_seconds=args.recovery_interval,
            once=args.once,
            session_factory=resolved_factory,
            stop_event=stop_event,
            manage_redis=True,
        )
    finally:
        try:
            signal.signal(signal.SIGINT, prev_int)
            if prev_term is not None and hasattr(signal, "SIGTERM"):
                signal.signal(signal.SIGTERM, prev_term)
        except (ValueError, OSError):
            pass


def main(argv: Optional[list[str]] = None) -> int:
    setup_logging()
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.interval <= 0:
        parser.error("--interval must be positive.")
    if args.batch_size <= 0:
        parser.error("--batch-size must be positive.")
    if args.crash_timeout <= 0:
        parser.error("--crash-timeout must be positive.")
    if args.recovery_interval <= 0:
        parser.error("--recovery-interval must be positive.")

    summaries = asyncio.run(_execute_worker(args))
    if args.once and summaries:
        stats = summaries[-1]
        logger.info(
            "Embedding worker single pass complete: recovered=%d claimed=%d succeeded=%d cancelled=%d failed=%d",
            stats["recovered"],
            stats["claimed"],
            stats["succeeded"],
            stats["cancelled"],
            stats["failed"],
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
