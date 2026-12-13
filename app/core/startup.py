import os
import tempfile

from app.core import auth_mode
from app.core.config import settings
from app.core.database.database import (
    check_database_connection,
    check_sequences_on_startup,
    create_default_user,
    database_migrations,
)
from app.core.database.migrations import run_startup_data_migrations
from app.core.events import get_event_registry, setup_event_system
from app.core.logging.config import get_logger
from app.core.logging.constants import LogFields, sanitize_log_input
from app.core.utils.datetime_utils import set_application_startup_time
from app.core.utils.security import redact_database_url
from app.services.imaging_storage import remove_stale_import_staging
from app.services.notification_handlers import create_notification_handler

logger = get_logger(__name__, "app")


def _emit_auth_mode_warnings(db=None):
    """Log the auth-mode configurations that are legal but worth saying out loud.

    Called from both startup exits. Pass a session to include the checks that need
    one; the SKIP_MIGRATIONS path has no database and correctly passes none.
    """
    for event, message in auth_mode.warnings(db):
        logger.warning(
            message,
            extra={LogFields.CATEGORY: "app", LogFields.EVENT: event},
        )


def _log_client_ip_resolution():
    """Log which peers this instance believes forwarded headers from.

    The default trusts private ranges, so a directly exposed container whose callers
    arrive as a Docker bridge address is trusting more than its operator may think.
    Nothing else in the app would say so.
    """
    for entry in settings.TRUSTED_PROXY_PARSE_ERRORS:
        # Echoed so the operator can see which entry was rejected, but bounded: a
        # legitimate address or CIDR fits well inside this, and a value pasted here
        # by mistake should not reach the log in full.
        rejected = sanitize_log_input(entry, max_length=64)
        logger.warning(
            f"Ignoring unreadable TRUSTED_PROXY_IPS entry {rejected!r}. Expected an "
            "address or CIDR (10.0.0.0/8, 192.168.1.5, fd00::/8). Requests from "
            "that peer will key off its socket address.",
            extra={
                LogFields.CATEGORY: "app",
                LogFields.EVENT: "trusted_proxy_entry_unreadable",
            },
        )

    configured = bool(settings.TRUSTED_PROXY_IPS.strip())
    source = "TRUSTED_PROXY_IPS" if configured else "private ranges (default)"
    trusted = len(settings.TRUSTED_PROXY_NETWORKS)

    logger.info(
        f"Client IP resolution: forwarded headers honored from {source}, "
        f"{trusted} network(s). Set TRUSTED_PROXY_IPS to pin your proxy, or "
        "'none' to ignore these headers entirely.",
        extra={
            LogFields.CATEGORY: "app",
            LogFields.EVENT: "client_ip_resolution_configured",
            "trusted_proxy_source": source,
            "trusted_proxies": trusted,
        },
    )


def _warn_if_temp_dir_unwritable():
    """Log a warning when the temp directory cannot be written. Never raises."""
    try:
        with tempfile.TemporaryFile():
            pass
    except OSError as e:
        logger.warning(
            "Temporary directory is not writable: large uploads, backups, "
            "restores and OCR will fail. Mount a writable tmpfs or volume at /tmp "
            "(or set TMPDIR to a writable path).",
            extra={
                LogFields.CATEGORY: "app",
                LogFields.EVENT: "temp_dir_unwritable",
                LogFields.ERROR: f"{type(e).__name__}: {e}",
            },
        )


def _remove_stale_imaging_staging():
    """Delete imaging import and export work directories left by a restart. Never raises."""
    try:
        removed = remove_stale_import_staging()
    except OSError as e:
        logger.warning(
            "Could not remove leftover imaging import or export directories",
            extra={
                LogFields.CATEGORY: "app",
                LogFields.EVENT: "imaging_staging_cleanup_failed",
                LogFields.ERROR: type(e).__name__,
            },
        )
        return
    if removed:
        logger.info(
            "Removed leftover imaging import or export directories",
            extra={
                LogFields.CATEGORY: "app",
                LogFields.EVENT: "imaging_staging_cleaned",
                "count": removed,
            },
        )


def _log_mcp_feature_state():
    """Log the MCP preview flag and the instance switch the app came up with."""
    values = {
        "feature_mcp_enabled": settings.FEATURE_MCP_ENABLED,
        "mcp_instance_enabled": settings.MCP_INSTANCE_ENABLED,
    }
    if not settings.FEATURE_MCP_ENABLED:
        message = "MCP: feature not available (FEATURE_MCP_ENABLED=False)"
    elif settings.MCP_INSTANCE_ENABLED:
        message = "MCP: feature available (FEATURE_MCP_ENABLED=True)"
    else:
        message = (
            "MCP: feature available (FEATURE_MCP_ENABLED=True): "
            "Use admin switch to enable"
        )
    logger.info(
        message,
        extra={
            LogFields.CATEGORY: "app",
            LogFields.EVENT: "mcp_feature_configured",
            **values,
        },
    )


