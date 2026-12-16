"""
Avatar image validation and sanitization service.

Validates uploaded candidate profile images using strict binary inspection
(ignoring client filenames and Content-Type headers), enforces size/pixel/animation
guards against decompression bombs and active content (SVG/GIF), applies EXIF
orientation safely, strips all metadata (EXIF/GPS/XMP), resizes proportionally
within 512x512 without distortion, and re-encodes to sanitized WebP bytes.
"""

from __future__ import annotations

import io
import warnings
from dataclasses import dataclass

from fastapi import HTTPException, status
from PIL import Image, ImageFile, ImageOps, UnidentifiedImageError

MAX_AVATAR_UPLOAD_BYTES: int = 5 * 1024 * 1024  # 5 MB
MAX_AVATAR_DIMENSION: int = 512
MAX_AVATAR_SOURCE_DIMENSION: int = 10_000
MAX_AVATAR_SOURCE_PIXELS: int = 25_000_000

MAX_ORG_LOGO_UPLOAD_BYTES: int = 5 * 1024 * 1024  # 5 MB
MAX_ORG_LOGO_WIDTH: int = 1024
MAX_ORG_LOGO_HEIGHT: int = 512
MAX_ORG_LOGO_WEBP_QUALITY: int = 90

ALLOWED_INPUT_FORMATS: tuple[str, ...] = ("JPEG", "PNG", "WEBP")
OUTPUT_MIME_TYPE: str = "image/webp"
OUTPUT_EXTENSION: str = "webp"
OUTPUT_PIL_FORMAT: str = "WEBP"
OUTPUT_WEBP_QUALITY: int = 85


class AvatarValidationError(HTTPException):
    """Raised when an avatar upload fails binary, format, size, or safety checks."""

    def __init__(self, detail: str, status_code: int = status.HTTP_400_BAD_REQUEST) -> None:
        super().__init__(status_code=status_code, detail=detail)


class OrganizationLogoValidationError(AvatarValidationError):
    """Raised when an organization logo upload fails binary, format, size, or safety checks."""


@dataclass(frozen=True)
class SanitizedAvatar:
    """Result of validating, sanitizing, resizing, and re-encoding an avatar image."""

    content: bytes
    mime_type: str
    extension: str
    file_size: int
    width: int
    height: int
    source_format: str


@dataclass(frozen=True)
class SanitizedOrganizationLogo:
    """Result of validating, sanitizing, resizing, and re-encoding an organization logo."""

    content: bytes
    mime_type: str
    extension: str
    file_size: int
    width: int
    height: int
    source_format: str
    has_transparency: bool


def _looks_like_svg(raw_bytes: bytes) -> bool:
    head = raw_bytes[:2048].lstrip().lower()
    if head.startswith(b"<svg"):
        return True
    if head.startswith(b"<?xml") and b"<svg" in head:
        return True
    return False


def _ensure_safe_dimensions(
    width: int,
    height: int,
    *,
    error_cls: type[AvatarValidationError] = AvatarValidationError,
    label: str = "Avatar",
) -> None:
    if width <= 0 or height <= 0:
        raise error_cls(f"{label} image has invalid dimensions.")
    if width > MAX_AVATAR_SOURCE_DIMENSION or height > MAX_AVATAR_SOURCE_DIMENSION:
        raise error_cls(
            f"{label} image dimensions exceed maximum safe processing limit."
        )
    pixel_count = width * height
    if pixel_count > MAX_AVATAR_SOURCE_PIXELS:
        raise error_cls(
            f"{label} image pixel count exceeds maximum safe processing limit."
        )
    max_pil_pixels = Image.MAX_IMAGE_PIXELS
    if max_pil_pixels is not None and pixel_count > max_pil_pixels:
        raise error_cls(
            f"{label} image exceeds safe decompression pixel limit."
        )


def _reject_if_animated(
    img: Image.Image,
    *,
    error_cls: type[AvatarValidationError] = AvatarValidationError,
    purpose: str = "profile photos",
) -> None:
    if getattr(img, "is_animated", False) or getattr(img, "n_frames", 1) > 1:
        raise error_cls(
            f"Animated images are not permitted for {purpose}."
        )


