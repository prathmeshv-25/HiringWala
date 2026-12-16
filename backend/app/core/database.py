from collections.abc import Generator
from contextlib import contextmanager
from typing import Any
from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker, Session
from sqlalchemy.pool import QueuePool, NullPool

from app.core.config import get_settings

settings = get_settings()

is_sqlite = settings.database_url.startswith("sqlite")

engine_kwargs: dict[str, Any] = {
    "echo": settings.db_echo,
    "pool_pre_ping": settings.db_pool_pre_ping,
}

if is_sqlite:
    engine_kwargs["connect_args"] = {"check_same_thread": False}
else:
    # Managed PostgreSQL configuration: Production-ready connection pooling
    connect_args = {}
    if "sslmode" not in settings.database_url and (
        "supabase.co" in settings.database_url
        or "supabase.com" in settings.database_url
        or "pooler.supabase" in settings.database_url
        or "neon.tech" in settings.database_url
    ):
        connect_args["sslmode"] = "require"
    if connect_args:
        engine_kwargs["connect_args"] = connect_args
    engine_kwargs.update({
        "poolclass": QueuePool,
        "pool_size": settings.db_pool_size,
        "max_overflow": settings.db_max_overflow,
        "pool_timeout": settings.db_pool_timeout,
        "pool_recycle": settings.db_pool_recycle,
    })

def resolve_db_url(url: str) -> str:
    """Adapts database URL to whichever PostgreSQL driver (psycopg 3 or psycopg2) is installed."""
    if not url.startswith("postgresql"):
        return url

    has_psycopg3 = False
    try:
        import psycopg
        has_psycopg3 = True
    except ImportError:
        pass

    has_psycopg2 = False
    try:
        import psycopg2
        has_psycopg2 = True
    except ImportError:
        pass

    if has_psycopg3 and not has_psycopg2:
        if url.startswith("postgresql+psycopg2://"):
            return url.replace("postgresql+psycopg2://", "postgresql+psycopg://", 1)
        elif url.startswith("postgresql://"):
            return url.replace("postgresql://", "postgresql+psycopg://", 1)
    elif has_psycopg2 and not has_psycopg3:
        if url.startswith("postgresql+psycopg://"):
            return url.replace("postgresql+psycopg://", "postgresql+psycopg2://", 1)
        elif url.startswith("postgresql://"):
            return url.replace("postgresql://", "postgresql+psycopg2://", 1)
    elif has_psycopg3 and has_psycopg2:
        # Both installed, normalize generic postgresql:// to explicit driver
        if url.startswith("postgresql://") and not url.startswith("postgresql+"):
            return url.replace("postgresql://", "postgresql+psycopg2://", 1)

    return url


db_url = resolve_db_url(settings.database_url)
engine = create_engine(db_url, **engine_kwargs)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency for database sessions.
    Guarantees rollback on unhandled exceptions and cleanup on request finish.
    """
    db = SessionLocal()
    try:
        yield db
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@contextmanager
def transaction_scope(db: Session | None = None) -> Generator[Session, None, None]:
    """Context manager for explicit transactional blocks.
    Commits on successful block completion, rolls back on exception.
    Can reuse an existing session or open a new one.
    """
    should_close = False
    if db is None:
        db = SessionLocal()
        should_close = True

    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        if should_close:
            db.close()
