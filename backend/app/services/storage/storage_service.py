import hashlib
import logging
import os
import re
import tempfile
import uuid
from dataclasses import dataclass
from datetime import timezone
from pathlib import Path
from urllib.parse import unquote

from fastapi import HTTPException, UploadFile, status
import httpx

from app.core.config import get_settings
from app.services.storage.avatar_image_service import (
    MAX_ORG_LOGO_UPLOAD_BYTES,
    validate_and_sanitize_avatar,
    validate_and_sanitize_organization_logo,
)

logger = logging.getLogger("hiringwala.storage")
settings = get_settings()

ALLOWED_MIME_TYPES = {
    "application/pdf": "pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx",
    "application/msword": "doc",
    "text/plain": "txt",
}

# Magic bytes (file signatures)
PDF_MAGIC = b"%PDF-"
DOCX_MAGIC = b"PK\x03\x04"


def validate_file_signature(content: bytes, filename: str) -> str:
    """Validates real file magic bytes to prevent spoofed file extensions.
    Returns detected extension ('pdf', 'docx', or 'txt').
    """
    ext = Path(filename).suffix.lower().lstrip(".")
    if ext == "pdf":
        if content.startswith(PDF_MAGIC):
            return "pdf"
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="File signature mismatch: file claimed to be PDF does not have valid %PDF- header.",
        )
    if ext in ("docx", "doc"):
        if content.startswith(DOCX_MAGIC):
            return "docx"
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="File signature mismatch: file claimed to be Word DOCX does not have valid container header.",
        )

    if content.startswith(PDF_MAGIC):
        return "pdf"
    if content.startswith(DOCX_MAGIC):
        return "docx"
    if ext == "txt":
        return "txt"

    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="Invalid file format. Only verified PDF (.pdf) and Word (.docx) documents are permitted.",
    )


def sanitize_filename(filename: str) -> str:
    clean = re.sub(r"[^\w\.-]", "_", Path(filename).name)
    return clean[:200]


def get_private_storage_dir() -> Path:
    storage_path = Path(settings.storage_dir) / "resumes"
    storage_path.mkdir(parents=True, exist_ok=True)
    return storage_path


def get_avatars_bucket() -> str:
    """Returns the configured private Supabase bucket name for candidate avatars."""
    bucket = (settings.supabase_avatars_bucket or "avatars").strip()
    return bucket or "avatars"


def get_private_avatars_dir() -> Path:
    """Returns the dedicated local storage directory for candidate avatars."""
    storage_path = Path(settings.storage_dir) / "avatars"
    storage_path.mkdir(parents=True, exist_ok=True)
    return storage_path


def get_org_logos_bucket() -> str:
    """Returns the configured private Supabase bucket name for organization logos."""
    bucket = (settings.supabase_org_logos_bucket or "organization-logos").strip()
    return bucket or "organization-logos"


def get_private_org_logos_dir() -> Path:
    """Returns the dedicated local storage directory for organization logos."""
    storage_path = Path(settings.storage_dir) / "organization-logos"
    storage_path.mkdir(parents=True, exist_ok=True)
    return storage_path


def has_supabase_service_role_config() -> bool:
    """Returns True when Supabase URL and service-role credentials are configured."""
    has_url = bool(settings.supabase_url and settings.supabase_url.strip())
    has_service_role = bool(settings.supabase_service_role_key and settings.supabase_service_role_key.strip())
    return has_url and has_service_role


def is_supabase_configured() -> bool:
    """Returns True when privileged Supabase Storage credentials (URL + service role) are configured.

    Private storage buckets require ``SUPABASE_SERVICE_ROLE_KEY`` in both production and
    development; anon/legacy keys are intentionally excluded so missing service-role config
    never falls back to anon privileges.
    """
    return has_supabase_service_role_config()


def get_supabase_auth_headers() -> dict[str, str]:
    """Returns service-role authorization headers for private Supabase Storage calls."""
    key = (settings.supabase_service_role_key or "").strip()
    if not key:
        return {}
    return {
        "Authorization": f"Bearer {key}",
        "apikey": key,
    }


def validate_supabase_object_path(storage_path: str, bucket: str | None = None) -> str:
    """Validates and normalizes a Supabase object path or key against traversal attacks.

    Returns the normalized bucket-relative object key.
    Raises StorageDeleteError('Security violation: ...') if the path is invalid.
    """
    if not isinstance(storage_path, str) or not storage_path.strip():
        raise StorageDeleteError("Security violation: invalid Supabase storage path (empty).")

    if storage_path != storage_path.strip():
        raise StorageDeleteError("Security violation: invalid Supabase storage path whitespace.")

    if any(ch in storage_path for ch in ("\x00", "\\", "?", "#")) or any(ord(ch) < 32 for ch in storage_path):
        raise StorageDeleteError("Security violation: illegal control or delimiter characters in storage path.")

    clean_key = storage_path
    if bucket:
        clean_bucket = bucket.strip().strip("/")
        if clean_bucket and clean_key.startswith(f"{clean_bucket}/"):
            clean_key = clean_key[len(clean_bucket) + 1 :]

    if not clean_key or clean_key.startswith("/") or clean_key.endswith("/"):
        raise StorageDeleteError("Security violation: malformed Supabase object key.")

    raw_segments = clean_key.split("/")
    unquoted = unquote(clean_key)
    if any(ch in unquoted for ch in ("\x00", "\\", "?", "#")) or any(ord(ch) < 32 for ch in unquoted):
        raise StorageDeleteError("Security violation: encoded illegal characters in storage path.")
    unquoted_segments = unquoted.split("/")

    if any(seg in ("", ".", "..") for seg in raw_segments) or any(
        seg in ("", ".", "..") for seg in unquoted_segments
    ):
        raise StorageDeleteError(
            f"Security violation: path traversal detected in Supabase storage path '{storage_path}'."
        )

    return clean_key


