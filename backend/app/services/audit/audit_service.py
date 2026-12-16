import json
import uuid
from typing import Any
from fastapi import Request
from sqlalchemy.orm import Session

from app.core.rate_limit import get_client_ip
from app.db.models.audit_log import AuditLog

_SENSITIVE_DETAIL_KEYS = frozenset({
    "password",
    "password_hash",
    "token",
    "access_token",
    "refresh_token",
    "invite_token",
    "invitation_token",
    "secret",
    "secret_key",
    "authorization",
    "api_key",
    "ticket",
})


def _scrub_audit_value(value: Any) -> Any:
    """Recursively redacts secret/credential keys before persisting audit JSON."""
    if isinstance(value, dict):
        cleaned: dict[str, Any] = {}
        for k, v in value.items():
            key_str = str(k)
            if key_str.lower() in _SENSITIVE_DETAIL_KEYS:
                cleaned[key_str] = "[REDACTED]"
            else:
                cleaned[key_str] = _scrub_audit_value(v)
        return cleaned
    if isinstance(value, list):
        return [_scrub_audit_value(item) for item in value]
    return value


def record_audit_log(
    db: Session,
    action: str,
    entity_type: str,
    entity_id: str | uuid.UUID | None = None,
    user_id: str | uuid.UUID | None = None,
    organization_id: str | uuid.UUID | None = None,
    details: dict[str, Any] | None = None,
    request: Request | None = None,
) -> AuditLog:
    """Adds an audit log entry to the current database session transaction without committing.

    The caller owns the transaction boundary (commit/rollback) so audit records remain
    atomic with the audited business operation.
    """
    ip_address = None
    user_agent = None

    if request:
        ip_address = get_client_ip(request)
        if ip_address:
            ip_address = ip_address[:100]
        raw_ua = request.headers.get("user-agent")
        if raw_ua:
            user_agent = raw_ua[:500]

    sanitized_details = _scrub_audit_value(details) if details is not None else None

    log_entry = AuditLog(
        organization_id=uuid.UUID(str(organization_id)) if organization_id else None,
        user_id=uuid.UUID(str(user_id)) if user_id else None,
        action=action,
        entity_type=entity_type,
        entity_id=str(entity_id) if entity_id else None,
        ip_address=ip_address,
        user_agent=user_agent,
        details=json.dumps(sanitized_details, default=str) if sanitized_details is not None else None,
    )

    db.add(log_entry)
    db.flush()
    return log_entry
