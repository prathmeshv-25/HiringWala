"""Shared UTC datetime normalization and ISO-8601 serialization helpers."""

from datetime import datetime, timezone


def ensure_utc(dt: datetime | None) -> datetime | None:
    """Normalize a datetime to timezone-aware UTC, treating naive values as UTC."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def to_utc_iso(dt: datetime | None, default: str = "") -> str:
    """Serialize a datetime as an unambiguous UTC ISO-8601 string (+00:00)."""
    normalized = ensure_utc(dt)
    return normalized.isoformat() if normalized is not None else default