def validate_safe_local_storage_path(
    path_str: str,
    *,
    require_avatars_dir: bool = False,
    require_org_logos_dir: bool = False,
) -> Path:
    """Validates that a local storage path stays strictly inside allowed storage roots.

    Prevents path traversal and symlink attacks. When ``require_avatars_dir`` or
    ``require_org_logos_dir`` is True, the path must resolve strictly inside that
    dedicated directory and never inside sibling storage directories.
    """
    if require_avatars_dir and require_org_logos_dir:
        raise ValueError("Cannot require both avatars and organization-logos directories.")

    if not path_str or not path_str.strip():
        raise StorageDeleteError("Invalid storage path: path cannot be empty.")
    if "\x00" in path_str:
        raise StorageDeleteError("Security violation: null byte in storage path.")

    raw_path = Path(path_str)
    if raw_path.is_symlink():
        raise StorageDeleteError(f"Security violation: symlink detected at deletion target: {path_str}")

    try:
        resolved_path = raw_path.resolve()
    except Exception as err:
        raise StorageDeleteError(f"Failed to resolve storage path {path_str}: {err}") from err

    if resolved_path.is_symlink():
        raise StorageDeleteError(f"Security violation: resolved path is a symlink: {resolved_path}")

    resumes_root = (Path(settings.storage_dir) / "resumes").resolve()
    avatars_root = (Path(settings.storage_dir) / "avatars").resolve()
    org_logos_root = (Path(settings.storage_dir) / "organization-logos").resolve()

    scoped_roots = {
        "avatars": (avatars_root, [resumes_root, org_logos_root]),
        "organization-logos": (org_logos_root, [resumes_root, avatars_root]),
    }
    required_key = "avatars" if require_avatars_dir else ("organization-logos" if require_org_logos_dir else None)

    if required_key is not None:
        required_root, sibling_roots = scoped_roots[required_key]
        try:
            resolved_path.relative_to(required_root)
        except ValueError as err:
            raise StorageDeleteError(
                f"Security violation: path traversal detected outside {required_key} storage root: '{path_str}'"
            ) from err
        if resolved_path == required_root:
            raise StorageDeleteError(
                f"Security violation: target cannot be the {required_key} root directory."
            )
        for sibling in sibling_roots:
            try:
                resolved_path.relative_to(sibling)
                raise StorageDeleteError(
                    f"Security violation: {required_key} path cannot reside in sibling directory {sibling.name}."
                )
            except ValueError:
                pass
        allowed_roots = [required_root]
    else:
        allowed_roots = [
            resumes_root,
            avatars_root,
            org_logos_root,
            Path(settings.storage_dir).resolve(),
        ]
        if settings.app_env in ("development", "test", "testing"):
            allowed_roots.append(Path(tempfile.gettempdir()).resolve())

        is_safe = False
        for root in allowed_roots:
            try:
                resolved_path.relative_to(root)
                is_safe = True
                break
            except ValueError:
                continue

        if not is_safe:
            raise StorageDeleteError(
                f"Security violation: path traversal detected outside storage root: '{path_str}' "
                f"(resolved: '{resolved_path}')"
            )

    # Also verify no intermediate directory component in the input path is a symlink.
    probe = raw_path.parent
    while probe and probe != probe.parent:
        if probe.resolve() in allowed_roots:
            break
        if probe.is_symlink():
            raise StorageDeleteError(
                f"Security violation: symlink directory detected in storage path: {probe}"
            )
        probe = probe.parent

    return resolved_path


def upload_to_supabase_storage(
    content: bytes,
    object_key: str,
    content_type: str,
    bucket: str = "resumes",
    *,
    allow_bucket_creation: bool = True,
) -> tuple[str, str]:
    """Uploads binary content to a private Supabase Storage bucket.
    Returns (storage_path, "supabase"), or ("", "local") on failure.
    """
    if not is_supabase_configured():
        return "", "local"

    try:
        clean_key = validate_supabase_object_path(object_key, bucket=None)
    except StorageDeleteError as err:
        raise ValueError(str(err)) from err

    base_url = settings.supabase_url.rstrip("/")
    headers = get_supabase_auth_headers()
    headers["Content-Type"] = content_type
    headers["x-upsert"] = "true"

    upload_url = f"{base_url}/storage/v1/object/{bucket}/{clean_key}"

    try:
        with httpx.Client(timeout=15.0) as client:
            resp = client.post(upload_url, content=content, headers=headers)
            if resp.status_code in (200, 201):
                return f"{bucket}/{clean_key}", "supabase"
            if resp.status_code == 404:
                if not allow_bucket_creation:
                    logger.warning(
                        "Supabase storage upload failed (%s): status 404 (bucket missing; auto-creation disabled).",
                        bucket,
                    )
                    return "", "local"
                create_bucket_url = f"{base_url}/storage/v1/bucket"
                client.post(
                    create_bucket_url,
                    json={"id": bucket, "name": bucket, "public": False},
                    headers=headers,
                )
                retry_resp = client.post(upload_url, content=content, headers=headers)
                if retry_resp.status_code in (200, 201):
                    return f"{bucket}/{clean_key}", "supabase"
                logger.warning(
                    "Supabase storage upload failed (%s) after bucket check: status %s.",
                    bucket,
                    retry_resp.status_code,
                )
            else:
                logger.warning(
                    "Supabase storage upload failed (%s): status %s.",
                    bucket,
                    resp.status_code,
                )
    except Exception as e:
        logger.warning("Supabase storage upload fallback (%s): %s.", bucket, type(e).__name__)

    return "", "local"


def download_from_supabase_storage(
    storage_path: str,
    bucket: str = "resumes",
    *,
    timeout_seconds: float = 15.0,
) -> bytes:
    """Fetches private resume bytes from Supabase Storage without leaking upstream details."""
    if not storage_path or not str(storage_path).strip():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Resume file not found.",
        )

    if not is_supabase_configured():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Remote resume storage is unavailable.",
        )

    try:
        clean_key = validate_supabase_object_path(storage_path, bucket=bucket)
    except StorageDeleteError as err:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Resume file not found.",
        ) from err

    base_url = settings.supabase_url.rstrip("/")
    headers = get_supabase_auth_headers()
    download_url = f"{base_url}/storage/v1/object/{bucket}/{clean_key}"

    try:
        with httpx.Client(timeout=timeout_seconds) as client:
            resp = client.get(download_url, headers=headers)
            if resp.status_code == 200:
                return resp.content
            if resp.status_code == 404:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Resume file not found.",
                )
            logger.warning("Supabase resume download failed (%s): status %s.", bucket, resp.status_code)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Unable to retrieve resume right now.",
            )
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning("Supabase resume download error (%s): %s.", bucket, type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Unable to retrieve resume right now.",
        ) from exc


