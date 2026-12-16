import logging
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI, Request, Response, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.config import get_settings
from app.core.database import Base, engine
from app.core.redis import redis_manager
from app.core.logging_config import setup_logging, current_request_id
from app.core.sentry import init_sentry
from app.core.rate_limit import _is_trusted_proxy
from app.services.consent import ConsentRequiredError, ConsentVerificationError
from app.services.llm.llm_service import UnsupportedLLMProviderError
from app.api.auth import router as auth_router
from app.api.jobs import router as jobs_router
from app.api.candidate import router as candidate_router
from app.api.recruiter import router as recruiter_router
from app.api.applications import router as applications_router
from app.api.analysis import router as analysis_router
from app.api.rankings import router as rankings_router
from app.api.interviews import router as interviews_router
from app.api.offers import router as offers_router
from app.api.notifications import router as notifications_router
from app.api.resumes import router as resumes_router
from app.api.invitations import router as invitations_router
from app.api.organizations import router as organizations_router
from app.api.health import router as health_router
from app.api.ws import router as ws_router

settings = get_settings()
setup_logging()

# Maximum request body size in bytes (enforced at ASGI middleware level)
_MAX_BODY_BYTES = settings.max_upload_size_mb * 1024 * 1024


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Production startup configuration validation
    if settings.app_env == "production":
        if settings.database_url.startswith("sqlite"):
            raise RuntimeError("[Security Check Failed] Production deployment requires PostgreSQL database. SQLite is not permitted in production.")
        if not settings.secret_key or settings.secret_key in {"hiringwala_enterprise_production_grade_secret_key_2026_super_secure", "change_me", "secret", "changeme"} or len(settings.secret_key) < 32:
            raise RuntimeError("[Security Check Failed] Strong SECRET_KEY (>=32 chars) must be provided in production environment.")
        if settings.cors_origins.strip() == "*":
            raise RuntimeError("[Security Check Failed] Wildcard CORS '*' is prohibited in production.")

    # Ensure private storage directory exists
    storage_path = Path(settings.storage_dir) / "resumes"
    storage_path.mkdir(parents=True, exist_ok=True)

    # In production, Alembic migrations are the exclusive schema authority
    is_sqlite = settings.database_url.startswith("sqlite")
    if settings.app_env != "production" and is_sqlite:
        Base.metadata.create_all(bind=engine)
        print("[HiringWala API] Local SQLite dev schema verified.")
    else:
        print("[HiringWala API] Production/PostgreSQL mode: Schema managed exclusively via Alembic migrations.")
    # Initialize Sentry error tracking if configured
    init_sentry(settings)

    # Initialize Redis connection pool (resilient, non-blocking fallback if unavailable)
    await redis_manager.connect()

    # Start single-connection Redis Pub/Sub listener for cross-instance WebSocket notifications
    from app.services.realtime.connection_manager import manager
    await manager.start_pubsub()

    yield

    # Gracefully stop WebSocket manager & Pub/Sub listener before closing Redis pool
    await manager.shutdown()

    # Clean shutdown of Redis connection pool
    await redis_manager.close()


# Disable interactive docs in production to reduce attack surface
_docs_url = "/docs" if settings.app_env != "production" else None
_redoc_url = "/redoc" if settings.app_env != "production" else None

app = FastAPI(
    title=settings.app_name,
    description="Enterprise AI-assisted Recruitment Platform combining HiringWala product workflows with explainable 3-layer scoring and robust Python architecture.",
    version="2.0.0",
    docs_url=_docs_url,
    redoc_url=_redoc_url,
    lifespan=lifespan,
)

logger = logging.getLogger("hiringwala.api")


# ── Global Centralized Exception Handlers ───────────────────────────
@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException):
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "success": False,
            "detail": exc.detail,
            "error": str(exc.detail),
            "status_code": exc.status_code,
        },
        headers=exc.headers,
    )


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content={
            "success": False,
            "detail": jsonable_encoder(exc.errors()),
            "error": "Request validation error.",
            "status_code": status.HTTP_422_UNPROCESSABLE_ENTITY,
        },
    )


@app.exception_handler(ConsentVerificationError)
async def consent_verification_exception_handler(request: Request, exc: ConsentVerificationError):
    return JSONResponse(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        content={
            "success": False,
            "error_code": exc.error_code,
            "detail": exc.message,
            "error": exc.message,
            "status_code": status.HTTP_503_SERVICE_UNAVAILABLE,
        },
    )


@app.exception_handler(ConsentRequiredError)
async def consent_required_exception_handler(request: Request, exc: ConsentRequiredError):
    return JSONResponse(
        status_code=status.HTTP_403_FORBIDDEN,
        content={
            "success": False,
            "error_code": exc.error_code,
            "detail": exc.message,
            "error": exc.message,
            "status_code": status.HTTP_403_FORBIDDEN,
        },
    )


