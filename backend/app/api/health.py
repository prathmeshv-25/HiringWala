from datetime import datetime, timezone
from typing import Annotated
from fastapi import APIRouter, Depends, Response, status
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.redis import redis_manager

settings = get_settings()
router = APIRouter(tags=["Health"])


async def _check_redis_status() -> str:
    """Safely check Redis health without throwing exceptions or blocking."""
    if not settings.redis_enabled:
        return "disabled"
    try:
        is_pong = await redis_manager.ping()
        return "healthy" if is_pong else "unreachable"
    except Exception:
        return "unreachable"


@router.get("/health", response_model=dict)
async def health_check(db: Annotated[Session, Depends(get_db)]):
    """
    General application health check endpoint.
    Reports core application status, database connectivity, and optional Redis caching layer.
    """
    db_status = "healthy"
    try:
        db.execute(text("SELECT 1"))
    except Exception:
        db_status = "unreachable"

    redis_status = await _check_redis_status()

    # App is healthy if DB is reachable; degraded if DB or optional cache is degraded
    overall_status = "healthy" if db_status == "healthy" else "degraded"

    return {
        "status": overall_status,
        "app": settings.app_name,
        "environment": settings.app_env,
        "database": db_status,
        "redis": redis_status,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "version": "2.0.0",
    }


@router.get("/health/live", response_model=dict)
def liveness_check():
    """
    Liveness probe: Confirms that the FastAPI process is running and responsive.
    Kubernetes / Docker container orchestrator probe.
    """
    return {
        "status": "alive",
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@router.get("/health/ready", response_model=dict)
async def readiness_check(
    response: Response,
    db: Annotated[Session, Depends(get_db)],
):
    """
    Readiness probe: Checks whether the application can actively serve API requests.
    Requires database connectivity. Redis is optional; Redis unavailability will not fail readiness.
    """
    db_status = "healthy"
    try:
        db.execute(text("SELECT 1"))
    except Exception:
        db_status = "unreachable"

    redis_status = await _check_redis_status()

    # If the database is unreachable, the application cannot serve requests -> 503
    if db_status != "healthy":
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {
            "status": "unready",
            "database": db_status,
            "redis": redis_status,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    # Database is healthy -> 200 OK
    return {
        "status": "ready",
        "database": db_status,
        "redis": redis_status,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
