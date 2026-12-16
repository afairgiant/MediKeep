from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.api import api_router
from app.core.config import settings
from app.core.http.error_handling import setup_error_handling
from app.core.http.middleware import TrailingSlashMiddleware
from app.core.http.static_files import setup_static_files
from app.core.logging.activity_middleware import ActivityTrackingMiddleware
from app.core.logging.config import LoggingConfig, get_logger
from app.core.logging.middleware import RequestLoggingMiddleware
from app.core.logging.request_id_middleware import RequestIDMiddleware
from app.core.logging.uvicorn_logging import configure_uvicorn_logging
from app.core.startup import startup_event
from app.mcp.routes import register_mcp_routes
from app.mcp.server import mcp_lifespan

# Initialize logging configuration
logging_config = LoggingConfig()

# Configure Uvicorn logging to match our format
configure_uvicorn_logging()

# Initialize logger
logger = get_logger(__name__, "app")


@asynccontextmanager
async def lifespan(app: FastAPI):
    await startup_event()
    try:
        async with mcp_lifespan():
            yield
    finally:
        try:
            from app.services.backup_scheduler_service import BackupSchedulerService

            scheduler = BackupSchedulerService.get_instance()
            await scheduler.shutdown()
        except Exception as e:
            logger.warning(f"Error shutting down backup scheduler: {e}")

        try:
            from app.services.medication_reminder_scheduler import (
                MedicationReminderSchedulerService,
            )

            med_scheduler = MedicationReminderSchedulerService.get_instance()
            await med_scheduler.shutdown()
        except Exception as e:
            logger.warning(f"Error shutting down medication reminder scheduler: {e}")

        try:
            from app.services.visit_reminder_scheduler import (
                VisitReminderSchedulerService,
            )

            await VisitReminderSchedulerService.get_instance().shutdown()
        except Exception as e:
            logger.warning(f"Error shutting down visit reminder scheduler: {e}")

        try:
            from app.services.data_retention_scheduler import (
                DataRetentionSchedulerService,
            )

            await DataRetentionSchedulerService.get_instance().shutdown()
        except Exception as e:
            logger.warning(f"Error shutting down data retention scheduler: {e}")

        try:
            from app.services.lockout_watch import LockoutWatchService

            await LockoutWatchService.get_instance().shutdown()
        except Exception as e:
            logger.warning(f"Error shutting down sign-in lockout watch: {e}")

        try:
            from app.services.imaging_import_jobs import import_jobs

            import_jobs.shutdown()
        except Exception as e:
            logger.warning(f"Error cancelling queued imaging imports: {e}")


# Create FastAPI app
app = FastAPI(
    title=settings.APP_NAME,
    version=settings.VERSION,
    openapi_url="/api/v1/openapi.json" if settings.ENABLE_API_DOCS else None,
    lifespan=lifespan,
)

# Add middleware stack (execution order is reverse of registration)
# RequestIDMiddleware first - adds unique ID to all requests for tracing
app.add_middleware(RequestIDMiddleware)
app.add_middleware(RequestLoggingMiddleware)
app.add_middleware(ActivityTrackingMiddleware)
app.add_middleware(TrailingSlashMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Accept", "X-Request-ID"],
    expose_headers=[
        "X-Request-ID",
        "Content-Disposition",
        # Rate-limit responses are only actionable if the client can read them.
        # Requests are same-origin in production, but the dev server talks to
        # :8000 cross-origin, where anything not listed here is invisible to
        # JavaScript. Without these, a 429's wait time renders in production and
        # silently reads null throughout development.
        "Retry-After",
        "X-RateLimit-Limit",
        "X-RateLimit-Remaining",
        "X-RateLimit-Reset",
        "X-Error-Code",
    ],
)

# Setup comprehensive error handling system
setup_error_handling(app)

# Include API routers
app.include_router(api_router, prefix="/api/v1")


# Must be registered before setup_static_files(), whose catch-all matches every GET
@app.get("/health")
def health():
    """Health check endpoint"""
    logger.debug(
        "Health check requested", extra={"category": "app", "event": "health_check"}
    )
    return {"status": "ok", "app": settings.APP_NAME, "version": settings.VERSION}


register_mcp_routes(app)

setup_static_files(app)