def _normalize_supabase_signed_url(base_url: str, signed_path: str) -> str:
    """Normalizes a Supabase Storage relative or absolute signedURL into an HTTPS URL."""
    if signed_path.startswith(("http://", "https://")):
        return signed_path
    if signed_path.startswith("/storage/v1"):
        return f"{base_url}{signed_path}"
    suffix = signed_path if signed_path.startswith("/") else f"/{signed_path}"
    return f"{base_url}/storage/v1{suffix}"


def create_supabase_signed_url(
    storage_path: str,
    expires_in: int = 60,
    bucket: str = "resumes",
) -> str:
    """Generates an authorized short-lived signed download URL for private Supabase objects."""
    if not storage_path or not is_supabase_configured():
        return ""

    try:
        clean_key = validate_supabase_object_path(storage_path, bucket=bucket)
    except StorageDeleteError:
        return ""

    base_url = settings.supabase_url.rstrip("/")
    headers = get_supabase_auth_headers()
    headers["Content-Type"] = "application/json"

    sign_url = f"{base_url}/storage/v1/object/sign/{bucket}/{clean_key}"
    try:
        with httpx.Client(timeout=10.0) as client:
            resp = client.post(sign_url, json={"expiresIn": expires_in}, headers=headers)
            if resp.status_code == 200:
                data = resp.json()
                signed_path = data.get("signedURL") or data.get("signedUrl")
                if signed_path:
                    return _normalize_supabase_signed_url(base_url, signed_path)
    except Exception as e:
        logger.warning("Supabase signed URL generation failed (%s): %s.", bucket, type(e).__name__)

    return ""


def create_supabase_signed_urls_batch(
    storage_paths: list[str],
    expires_in: int = 300,
    bucket: str = "avatars",
    timeout_seconds: float = 5.0,
) -> dict[str, str]:
    """Generates short-lived signed URLs for multiple Supabase objects in a single batch HTTP call.

    Uses Supabase Storage REST ``POST /storage/v1/object/sign/{bucket}`` with
    ``{"expiresIn": expires_in, "paths": unique_keys}``. Deduplicates input paths,
    validates against traversal, never logs signed URLs, and returns ``{}`` safely on
    transient errors so list endpoints degrade without failing.
    """
    if not storage_paths or not is_supabase_configured():
        return {}

    clean_to_originals: dict[str, list[str]] = {}
    for raw_path in storage_paths:
        if not raw_path:
            continue
        try:
            clean_key = validate_supabase_object_path(raw_path, bucket=bucket)
        except StorageDeleteError:
            continue
        clean_to_originals.setdefault(clean_key, []).append(raw_path)

    if not clean_to_originals:
        return {}

    unique_keys = list(clean_to_originals.keys())
    base_url = settings.supabase_url.rstrip("/")
    headers = get_supabase_auth_headers()
    headers["Content-Type"] = "application/json"
    batch_sign_url = f"{base_url}/storage/v1/object/sign/{bucket}"

    try:
        with httpx.Client(timeout=timeout_seconds) as client:
            resp = client.post(
                batch_sign_url,
                json={"expiresIn": expires_in, "paths": unique_keys},
                headers=headers,
            )
            if resp.status_code != 200:
                logger.warning(
                    "Supabase batch signed URL failed (%s): status %s.",
                    bucket,
                    resp.status_code,
                )
                return {}
            payload = resp.json()
    except Exception as exc:
        logger.warning(
            "Supabase batch signed URL error (%s): %s.",
            bucket,
            type(exc).__name__,
        )
        return {}

    if not isinstance(payload, list):
        logger.warning("Supabase batch signed URL returned unexpected payload type (%s).", bucket)
        return {}

    result: dict[str, str] = {}
    bucket_prefix = f"{bucket}/"
    for entry in payload:
        if not isinstance(entry, dict):
            continue
        if entry.get("error"):
            continue
        item_path = entry.get("path")
        signed_path = entry.get("signedURL") or entry.get("signedUrl")
        if not item_path or not signed_path or not isinstance(item_path, str) or not isinstance(signed_path, str):
            continue
        normalized_key = (
            item_path[len(bucket_prefix) :] if item_path.startswith(bucket_prefix) else item_path.lstrip("/")
        )
        full_url = _normalize_supabase_signed_url(base_url, signed_path)
        for orig in clean_to_originals.get(normalized_key, ()):
            result[orig] = full_url

    return result


def read_private_storage_bytes(
    storage_provider: str | None,
    storage_path: str | None,
    bucket: str,
    *,
    require_avatars_dir: bool = False,
    require_org_logos_dir: bool = False,
    timeout_seconds: float = 10.0,
) -> bytes:
    """Safely reads binary content from validated private local or Supabase storage.

    Never exposes raw storage paths, secrets, or internal error text on HTTP errors.
    """
    if not storage_path or not storage_path.strip():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Image file not found.")

    provider = (storage_provider or "local").strip().lower()
    if provider == "local":
        try:
            safe_p = validate_safe_local_storage_path(
                storage_path,
                require_avatars_dir=require_avatars_dir,
                require_org_logos_dir=require_org_logos_dir,
            )
        except StorageDeleteError as err:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Image file not found.") from err
        if not safe_p.is_file():
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Image file not found.")
        return safe_p.read_bytes()

    if provider == "supabase":
        if not is_supabase_configured():
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Remote image storage is unavailable.",
            )
        try:
            clean_key = validate_supabase_object_path(storage_path, bucket=bucket)
        except StorageDeleteError as err:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Image file not found.") from err

        base_url = settings.supabase_url.rstrip("/")
        download_url = f"{base_url}/storage/v1/object/{bucket}/{clean_key}"
        try:
            with httpx.Client(timeout=timeout_seconds) as client:
                resp = client.get(download_url, headers=get_supabase_auth_headers())
                if resp.status_code == 200:
                    return resp.content
                if resp.status_code == 404:
                    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Image file not found.")
                logger.warning("Supabase image read failed (%s): status %s.", bucket, resp.status_code)
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Unable to retrieve image right now.",
                )
        except HTTPException:
            raise
        except Exception as exc:
            logger.warning("Supabase image read error (%s): %s.", bucket, type(exc).__name__)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Unable to retrieve image right now.",
            ) from exc

    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Image file not found.")


class StorageDeleteError(Exception):
    """Raised when deletion from storage fails."""
    pass