def _validate_and_sanitize_image(
    raw_bytes: bytes,
    *,
    max_bytes: int,
    max_width: int,
    max_height: int,
    quality: int,
    label: str,
    purpose: str,
    error_cls: type[AvatarValidationError],
) -> tuple[bytes, int, int, str, bool]:
    if not isinstance(raw_bytes, (bytes, bytearray)):
        raise error_cls(f"{label} image payload must be binary bytes.")

    payload = bytes(raw_bytes) if isinstance(raw_bytes, bytearray) else raw_bytes
    if len(payload) == 0:
        raise error_cls(f"Uploaded {label.lower()} image is empty.")

    if len(payload) > max_bytes:
        max_mb = max_bytes // (1024 * 1024)
        raise error_cls(
            f"{label} image exceeds maximum allowed size of {max_mb} MB.",
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
        )

    if _looks_like_svg(payload):
        raise error_cls(
            f"SVG images are not permitted for {purpose}."
        )

    if ImageFile.LOAD_TRUNCATED_IMAGES:
        raise RuntimeError("LOAD_TRUNCATED_IMAGES must remain disabled for image validation.")

    # Pass 1: Header verification, format allowlist, animation guard, bomb guard, and structural verify().
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(payload), formats=ALLOWED_INPUT_FORMATS) as verified_img:
                detected_format = (verified_img.format or "").upper()
                if detected_format not in ALLOWED_INPUT_FORMATS:
                    raise error_cls(
                        "Unsupported image format. Only static JPEG, PNG, and WebP images are permitted."
                    )
                _reject_if_animated(verified_img, error_cls=error_cls, purpose=purpose)
                _ensure_safe_dimensions(*verified_img.size, error_cls=error_cls, label=label)
                verified_img.verify()
    except AvatarValidationError:
        raise
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise error_cls(
            f"{label} image rejected due to unsafe decompression size."
        ) from exc
    except UnidentifiedImageError as exc:
        raise error_cls(
            "Unsupported or invalid image file. Only static JPEG, PNG, and WebP images are permitted."
        ) from exc
    except (OSError, SyntaxError, EOFError, ValueError) as exc:
        raise error_cls(
            f"Malformed or corrupted {label.lower()} image file."
        ) from exc

    # Pass 2: Full pixel decode, EXIF transpose, metadata stripping, proportional resize, and WebP re-encode.
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(payload), formats=ALLOWED_INPUT_FORMATS) as img:
                _reject_if_animated(img, error_cls=error_cls, purpose=purpose)
                _ensure_safe_dimensions(*img.size, error_cls=error_cls, label=label)
                img.load()

                transposed = ImageOps.exif_transpose(img) or img
                has_alpha = transposed.mode in ("RGBA", "LA", "PA") or (
                    transposed.mode == "P" and "transparency" in transposed.info
                )
                target_mode = "RGBA" if has_alpha else "RGB"
                converted = (
                    transposed if transposed.mode == target_mode else transposed.convert(target_mode)
                )

                # Construct a clean pixel-only image so EXIF, GPS, XMP, ICC, and text chunks are stripped.
                clean_img = Image.frombytes(target_mode, converted.size, converted.tobytes())
                if clean_img.width > max_width or clean_img.height > max_height:
                    clean_img.thumbnail((max_width, max_height), Image.Resampling.LANCZOS)

                out_buf = io.BytesIO()
                clean_img.save(
                    out_buf,
                    format=OUTPUT_PIL_FORMAT,
                    quality=quality,
                    method=4,
                )
                sanitized_bytes = out_buf.getvalue()
                final_w, final_h = clean_img.size
    except AvatarValidationError:
        raise
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise error_cls(
            f"{label} image rejected due to unsafe decompression size."
        ) from exc
    except (OSError, SyntaxError, EOFError, ValueError) as exc:
        raise error_cls(
            f"Malformed or partially decoded {label.lower()} image file."
        ) from exc

    if not sanitized_bytes:
        raise error_cls(f"Failed to encode sanitized {label.lower()} image.")

    return sanitized_bytes, final_w, final_h, detected_format, has_alpha


def validate_and_sanitize_avatar(
    raw_bytes: bytes,
    *,
    max_bytes: int = MAX_AVATAR_UPLOAD_BYTES,
    max_dimension: int = MAX_AVATAR_DIMENSION,
) -> SanitizedAvatar:
    """Validate and sanitize raw avatar image bytes into a static WebP image.

    Ignores filenames and client MIME headers. Only JPEG, PNG, and static WebP
    images are accepted. All EXIF/GPS/XMP metadata is stripped after applying
    EXIF orientation, and images larger than ``max_dimension`` are resized
    proportionally without distortion.
    """
    sanitized_bytes, final_w, final_h, detected_format, _ = _validate_and_sanitize_image(
        raw_bytes,
        max_bytes=max_bytes,
        max_width=max_dimension,
        max_height=max_dimension,
        quality=OUTPUT_WEBP_QUALITY,
        label="Avatar",
        purpose="profile photos",
        error_cls=AvatarValidationError,
    )
    return SanitizedAvatar(
        content=sanitized_bytes,
        mime_type=OUTPUT_MIME_TYPE,
        extension=OUTPUT_EXTENSION,
        file_size=len(sanitized_bytes),
        width=final_w,
        height=final_h,
        source_format=detected_format,
    )


def validate_and_sanitize_organization_logo(
    raw_bytes: bytes,
    *,
    max_bytes: int = MAX_ORG_LOGO_UPLOAD_BYTES,
    max_width: int = MAX_ORG_LOGO_WIDTH,
    max_height: int = MAX_ORG_LOGO_HEIGHT,
) -> SanitizedOrganizationLogo:
    """Validate and sanitize raw company logo bytes into an alpha-preserving WebP image.

    Supports JPEG, PNG (including transparent backgrounds), and static WebP.
    Preserves aspect ratio cleanly for both square and wide company wordmarks
    within ``max_width`` x ``max_height``, strips all metadata, and rejects SVG,
    GIF, animated images, malformed binaries, and decompression bombs.
    """
    sanitized_bytes, final_w, final_h, detected_format, has_alpha = _validate_and_sanitize_image(
        raw_bytes,
        max_bytes=max_bytes,
        max_width=max_width,
        max_height=max_height,
        quality=MAX_ORG_LOGO_WEBP_QUALITY,
        label="Organization logo",
        purpose="organization logos",
        error_cls=OrganizationLogoValidationError,
    )
    return SanitizedOrganizationLogo(
        content=sanitized_bytes,
        mime_type=OUTPUT_MIME_TYPE,
        extension=OUTPUT_EXTENSION,
        file_size=len(sanitized_bytes),
        width=final_w,
        height=final_h,
        source_format=detected_format,
        has_transparency=has_alpha,
    )
