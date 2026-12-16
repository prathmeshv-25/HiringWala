import os
import sys
from pathlib import Path

# Add backend directory to path
backend_dir = Path(__file__).resolve().parent
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

import uvicorn
from app.core.config import get_settings

settings = get_settings()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", settings.port))
    host = os.environ.get("HOST", settings.host)
    print(f"Starting {settings.app_name} on http://{host}:{port} ...")
    uvicorn.run(
        "app.main:app",
        host=host,
        port=port,
        reload=settings.app_env == "development",
        app_dir=str(backend_dir),
        log_level="info",
        # SEC-F01: Disable Uvicorn's internal proxy header handling so that our custom
        # application-level _is_trusted_proxy check in Starlette middleware remains the
        # sole authoritative, consistent proxy trust boundary.
        proxy_headers=False,
    )