class AvatarStorageError(HTTPException):
    """Raised when avatar storage fails in a fail-closed production environment."""

    def __init__(
        self,
        detail: str = "Avatar storage service is temporarily unavailable. Please try again later.",
        status_code: int = status.HTTP_503_SERVICE_UNAVAILABLE,
    ) -> None:
        super().__init__(status_code=status_code, detail=detail)


class OrganizationLogoStorageError(HTTPException):
    """Raised when organization logo storage fails in a fail-closed production environment."""

    def __init__(
        self,
        detail: str = "Organization logo storage service is temporarily unavailable. Please try again later.",
        status_code: int = status.HTTP_503_SERVICE_UNAVAILABLE,
    ) -> None:
        super().__init__(status_code=status_code, detail=detail)


class ResumeStorageError(HTTPException):
    """Raised when resume storage fails in a fail-closed production environment."""

    def __init__(
        self,
        detail: str = "Resume storage service is temporarily unavailable. Please try again later.",
        status_code: int = status.HTTP_503_SERVICE_UNAVAILABLE,
    ) -> None:
        super().__init__(status_code=status_code, detail=detail)


def is_production_env() -> bool:
    """Returns True when runtime environment is production."""
    return (settings.app_env or "development").strip().lower() == "production"


def delete_from_storage(
    storage_provider: str,
    storage_path: str,
    bucket: str = "resumes",
    raise_on_error: bool = False,
    *,
    require_avatars_dir: bool = False,
    require_org_logos_dir: bool = False,
    timeout_seconds: float = 10.0,
) -> bool:
    """Deletes a file from either local disk or private Supabase storage.
    Idempotent: returns True if file is successfully deleted or already absent.
    If raise_on_error is True, raises StorageDeleteError on failures.
    """
    if require_avatars_dir and require_org_logos_dir:
        raise ValueError("Cannot require both avatars and organization-logos directories.")

    if not storage_path:
        return True

    # Local file deletion
    if storage_provider == "local":
        try:
            if require_avatars_dir or require_org_logos_dir:
                local_p = validate_safe_local_storage_path(
                    storage_path,
                    require_avatars_dir=require_avatars_dir,
                    require_org_logos_dir=require_org_logos_dir,
                )
            else:
                local_p = Path(storage_path)
            if local_p.is_file():
                local_p.unlink()
            return True
        except StorageDeleteError:
            if raise_on_error:
                raise
            return False
        except Exception as e:
            logger.warning("Local storage deletion error: %s.", type(e).__name__)
            if raise_on_error:
                raise StorageDeleteError(f"Failed to delete local file {storage_path}: {e}") from e
            return False

    # Supabase private storage deletion (never touches local filesystem)
    if storage_provider == "supabase":
        try:
            clean_key = validate_supabase_object_path(storage_path, bucket=bucket)
        except StorageDeleteError:
            if raise_on_error:
                raise
            return False

        if not is_supabase_configured():
            if is_production_env():
                logger.error("Supabase storage deletion attempted in production without configuration.")
                if raise_on_error:
                    raise StorageDeleteError("Supabase storage is not configured in production.")
                return False
            return True

        try:
            base_url = settings.supabase_url.rstrip("/")
            url = f"{base_url}/storage/v1/object/{bucket}/{clean_key}"
            with httpx.Client(timeout=timeout_seconds) as client:
                res = client.delete(url, headers=get_supabase_auth_headers())
                if res.is_success or res.status_code == 404:
                    return True
                logger.warning("Supabase storage delete failed with status %s.", res.status_code)
                if raise_on_error:
                    raise StorageDeleteError(f"Supabase storage delete failed with status {res.status_code}")
                return False
        except StorageDeleteError:
            if raise_on_error:
                raise
            return False
        except Exception as e:
            logger.warning("Supabase storage deletion error: %s.", type(e).__name__)
            if raise_on_error:
                raise StorageDeleteError(f"Supabase storage deletion error: {e}") from e
            return False

    return True


def cleanup_uncommitted_upload(
    dest_path: Path | None = None,
    storage_provider: str | None = None,
    storage_path: str | None = None,
    storage_bucket: str | None = "resumes",
) -> bool:
    """Safely removes only the newly uploaded local staging file and remote object created by an aborted request.

    Never raises, so storage cleanup failures cannot mask upstream consent/provider/DB exceptions.
    """
    cleaned_ok = True
    if storage_provider and storage_path:
        try:
            delete_from_storage(
                storage_provider=storage_provider,
                storage_path=storage_path,
                bucket=storage_bucket or "resumes",
                raise_on_error=True,
            )
        except Exception as exc:
            cleaned_ok = False
            logger.warning(
                "Orphaned upload storage cleanup failed (%s): %s",
                storage_provider,
                type(exc).__name__,
            )

    if dest_path is not None:
        try:
            if dest_path.is_file():
                dest_path.unlink()
        except Exception as exc:
            cleaned_ok = False
            logger.warning(
                "Orphaned local staging upload cleanup failed: %s",
                type(exc).__name__,
            )

    return cleaned_ok


def cleanup_temporary_resume_file(
    temp_path: Path | None,
    *,
    active_storage_path: str | None = None,
) -> bool:
    """Safely unlinks a temporary local resume extraction file when no longer needed.

    Never deletes a file still referenced by ``active_storage_path``, and never raises
    on OS cleanup failures so post-commit responses are not masked.
    """
    if temp_path is None:
        return True
    try:
        if active_storage_path:
            active_str = active_storage_path.strip()
            if active_str and (active_str == str(temp_path) or Path(active_str).resolve() == temp_path.resolve()):
                return True
        if temp_path.is_file():
            temp_path.unlink()
        return True
    except Exception as exc:
        logger.warning(
            "Temporary local resume staging cleanup failed: %s",
            type(exc).__name__,
        )
        return False