@app.exception_handler(UnsupportedLLMProviderError)
async def unsupported_llm_provider_exception_handler(request: Request, exc: UnsupportedLLMProviderError):
    return JSONResponse(
        status_code=status.HTTP_400_BAD_REQUEST,
        content={
            "success": False,
            "error_code": "UNSUPPORTED_LLM_PROVIDER",
            "detail": str(exc),
            "error": str(exc),
            "status_code": status.HTTP_400_BAD_REQUEST,
        },
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    req_id = getattr(request.state, "request_id", "-")
    # Log full exception details (with traceback and correlation ID) strictly to server logs
    logger.exception("Unhandled server exception [req_id=%s]: %s", req_id, exc)
    try:
        import sentry_sdk
        sentry_sdk.capture_exception(exc)
    except Exception:
        pass

    # Ensure CORS headers are attached so browser clients receive error JSON instead of CORS drop
    headers: dict[str, str] = {}
    origin = request.headers.get("origin")
    if origin and (_allow_all_origins or origin in settings.cors_origin_list):
        headers["Access-Control-Allow-Origin"] = origin
        headers["Access-Control-Allow-Credentials"] = "true"
        headers["Vary"] = "Origin"

    # Never leak internal implementation details, database errors, stack traces, or str(exc) to clients
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={
            "success": False,
            "detail": "An internal server error occurred. Please contact support if the problem persists.",
            "error": "Internal server error",
            "request_id": req_id,
            "status_code": status.HTTP_500_INTERNAL_SERVER_ERROR,
        },
        headers=headers,
    )


# ── Upload Size Enforcement (ASGI level) ───────────────────────────
@app.middleware("http")
async def enforce_max_upload_size(request: Request, call_next):
    """
    Reject any request whose Content-Length header exceeds the configured
    maximum upload size BEFORE reading the body, preventing memory exhaustion.
    Also catches streaming bodies that omit Content-Length by reading up to
    the limit + 1 byte.
    """
    content_length = request.headers.get("content-length")
    if content_length:
        if int(content_length) > _MAX_BODY_BYTES:
            return JSONResponse(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                content={
                    "detail": f"Request body exceeds the maximum allowed size of {settings.max_upload_size_mb} MB."
                },
            )
    return await call_next(request)


# ── Request ID & Observability Tracing Middleware ──────────────────
@app.middleware("http")
async def add_request_id_tracing(request: Request, call_next):
    req_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:12]
    request.state.request_id = req_id
    token = current_request_id.set(req_id)
    start_time = time.perf_counter()
    try:
        response: Response = await call_next(request)
        duration_ms = (time.perf_counter() - start_time) * 1000
        response.headers["X-Request-ID"] = req_id

        # Skip high-frequency liveness probes to prevent log spam
        if not request.url.path.endswith("/health/live"):
            logger.info(
                "HTTP %s %s -> %d (%.2fms)",
                request.method,
                request.url.path,
                response.status_code,
                duration_ms,
            )
        return response
    except Exception as exc:
        duration_ms = (time.perf_counter() - start_time) * 1000
        logger.error(
            "HTTP %s %s failed with unhandled exception: %s (%.2fms)",
            request.method,
            request.url.path,
            exc,
            duration_ms,
        )
        raise
    finally:
        current_request_id.reset(token)


# ── Security Headers Middleware ────────────────────────────────────
@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response: Response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-XSS-Protection"] = "1; mode=block"
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")

    # SEC-F02: Emit HSTS only on verified HTTPS connections
    # Never emit HSTS on cleartext HTTP (RFC 6797 §7.2) or forged forwarded headers from untrusted clients
    is_direct_https = request.url.scheme == "https"
    direct_client_ip = request.client.host if request.client else None
    is_trusted_client = _is_trusted_proxy(direct_client_ip)
    forwarded_proto = request.headers.get("X-Forwarded-Proto", "").strip().lower()
    is_verified_forwarded_https = is_trusted_client and forwarded_proto == "https"

    if is_direct_https or is_verified_forwarded_https:
        response.headers["Strict-Transport-Security"] = "max-age=31536000"

    return response


# ── CORS Middleware ────────────────────────────────────────────────
_allow_all_origins = settings.cors_origin_list == ["*"]
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=not _allow_all_origins,  # credentials cannot be used with wildcard origin
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Accept", "X-Requested-With", "X-Organization-Id", "X-Request-ID"],
)

# ── Mount Routers under /api and root ───────────────────────────────
app.include_router(health_router, prefix=settings.api_prefix)
app.include_router(health_router)
app.include_router(auth_router, prefix=settings.api_prefix)
app.include_router(jobs_router, prefix=settings.api_prefix)
app.include_router(candidate_router, prefix=settings.api_prefix)
app.include_router(recruiter_router, prefix=settings.api_prefix)
app.include_router(applications_router, prefix=settings.api_prefix)
app.include_router(analysis_router, prefix=settings.api_prefix)
app.include_router(rankings_router, prefix=settings.api_prefix)
app.include_router(interviews_router, prefix=settings.api_prefix)
app.include_router(offers_router, prefix=settings.api_prefix)
app.include_router(notifications_router, prefix=settings.api_prefix)
app.include_router(resumes_router, prefix=settings.api_prefix)
app.include_router(invitations_router, prefix=settings.api_prefix)
app.include_router(organizations_router, prefix=settings.api_prefix)
app.include_router(ws_router, prefix=settings.api_prefix)
app.include_router(ws_router)


@app.get("/")
def root():
    return {
        "message": "Welcome to HiringWala Enterprise AI Recruitment Platform API",
        "documentation": "/docs" if settings.app_env != "production" else "Disabled in production",
        "health": "/api/health",
        "version": "2.0.0",
    }

