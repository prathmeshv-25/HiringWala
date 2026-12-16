import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.rate_limit import rate_limit
from app.db.models.organization import Organization
from app.services.storage.storage_service import (
    compute_organization_logo_etag,
    read_private_organization_logo_bytes,
    validate_organization_logo_read_metadata,
)

router = APIRouter(prefix="/organizations", tags=["Organizations"])


def _matches_if_none_match(header_value: str | None, current_etag: str) -> bool:
    if not header_value:
        return False
    for raw_tag in header_value.split(","):
        tag = raw_tag.strip()
        if not tag:
            continue
        if tag == "*":
            return True
        if tag.startswith(("W/", "w/")):
            tag = tag[2:].strip()
        if tag == current_etag:
            return True
    return False


@router.get(
    "/{org_id}/logo",
    dependencies=[Depends(rate_limit(times=120, seconds=60, prefix="org_logo_public"))],
)
def get_public_organization_logo(
    org_id: str,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
):
    """Publicly streams an organization's company logo with ETag validation and zero metadata exposure."""
    try:
        org_uuid = uuid.UUID(org_id)
    except (ValueError, TypeError) as err:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid organization ID format.",
        ) from err

    org = db.query(Organization).filter(Organization.id == org_uuid).first()
    if not org or not (org.logo_storage_path or "").strip():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Organization logo not found.",
            headers={"Cache-Control": "no-store"},
        )

    validate_organization_logo_read_metadata(org)
    etag = compute_organization_logo_etag(org)

    common_headers = {
        "Cache-Control": "public, max-age=0, must-revalidate",
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'none'",
        "Cross-Origin-Resource-Policy": "cross-origin",
        "Referrer-Policy": "strict-origin-when-cross-origin",
    }
    if etag:
        common_headers["ETag"] = etag
        if _matches_if_none_match(request.headers.get("if-none-match"), etag):
            return Response(status_code=status.HTTP_304_NOT_MODIFIED, headers=common_headers)

    img_bytes, safe_mime = read_private_organization_logo_bytes(org)

    return StreamingResponse(
        iter([img_bytes]),
        media_type=safe_mime,
        headers={
            "Content-Length": str(len(img_bytes)),
            **common_headers,
        },
    )