async def save_uploaded_resume(
    file: UploadFile,
    candidate_id: str | uuid.UUID | None = None,
) -> tuple[Path, str, str, int, str, str, str, str]:
    """Streams, validates magic bytes, and privately saves an uploaded resume
    using memory-efficient chunk streaming to prevent RAM exhaustion.

    In ``APP_ENV=production``, private Supabase Storage with a configured
    service-role credential is mandatory; missing config, auth errors, timeouts,
    missing buckets, or upload failures fail closed with ``ResumeStorageError``
    (HTTP 503) without falling back to local disk or auto-creating buckets.

    When Supabase upload succeeds, the returned ``destination_path`` is a temporary
    `.tmp_*` extraction file on disk that the caller must clean up in ``finally``
    once extraction and DB persistence finish.

    Returns:
    (destination_path, sanitized_filename, file_type, file_size, sha256_hash, storage_provider, storage_path, storage_bucket)
    """
    in_production = is_production_env()
    has_service_role = bool((settings.supabase_service_role_key or "").strip())
    if in_production and (not is_supabase_configured() or not has_service_role):
        logger.error("Production resume upload rejected: Supabase storage or service-role key is not configured.")
        raise ResumeStorageError(
            "Resume upload is unavailable because remote object storage is not configured."
        )

    max_bytes = settings.max_upload_size_mb * 1024 * 1024
    storage_dir = get_private_storage_dir()
    cid_str = str(candidate_id) if candidate_id else "general"

    raw_filename = file.filename or "resume.pdf"
    # Basic extension pre-check
    ext = Path(raw_filename).suffix.lower().lstrip(".")
    if ext not in ("pdf", "docx", "doc", "txt"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid file format. Only verified PDF (.pdf) and Word (.docx) documents are permitted.",
        )

    # 1. Read first chunk (64KB) to validate file signature and magic bytes early
    CHUNK_SIZE = 64 * 1024
    first_chunk = await file.read(CHUNK_SIZE)
    if not first_chunk or len(first_chunk) == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file is empty.",
        )

    file_type = validate_file_signature(first_chunk, raw_filename)
    sanitized = sanitize_filename(raw_filename)
    unique_filename = f"{uuid.uuid4()}_{sanitized}"
    temp_path = storage_dir / f".tmp_{unique_filename}"
    destination_path = storage_dir / unique_filename

    hasher = hashlib.sha256()
    hasher.update(first_chunk)
    total_size = len(first_chunk)

    if total_size > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"File exceeds maximum allowed size of {settings.max_upload_size_mb} MB.",
        )

    # 2. Stream chunks directly to temporary private staging file
    try:
        with open(temp_path, "wb") as out_f:
            out_f.write(first_chunk)
            while True:
                chunk = await file.read(CHUNK_SIZE)
                if not chunk:
                    break
                total_size += len(chunk)
                if total_size > max_bytes:
                    raise HTTPException(
                        status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                        detail=f"File exceeds maximum allowed size of {settings.max_upload_size_mb} MB.",
                    )
                hasher.update(chunk)
                out_f.write(chunk)
    except HTTPException:
        cleanup_temporary_resume_file(temp_path)
        raise
    except Exception as exc:
        cleanup_temporary_resume_file(temp_path)
        raise HTTPException(status_code=500, detail="Failed to save uploaded resume securely.") from exc

    sha256_hash = hasher.hexdigest()
    storage_bucket = (settings.supabase_resumes_bucket or "resumes").strip() or "resumes"
    storage_provider = "local"
    storage_path = ""

    # 3. Upload to private Supabase Storage when configured
    if is_supabase_configured():
        content_type = (
            "application/pdf"
            if file_type == "pdf"
            else "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        )
        supabase_key = f"{cid_str}/{unique_filename}"
        try:
            content = temp_path.read_bytes()
            sb_path, sb_provider = upload_to_supabase_storage(
                content=content,
                object_key=supabase_key,
                content_type=content_type,
                bucket=storage_bucket,
                allow_bucket_creation=not in_production,
            )
            if sb_provider == "supabase" and sb_path:
                storage_provider = "supabase"
                storage_path = sb_path
        except Exception as sb_err:
            if in_production:
                cleanup_temporary_resume_file(temp_path)
                logger.error(
                    "Production resume upload raised %s for bucket '%s'; refusing local disk fallback.",
                    type(sb_err).__name__,
                    storage_bucket,
                )
                raise ResumeStorageError(
                    "Unable to store resume right now. Please try again shortly."
                ) from sb_err
            logger.warning(
                "Resume Supabase upload fallback after %s (%s).",
                type(sb_err).__name__,
                storage_bucket,
            )

        if storage_provider != "supabase" and in_production:
            cleanup_temporary_resume_file(temp_path)
            logger.error(
                "Production resume upload failed for bucket '%s'; refusing local disk fallback.",
                storage_bucket,
            )
            raise ResumeStorageError(
                "Unable to store resume right now. Please try again shortly."
            )

    if storage_provider == "supabase":
        return (
            temp_path,
            sanitized,
            file_type,
            total_size,
            sha256_hash,
            storage_provider,
            storage_path,
            storage_bucket,
        )

    # Development/testing local fallback: promote temp staging file to permanent local path
    try:
        os.replace(temp_path, destination_path)
    except Exception as exc:
        cleanup_temporary_resume_file(temp_path)
        raise HTTPException(status_code=500, detail="Failed to finalize local resume file.") from exc

    return (
        destination_path,
        sanitized,
        file_type,
        total_size,
        sha256_hash,
        "local",
        str(destination_path),
        storage_bucket,
    )


@dataclass(frozen=True)
class StoredAvatarResult:
    """Metadata describing a sanitized and durably stored candidate avatar object."""

    storage_provider: str
    storage_path: str
    storage_bucket: str
    mime_type: str
    file_size: int
    extension: str
    width: int
    height: int


@dataclass(frozen=True)
class StoredOrganizationLogoResult:
    """Metadata describing a sanitized and durably stored organization logo object."""

    storage_provider: str
    storage_path: str
    storage_bucket: str
    mime_type: str
    file_size: int
    extension: str
    width: int
    height: int
    has_transparency: bool


def _store_sanitized_image(
    *,
    content: bytes,
    mime_type: str,
    extension: str,
    file_size: int,
    entity_uuid: str,
    bucket: str,
    local_root_fn,
    require_avatars_dir: bool,
    require_org_logos_dir: bool,
    storage_error_cls: type[HTTPException],
    label: str,
) -> tuple[str, str, str]:
    """Stores pre-validated image bytes in private Supabase storage or isolated local directory.

    Fails closed with ``storage_error_cls`` (HTTP 503) in ``APP_ENV=production`` without
    writing to ephemeral local disk.
    """
    object_filename = f"{uuid.uuid4()}.{extension}"
    object_key = f"{entity_uuid}/{object_filename}"
    validate_supabase_object_path(object_key, bucket=None)

    in_production = is_production_env()
    supabase_configured = is_supabase_configured()

    if in_production and not supabase_configured:
        logger.error("Production %s upload rejected: remote object storage service role is not configured.", label)
        raise storage_error_cls(
            f"{label.capitalize()} upload is unavailable because remote object storage is not configured."
        )

    if supabase_configured:
        try:
            sb_path, sb_provider = upload_to_supabase_storage(
                content=content,
                object_key=object_key,
                content_type=mime_type,
                bucket=bucket,
                allow_bucket_creation=not in_production,
            )
        except Exception as exc:
            if in_production:
                logger.error(
                    "Production %s upload raised %s for bucket '%s'; refusing local disk fallback.",
                    label,
                    type(exc).__name__,
                    bucket,
                )
                raise storage_error_cls(
                    f"Unable to store {label} right now. Please try again shortly."
                ) from exc
            logger.warning(
                "%s Supabase upload fallback after exception (%s): %s.",
                label.capitalize(),
                bucket,
                type(exc).__name__,
            )
            sb_path, sb_provider = "", "local"

        if sb_provider == "supabase" and sb_path:
            return "supabase", sb_path, bucket
        if in_production:
            logger.error(
                "Production %s upload failed for bucket '%s'; refusing local disk fallback.",
                label,
                bucket,
            )
            raise storage_error_cls(
                f"Unable to store {label} right now. Please try again shortly."
            )

    dir_root = local_root_fn().resolve()
    entity_dir = dir_root / entity_uuid
    entity_dir.mkdir(parents=True, exist_ok=True)
    dest_path = (entity_dir / object_filename).resolve()
    validate_safe_local_storage_path(
        str(dest_path),
        require_avatars_dir=require_avatars_dir,
        require_org_logos_dir=require_org_logos_dir,
    )

    tmp_path = entity_dir / f".tmp_{uuid.uuid4().hex[:8]}_{object_filename}"
    try:
        tmp_path.write_bytes(content)
        os.replace(tmp_path, dest_path)
    except Exception:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise

    return "local", str(dest_path), bucket


def save_candidate_avatar(
    raw_bytes: bytes,
    user_id: uuid.UUID | str,
) -> StoredAvatarResult:
    """Validate, sanitize, and privately store a candidate profile photo.

    Uses ``settings.supabase_avatars_bucket`` (private) when Supabase is configured,
    returning ``avatars/{user_id}/{uuid}.webp`` (or ``{bucket}/{user_id}/{uuid}.webp``).
    In ``APP_ENV=production``, Supabase configuration and upload success are mandatory
    and never silently fall back to ephemeral local disk. In development/testing, falls
    back to a dedicated local avatars directory outside ``resumes``.
    """
    try:
        normalized_uid = str(uuid.UUID(str(user_id)))
    except (ValueError, TypeError, AttributeError) as err:
        raise ValueError("Invalid candidate user_id for avatar storage.") from err

    sanitized = validate_and_sanitize_avatar(raw_bytes)
    provider, path, bucket = _store_sanitized_image(
        content=sanitized.content,
        mime_type=sanitized.mime_type,
        extension=sanitized.extension,
        file_size=sanitized.file_size,
        entity_uuid=normalized_uid,
        bucket=get_avatars_bucket(),
        local_root_fn=get_private_avatars_dir,
        require_avatars_dir=True,
        require_org_logos_dir=False,
        storage_error_cls=AvatarStorageError,
        label="avatar image",
    )
    return StoredAvatarResult(
        storage_provider=provider,
        storage_path=path,
        storage_bucket=bucket,
        mime_type=sanitized.mime_type,
        file_size=sanitized.file_size,
        extension=sanitized.extension,
        width=sanitized.width,
        height=sanitized.height,
    )


def save_organization_logo(
    raw_bytes: bytes,
    organization_id: uuid.UUID | str,
) -> StoredOrganizationLogoResult:
    """Validate, sanitize, and privately store an organization company logo.

    Uses ``settings.supabase_org_logos_bucket`` (private) when Supabase is configured,
    returning ``organization-logos/{org_id}/{uuid}.webp`` (or ``{bucket}/{org_id}/{uuid}.webp``).
    In ``APP_ENV=production``, fails closed (HTTP 503) without falling back to local disk.
    In development/testing, falls back to ``<storage_dir>/organization-logos/{org_id}/{uuid}.webp``.
    """
    try:
        normalized_org_id = str(uuid.UUID(str(organization_id)))
    except (ValueError, TypeError, AttributeError) as err:
        raise ValueError("Invalid organization_id for organization logo storage.") from err

    sanitized = validate_and_sanitize_organization_logo(raw_bytes)
    provider, path, bucket = _store_sanitized_image(
        content=sanitized.content,
        mime_type=sanitized.mime_type,
        extension=sanitized.extension,
        file_size=sanitized.file_size,
        entity_uuid=normalized_org_id,
        bucket=get_org_logos_bucket(),
        local_root_fn=get_private_org_logos_dir,
        require_avatars_dir=False,
        require_org_logos_dir=True,
        storage_error_cls=OrganizationLogoStorageError,
        label="organization logo",
    )
    return StoredOrganizationLogoResult(
        storage_provider=provider,
        storage_path=path,
        storage_bucket=bucket,
        mime_type=sanitized.mime_type,
        file_size=sanitized.file_size,
        extension=sanitized.extension,
        width=sanitized.width,
        height=sanitized.height,
        has_transparency=sanitized.has_transparency,
    )


def append_avatar_version(stream_url: str, user) -> str:
    """Appends a safe cache-busting timestamp version param based on ``avatar_updated_at``."""
    updated_at = getattr(user, "avatar_updated_at", None)
    if updated_at is None:
        return stream_url
    try:
        version = int(updated_at.timestamp() * 1000)
    except Exception:
        return stream_url
    sep = "&" if "?" in stream_url else "?"
    return f"{stream_url}{sep}v={version}"


def resolve_user_avatar_delivery(
    user,
    *,
    local_stream_url: str,
    expires_in: int = 300,
) -> tuple[bool, str | None]:
    """Resolves dynamic delivery URL for a single User without persisting signed URLs.

    Returns ``(has_avatar, delivery_url)``.
    """
    raw_path = (getattr(user, "avatar_storage_path", None) or "").strip()
    if not raw_path:
        legacy_url = getattr(user, "avatar_url", None)
        return bool(legacy_url), legacy_url

    provider = (getattr(user, "avatar_storage_provider", None) or "local").strip().lower()
    if provider == "supabase":
        bucket = (getattr(user, "avatar_storage_bucket", None) or get_avatars_bucket()).strip() or get_avatars_bucket()
        signed = create_supabase_signed_url(
            storage_path=raw_path,
            expires_in=expires_in,
            bucket=bucket,
        )
        return True, (signed or None)

    if provider == "local":
        return True, append_avatar_version(local_stream_url, user)

    return False, None


def resolve_batch_candidate_avatars(
    candidates: list,
    *,
    local_url_template: str = "/api/recruiter/candidates/{candidate_id}/avatar",
    expires_in: int = 300,
) -> dict[uuid.UUID, tuple[bool, str | None]]:
    """Batch-resolves `(has_avatar, avatar_url)` for candidate User objects.

    Deduplicates Supabase object keys and issues one batch sign request per bucket.
    Never logs or caches signed URLs.
    """
    results: dict[uuid.UUID, tuple[bool, str | None]] = {}
    sb_paths_by_bucket: dict[str, list[str]] = {}
    sb_candidates: dict[uuid.UUID, tuple[str, str]] = {}

    for cand in candidates:
        if cand is None or cand.id in results:
            continue
        raw_path = (getattr(cand, "avatar_storage_path", None) or "").strip()
        if not raw_path:
            legacy_url = getattr(cand, "avatar_url", None)
            results[cand.id] = (bool(legacy_url), legacy_url)
            continue

        provider = (getattr(cand, "avatar_storage_provider", None) or "local").strip().lower()
        if provider == "local":
            base_local = local_url_template.format(candidate_id=cand.id)
            results[cand.id] = (True, append_avatar_version(base_local, cand))
        elif provider == "supabase":
            bucket = (
                (getattr(cand, "avatar_storage_bucket", None) or get_avatars_bucket()).strip()
                or get_avatars_bucket()
            )
            sb_paths_by_bucket.setdefault(bucket, []).append(raw_path)
            sb_candidates[cand.id] = (bucket, raw_path)
        else:
            results[cand.id] = (False, None)

    signed_by_bucket: dict[str, dict[str, str]] = {}
    for bucket, paths in sb_paths_by_bucket.items():
        signed_by_bucket[bucket] = create_supabase_signed_urls_batch(
            paths,
            expires_in=expires_in,
            bucket=bucket,
        )

    for cand_id, (bucket, raw_path) in sb_candidates.items():
        signed_url = signed_by_bucket.get(bucket, {}).get(raw_path)
        results[cand_id] = (True, signed_url or None)

    return results


_ALLOWED_LOGO_RESPONSE_MIMES = frozenset({"image/webp", "image/png", "image/jpeg"})


def validate_organization_logo_storage_reference(
    *,
    org_id: uuid.UUID | str,
    storage_path: str,
    storage_provider: str | None = "local",
    storage_bucket: str | None = None,
    check_local_exists: bool = False,
) -> tuple[str, str | None, Path | None, str | None]:
    """Validates canonical organization-logo path containment and organization UUID ownership.

    Returns ``(provider, normalized_bucket, safe_local_path, clean_supabase_key)``.
    Raises ``StorageDeleteError`` on any malformed path, reserved bucket/prefix, or org-UUID mismatch.
    """
    try:
        org_uuid_str = str(uuid.UUID(str(org_id)))
    except (ValueError, TypeError, AttributeError) as err:
        raise StorageDeleteError("Security violation: invalid organization UUID for logo reference.") from err

    raw_path = (storage_path or "").strip()
    if not raw_path:
        raise StorageDeleteError("Security violation: empty organization logo storage path.")

    provider = (storage_provider or "local").strip().lower()
    if provider == "local":
        safe_p = validate_safe_local_storage_path(
            raw_path,
            require_org_logos_dir=True,
        )
        org_logos_root = get_private_org_logos_dir().resolve()
        try:
            rel = safe_p.resolve().relative_to(org_logos_root)
        except ValueError as err:
            raise StorageDeleteError("Security violation: logo path outside organization-logos directory.") from err

        if len(rel.parts) != 2 or not rel.parts[1]:
            raise StorageDeleteError("Security violation: invalid local organization logo path layout.")
        try:
            path_org_uuid = str(uuid.UUID(rel.parts[0]))
        except (ValueError, TypeError) as err:
            raise StorageDeleteError("Security violation: invalid organization UUID segment in local logo path.") from err
        if path_org_uuid != org_uuid_str:
            raise StorageDeleteError("Security violation: local organization logo path belongs to another organization.")
        if check_local_exists and not safe_p.is_file():
            raise StorageDeleteError("Organization logo file does not exist.")
        return "local", (storage_bucket or get_org_logos_bucket()).strip() or get_org_logos_bucket(), safe_p, None

    if provider == "supabase":
        bucket = (storage_bucket or get_org_logos_bucket()).strip() or get_org_logos_bucket()
        if (
            bucket in ("avatars", "resumes")
            or any(ch in bucket for ch in ("/", "\\", "?", "#", "\x00"))
            or any(ord(ch) < 32 or ch.isspace() for ch in bucket)
        ):
            raise StorageDeleteError("Security violation: invalid Supabase bucket for organization logo.")

        clean_key = validate_supabase_object_path(raw_path, bucket=bucket)
        key_parts = clean_key.split("/")
        if (
            len(key_parts) != 2
            or not key_parts[1]
            or raw_path.startswith(("avatars/", "resumes/"))
            or clean_key.startswith(("avatars/", "resumes/"))
        ):
            raise StorageDeleteError("Security violation: invalid Supabase organization logo key layout.")
        try:
            key_org_uuid = str(uuid.UUID(key_parts[0]))
        except (ValueError, TypeError) as err:
            raise StorageDeleteError("Security violation: invalid organization UUID segment in Supabase logo key.") from err
        if key_org_uuid != org_uuid_str:
            raise StorageDeleteError("Security violation: Supabase organization logo key belongs to another organization.")
        return "supabase", bucket, None, clean_key

    raise StorageDeleteError(f"Security violation: unsupported organization logo storage provider '{provider}'.")


def compute_organization_logo_etag(org) -> str | None:
    """Computes an opaque, deterministic strong ETag solely from persisted Organization logo metadata."""
    if org is None:
        return None
    raw_path = (getattr(org, "logo_storage_path", None) or "").strip()
    if not raw_path:
        return None

    updated_at = getattr(org, "logo_updated_at", None)
    if updated_at is not None:
        try:
            if updated_at.tzinfo is None:
                updated_at = updated_at.replace(tzinfo=timezone.utc)
            updated_part = str(int(updated_at.timestamp() * 1_000_000))
        except Exception:
            updated_part = "none"
    else:
        updated_part = "none"

    material = "|".join(
        [
            str(getattr(org, "id", "")),
            raw_path,
            (getattr(org, "logo_storage_provider", None) or "local").strip().lower(),
            (getattr(org, "logo_storage_bucket", None) or "").strip(),
            str(getattr(org, "logo_file_size", None) or ""),
            (getattr(org, "logo_mime_type", None) or "").strip().lower(),
            updated_part,
        ]
    )
    digest = hashlib.sha256(material.encode("utf-8")).hexdigest()[:32]
    return f'"{digest}"'


def build_organization_logo_public_url(org) -> tuple[bool, str | None]:
    """Builds the public backend-streamed logo URL without exposing paths, buckets, or signed URLs."""
    if org is None:
        return False, None
    raw_path = (getattr(org, "logo_storage_path", None) or "").strip()
    if not raw_path:
        return False, None

    stream_url = f"/api/organizations/{org.id}/logo"
    etag = compute_organization_logo_etag(org)
    etag_short = etag.strip('"')[:8] if etag else ""
    updated_at = getattr(org, "logo_updated_at", None)
    if updated_at is not None:
        try:
            version = int(updated_at.timestamp() * 1000)
            suffix = f"{version}-{etag_short}" if etag_short else str(version)
            return True, f"{stream_url}?v={suffix}"
        except Exception:
            pass
    if etag_short:
        return True, f"{stream_url}?v={etag_short}"
    return True, stream_url


def validate_organization_logo_read_metadata(org) -> tuple[str, str | None, Path | None, str | None]:
    """Validates DB logo reference metadata (without downloading Supabase bytes); raises HTTP 404 on invalid/missing."""
    if org is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Organization logo not found.",
            headers={"Cache-Control": "no-store"},
        )
    try:
        return validate_organization_logo_storage_reference(
            org_id=org.id,
            storage_path=getattr(org, "logo_storage_path", None) or "",
            storage_provider=getattr(org, "logo_storage_provider", None) or "local",
            storage_bucket=getattr(org, "logo_storage_bucket", None),
            check_local_exists=True,
        )
    except StorageDeleteError as err:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Organization logo not found.",
            headers={"Cache-Control": "no-store"},
        ) from err