def _log_effective_auth_mode():
    """Log the authentication configuration the instance actually came up with.

    Provider type only - never the client id or secret.
    """
    values = {
        "sso_enabled": settings.SSO_ENABLED,
        "sso_provider_type": settings.SSO_PROVIDER_TYPE,
        "sso_only_mode": settings.SSO_ONLY_MODE,
        "sso_auto_redirect": settings.SSO_AUTO_REDIRECT,
        "allow_user_registration": settings.ALLOW_USER_REGISTRATION,
    }
    # Values in the message: the console formatter only appends extras at WARNING+.
    summary = " ".join(f"{name}={value}" for name, value in values.items())

    logger.info(
        f"Authentication mode: {summary}",
        extra={
            LogFields.CATEGORY: "app",
            LogFields.EVENT: "auth_mode_configured",
            **values,
        },
    )


async def startup_event():
    """Initialize database tables on startup"""
    # Record the actual application startup time
    set_application_startup_time()

    logger.info(
        "Application starting up",
        extra={
            LogFields.CATEGORY: "app",
            LogFields.EVENT: "application_startup",
            "version": settings.VERSION,
        },
    )

    # Validate the authentication-mode configuration before anything else runs.
    # This is deliberately ahead of the database check and the SKIP_MIGRATIONS
    # early return: the misconfiguration it catches is a compose-file typo, which
    # must fail loudly whether or not the database happens to be reachable.
    try:
        settings.validate_auth_mode_config()
    except ValueError as e:
        error_msg = f"STARTUP FAILED: {e}"
        logger.error(
            error_msg,
            extra={
                LogFields.CATEGORY: "app",
                LogFields.EVENT: "auth_mode_config_invalid",
                LogFields.ERROR: str(e),
            },
        )
        raise RuntimeError(str(e)) from e

    _warn_if_temp_dir_unwritable()
    _remove_stale_imaging_staging()

    # Initialize the event system (event registry and bus)
    event_bus = setup_event_system()
    logger.info("Event system initialized")

    # Subscribe notification handler to all registered events
    from app.core.database.database import SessionLocal

    registry = get_event_registry()
    notification_handler = create_notification_handler(SessionLocal)

    event_count = 0
    for event_metadata in registry.all():
        event_bus.subscribe(event_metadata.event_type, notification_handler)
        event_count += 1

    logger.info(
        "Notification handler subscribed to events",
        extra={
            LogFields.CATEGORY: "app",
            LogFields.EVENT: "event_subscriptions_initialized",
            "event_count": event_count,
        },
    )

    # Initialize and validate timezone configuration
    from app.core.utils.datetime_utils import get_facility_timezone

    try:
        tz = get_facility_timezone()
        logger.info(f"Timezone configured successfully: {tz}")
    except Exception as e:
        logger.warning(f"Timezone configuration warning: {e}, using UTC fallback")

    # Skip database operations if in test mode
    skip_migrations = os.getenv("SKIP_MIGRATIONS", "false").lower() == "true"

    if skip_migrations:
        # This path never reaches load_persisted_settings(), so the warning site
        # further down is unreachable from here. Emitting now is not a compromise:
        # with no database there is no stored ALLOW_USER_REGISTRATION that could
        # override the env value, so the env value is the one in force.
        _emit_auth_mode_warnings()
        _log_effective_auth_mode()
        _log_client_ip_resolution()
        _log_mcp_feature_state()
        logger.info("⏭️ Skipping database operations (test mode)")
        logger.info("Application startup completed (test mode)")
        return

    # Check if database connection is valid
    db_check_result = check_database_connection()

    if not db_check_result:
        error_msg = "STARTUP FAILED: Cannot connect to database"

        # Provide helpful troubleshooting information
        if settings.DATABASE_URL.startswith("postgresql"):
            error_msg += (
                f"\n   Database URL: {redact_database_url(settings.DATABASE_URL)}"
            )
            error_msg += "\n   💡 Possible solutions:"
            error_msg += "\n      • Start your PostgreSQL database container: docker-compose up -d postgres"
            error_msg += (
                "\n      • Check if PostgreSQL is running on the specified host/port"
            )
            error_msg += "\n      • Verify database credentials in your .env file"
        elif settings.DATABASE_URL.startswith("sqlite"):
            error_msg += (
                f"\n   Database file: {settings.DATABASE_URL.replace('sqlite:///', '')}"
            )
            error_msg += "\n   💡 Check if the SQLite database file path is accessible"

        logger.error(error_msg)

        # Instead of sys.exit(1), raise a more informative startup error
        raise RuntimeError(
            "Database connection failed. See logs above for troubleshooting steps."
        )

        logger.info("Database connection established")

    # Run database migrations
    migration_success = database_migrations()
    if not migration_success:
        error_msg = "STARTUP FAILED: Database migrations failed"
        error_msg += "\n   💡 Possible solutions:"
        error_msg += "\n      • Check if the database schema is compatible"
        error_msg += "\n      • Verify Alembic migration files are present"
        error_msg += "\n      • Ensure proper database permissions"

        logger.error(error_msg)

        # Instead of sys.exit(1), raise a more informative startup error
        raise RuntimeError("Database migrations failed. See logs above for details.")

    # Create default user if not exists
    create_default_user()
    await check_sequences_on_startup()

    # Run data migrations (after users/database setup is complete)
    run_startup_data_migrations()

    # Load admin-toggleable settings persisted in system_settings (e.g.
    # allow_user_registration, backup/trash retention). The env-var defaults
    # from app.core.config.Settings were already loaded at import time; any
    # persisted value overrides them here.
    # The warnings below are emitted here, and not beside validate_auth_mode_config()
    # above, because they read ALLOW_USER_REGISTRATION - admin-toggleable and persisted
    # in system_settings, so the stored value only takes effect at
    # load_persisted_settings(). Warning any earlier would report on a value that is not
    # in force. A toggle flipped at runtime is not covered here - the admin settings
    # endpoint warns at the toggle. The session stays open past the load: warnings need it.
    db = None
    try:
        from app.core.persisted_settings import load_persisted_settings

        db = SessionLocal()
        load_persisted_settings(db)
    except Exception as e:
        logger.warning(f"Could not load persisted admin settings: {e}")
        # Non-fatal - app falls back to env-var defaults already in memory
    mcp_reset_user_ids: tuple = ()
    try:
        from app.mcp.lifecycle import sync_at_startup

        if db is not None:
            mcp_reset_user_ids = sync_at_startup(db)
    except Exception as e:
        # Non-fatal, and closed: MCP_INSTANCE_ENABLED keeps its default of off, and a
        # pending kill switch is applied before an administrator can turn MCP on
        logger.warning(f"Could not apply the MCP kill switch or load its settings: {e}")
    try:
        _emit_auth_mode_warnings(db)
        _log_effective_auth_mode()
        _log_client_ip_resolution()
        _log_mcp_feature_state()
    finally:
        if db is not None:
            db.close()
    if mcp_reset_user_ids:
        from app.mcp.lifecycle import notify_reset
        from app.services.mcp_access_service import Notice

        notify_reset(mcp_reset_user_ids, Notice.FEATURE_DISABLED)

    # Initialize activity tracking
    # NOTE: Automatic activity tracking disabled to prevent double logging
    # Manual activity logging is used instead via app.api.activity_logging
    logger.info("Activity tracking initialization skipped (using manual logging)")

    # Initialize auto-backup scheduler
    try:
        from app.services.backup_scheduler_service import BackupSchedulerService

        scheduler = BackupSchedulerService.get_instance()
        await scheduler.start()
    except Exception as e:
        logger.warning(f"Could not initialize auto-backup scheduler: {e}")
        # Non-fatal - app can still function without auto-backups

    # Initialize medication reminder scheduler
    try:
        from app.services.medication_reminder_scheduler import (
            MedicationReminderSchedulerService,
        )

        med_scheduler = MedicationReminderSchedulerService.get_instance()
        await med_scheduler.start()
    except Exception as e:
        logger.warning(f"Could not initialize medication reminder scheduler: {e}")
        # Non-fatal - app still functions without reminders

    try:
        from app.services.visit_reminder_scheduler import VisitReminderSchedulerService

        await VisitReminderSchedulerService.get_instance().start()
    except Exception as e:
        logger.warning(f"Could not initialize visit reminder scheduler: {e}")

    try:
        from app.services.data_retention_scheduler import (
            DataRetentionSchedulerService,
        )

        await DataRetentionSchedulerService.get_instance().start()
    except Exception as e:
        logger.warning(f"Could not initialize data retention scheduler: {e}")

    try:
        from app.services.lockout_watch import LockoutWatchService

        await LockoutWatchService.get_instance().start()
    except Exception as e:
        logger.warning(f"Could not initialize sign-in lockout watch: {e}")

    logger.info("Application startup completed")
