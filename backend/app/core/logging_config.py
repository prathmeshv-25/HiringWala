import contextvars
import json
import logging
import sys
from datetime import datetime, timezone

from app.core.config import get_settings

# Context variable for propagating Request ID across async coroutines
current_request_id: contextvars.ContextVar[str] = contextvars.ContextVar(
    "current_request_id", default="-"
)


class RequestIdFilter(logging.Filter):
    """Injects the active request ID into every LogRecord."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = current_request_id.get()
        return True


class JsonFormatter(logging.Formatter):
    """Simple JSON formatter for production environments."""

    def format(self, record: logging.LogRecord) -> str:
        log_obj = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "request_id": getattr(record, "request_id", "-"),
            "message": record.getMessage(),
        }
        if record.exc_info:
            log_obj["exception"] = self.formatException(record.exc_info)
        return json.dumps(log_obj)


def setup_logging():
    """
    Initializes structured logging for HiringWala.
    Supports readable console text formatting for development and JSON for production.
    """
    settings = get_settings()
    log_level = getattr(logging, settings.log_level.upper(), logging.INFO)

    root_logger = logging.getLogger()
    root_logger.setLevel(log_level)

    # Avoid duplicate handlers on re-entry or reload
    for handler in list(root_logger.handlers):
        if getattr(handler, "_hiringwala_handler", False):
            root_logger.removeHandler(handler)

    console_handler = logging.StreamHandler(sys.stdout)
    console_handler._hiringwala_handler = True
    console_handler.setLevel(log_level)
    console_handler.addFilter(RequestIdFilter())

    if settings.log_format.lower() == "json":
        console_handler.setFormatter(JsonFormatter())
    else:
        text_format = "%(asctime)s [%(levelname)s] [%(name)s] [req_id=%(request_id)s] %(message)s"
        console_handler.setFormatter(logging.Formatter(text_format, datefmt="%Y-%m-%d %H:%M:%S"))

    root_logger.addHandler(console_handler)

    # Ensure uvicorn loggers don't duplicate logs
    logging.getLogger("uvicorn.access").handlers = []

    app_logger = logging.getLogger("hiringwala")
    app_logger.setLevel(log_level)
    return app_logger