def read_private_organization_logo_bytes(
    org,
    *,
    max_bytes: int = MAX_ORG_LOGO_UPLOAD_BYTES,
    timeout_seconds: float = 10.0,
) -> tuple[bytes, str]:
    """Strictly validates DB logo metadata and reads bounded bytes from private storage.

    Returns ``(image_bytes, safe_mime_type)``. Never trusts arbitrary paths, never
    exposes storage paths/buckets/secrets in errors, and caps responses at ``max_bytes``.
    """
    provider, bucket, safe_p, clean_key = validate_organization_logo_read_metadata(org)

    raw_mime = (getattr(org, "logo_mime_type", None) or "").strip().lower()
    safe_mime = raw_mime if raw_mime in _ALLOWED_LOGO_RESPONSE_MIMES else "image/webp"

    if provider == "local" and safe_p is not None:
        try:
            file_size = safe_p.stat().st_size
            if file_size <= 0 or file_size > max_bytes:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Organization logo cannot be served.",
                )
            chunks: list[bytes] = []
            total = 0
            with safe_p.open("rb") as fh:
                while True:
                    chunk = fh.read(64 * 1024)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > max_bytes:
                        raise HTTPException(
                            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                            detail="Organization logo exceeds maximum size limit.",
                        )
                    chunks.append(chunk)
            payload = b"".join(chunks)
        except HTTPException:
            raise
        except OSError as err:
            logger.warning("Local org logo read error: %s.", type(err).__name__)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Unable to retrieve organization logo right now.",
            ) from err

        if not payload:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Organization logo not found.")
        return payload, safe_mime

    if provider == "supabase" and bucket and clean_key:
        if not is_supabase_configured():
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Remote image storage is unavailable.",
            )

        base_url = settings.supabase_url.rstrip("/")
        download_url = f"{base_url}/storage/v1/object/{bucket}/{clean_key}"

        def _validate_and_collect_chunks(resp) -> bytes:
            if resp.status_code == 404:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Organization logo not found.")
            if resp.status_code != 200:
                logger.warning("Supabase org logo read failed (%s): status %s.", bucket, resp.status_code)
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Unable to retrieve organization logo right now.",
                )
            content_len = resp.headers.get("content-length") if hasattr(resp, "headers") else None
            if content_len:
                try:
                    if int(content_len) > max_bytes:
                        raise HTTPException(
                            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                            detail="Organization logo exceeds maximum size limit.",
                        )
                except ValueError:
                    pass
            chunks: list[bytes] = []
            total = 0
            for chunk in resp.iter_bytes(64 * 1024):
                if not chunk:
                    continue
                total += len(chunk)
                if total > max_bytes:
                    raise HTTPException(
                        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                        detail="Organization logo exceeds maximum size limit.",
                    )
                chunks.append(chunk)
            payload = b"".join(chunks)
            if not payload:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Organization logo not found.")
            return payload

        try:
            with httpx.Client(timeout=timeout_seconds) as client:
                if hasattr(client, "stream") and callable(client.stream):
                    with client.stream("GET", download_url, headers=get_supabase_auth_headers()) as resp:
                        payload = _validate_and_collect_chunks(resp)
                else:
                    resp = client.get(download_url, headers=get_supabase_auth_headers())
                    payload = _validate_and_collect_chunks(resp)
            return payload, safe_mime
        except HTTPException:
            raise
        except Exception as exc:
            logger.warning("Supabase org logo read error (%s): %s.", bucket, type(exc).__name__)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Unable to retrieve organization logo right now.",
            ) from exc

    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Organization logo not found.")
