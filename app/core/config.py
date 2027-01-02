import hashlib
import ipaddress
import json
import logging
import os
import secrets
from pathlib import Path
from urllib.parse import quote

from dotenv import load_dotenv

from app.core.secrets import get_secret

# Load environment variables from .env file
# Use explicit path so this works regardless of working directory
_env_path = Path(__file__).parents[2] / ".env"
load_dotenv(dotenv_path=_env_path)


def _get_windows_path_helper(path_type: str):
    """
    Lazy import helper to avoid circular dependencies.

    Imports windows_config only when needed to get Windows-specific paths.
    """
    try:
        from app.core.platform.windows_config import (
            get_backups_path,
            get_logs_path,
            get_uploads_path,
            is_windows_exe,
        )

        if not is_windows_exe():
            return None

        if path_type == "uploads":
            return get_uploads_path()
        if path_type == "logs":
            return str(get_logs_path())
        if path_type == "backups":
            return get_backups_path()
        return None
    except ImportError:
        # If windows_config can't be imported, fall back to default paths
        return None


# Database credentials (get_secret supports Docker _FILE pattern)
_DB_USER_RAW = get_secret("DB_USER", "")
_DB_PASS_RAW = get_secret("DB_PASSWORD", "")
DB_HOST = os.getenv("DB_HOST", "localhost")
DB_PORT = os.getenv("DB_PORT", "5432")
DB_NAME = os.getenv("DB_NAME", "")


def encode_url_credential(value: str) -> str:
    """Percent-encode a credential for the userinfo part of a SQLAlchemy URL."""
    # quote_plus would turn a space into '+', which SQLAlchemy does not decode back
    return quote(value, safe="")


DB_USER = encode_url_credential(_DB_USER_RAW)
DB_PASS = encode_url_credential(_DB_PASS_RAW)


MIN_SECRET_KEY_LENGTH = 32

_KNOWN_INSECURE_SECRETS = [
    "your_default_secret_key",
    "your-secret-key-here",
    "change-me",
    "secret",
]


def _get_secret_key() -> tuple[str, bool]:
    """Get SECRET_KEY, generating a random one if not configured.

    Returns (key, whether it was generated for this process).

    Called once at module import time. If the configured key is missing,
    empty, matches a known insecure default, or is shorter than
    MIN_SECRET_KEY_LENGTH, a random key is generated for this process.
    JWT tokens and data/configs encrypted with keys derived from
    SECRET_KEY will not survive restarts until a real, stable SECRET_KEY
    is configured.
    """
    key = get_secret("SECRET_KEY", "")
    if not key:
        reason = "SECRET_KEY is not set."
    elif key in _KNOWN_INSECURE_SECRETS:
        reason = "SECRET_KEY uses a known insecure default value."
    elif len(key) < MIN_SECRET_KEY_LENGTH:
        reason = (
            f"SECRET_KEY is shorter than the {MIN_SECRET_KEY_LENGTH}-character minimum."
        )
    else:
        return key, False

    logger = logging.getLogger("app.core.config")
    logger.warning(
        "%s A random key has been generated for this process only. "
        "Set a stable SECRET_KEY of at least %d characters in your environment "
        "so JWT tokens and encrypted data/configs remain valid across restarts. "
        'To generate one: python -c "import secrets; print(secrets.token_urlsafe(64))"',
        reason,
        MIN_SECRET_KEY_LENGTH,
    )
    return secrets.token_urlsafe(64), True


_resolved_secret_key, _secret_key_is_ephemeral = _get_secret_key()


def _derive_salt(purpose: str) -> str:
    """Derive an integration salt from the secret key for a specific purpose.

    Called at class definition time. Uses _resolved_secret_key to ensure
    consistency with any ephemeral key that was generated.
    """
    env_name = f"{purpose.upper()}_SALT"
    salt_from_env = get_secret(env_name, "")
    known_default = f"{purpose}_integration_salt_v1"
    if salt_from_env in (known_default, ""):
        return hashlib.sha256(f"{_resolved_secret_key}:{purpose}".encode()).hexdigest()
    return salt_from_env


MAX_TWO_FACTOR_REMEMBER_DAYS = 365
# The longest MCP token lifetime an admin can allow (25 years), and the starting limit
MAX_MCP_TOKEN_DAYS = 9125
DEFAULT_MCP_TOKEN_MAX_DAYS = 365

# Raw values of auth flags that _strict_bool() could not parse, keyed by variable
# name. Populated at class definition time and reported by
# validate_auth_mode_config() at startup - never raised from here, because a
# ValueError at import is the import traceback that moving validation into the
# lifespan hook exists to avoid.
_AUTH_FLAG_PARSE_ERRORS: dict = {}

_TRUE_VALUES = frozenset({"1", "true", "yes", "on"})
# "" included: `SSO_ONLY_MODE=` in a compose file means "unset", not "broken".
_FALSE_VALUES = frozenset({"0", "false", "no", "off", ""})


def _strict_bool(name: str, default: bool = False) -> bool:
    """Parse a boolean env var, recording anything unrecognized instead of guessing.

    The `.lower() == "true"` idiom used elsewhere in this file silently reads every
    other value as False. For a flag that only relaxes behavior that is merely
    annoying; for a flag that *is* a security control it is a failure to fail
    closed. A value this cannot read would otherwise leave password login accepting
    credentials while the operator believed it was off, with nothing logged to say
    so - and the pairing check in validate_auth_mode_config() cannot catch it
    either, because that only fires when the flag parses True.

    `1`, `yes`, `on` and a trailing space are all accepted, so the values that
    actually reach here unreadable are a typo (`fasle`) or a stray `#` note that
    survived its transport. Docker Compose strips unquoted ` #` comments from env
    files and trims whitespace - measured on Compose v5, both the project `.env`
    and a service `env_file:` - so a plain `SSO_ONLY_MODE=true # sso only` arrives
    as `true`. The strip happens after a quoted value too, so
    `SSO_ONLY_MODE="true" # sso only` also arrives as `true` - measured on the
    python-dotenv parser this module loads for the host path, not re-measured on
    Compose. It survives when the hash is inside the quotes
    (`"true # sso only"`), when there is no space before the hash (`true# sso only`),
    or when it comes from a vehicle that does no such parsing: an Unraid template
    field, a literal in the compose `environment:` block, or a `docker run -e`
    argument quoted to keep the hash (unquoted at a shell, the shell strips it).

    Deliberately not applied to the other booleans in this file. Changing what
    `DEBUG=1` means is unrelated behavior with its own blast radius; this is scoped
    to the flags where a misread value decides whether passwords are accepted.
    """
    raw = os.getenv(name)
    if raw is None:
        return default

    value = raw.strip().lower()
    if value in _TRUE_VALUES:
        return True
    if value in _FALSE_VALUES:
        return False

    _AUTH_FLAG_PARSE_ERRORS[name] = raw
    return default


# Edge addresses of CDNs that sit in front of a deployment's own reverse proxy.
# These are *skipped* while walking a forwarded chain, so the visitor behind them
# is found - never trusted as a peer, because a request arriving directly from one
# is someone else's Cloudflare account pointed at this origin.
#
# Cloudflare, from cloudflare.com/ips-v4 and /ips-v6 (fetched 2026-09-11). A range
# added upstream after that date is not recognized until this list is updated: the
# symptom is a Cloudflare address in the logs instead of the visitor's, and the
# operator's fix is to add it to TRUSTED_PROXY_IPS.
_CDN_FORWARDERS = (
    "173.245.48.0/20",
    "103.21.244.0/22",
    "103.22.200.0/22",
    "103.31.4.0/22",
    "141.101.64.0/18",
    "108.162.192.0/18",
    "190.93.240.0/20",
    "188.114.96.0/20",
    "197.234.240.0/22",
    "198.41.128.0/17",
    "162.158.0.0/15",
    "104.16.0.0/13",
    "104.24.0.0/14",
    "172.64.0.0/13",
    "131.0.72.0/22",
    "2400:cb00::/32",
    "2606:4700::/32",
    "2803:f800::/32",
    "2405:b500::/32",
    "2405:8100::/32",
    "2a06:98c0::/29",
    "2c0f:f248::/32",
)

# Believed when TRUSTED_PROXY_IPS is unset: loopback, the RFC1918 ranges a Docker
# network hands a reverse proxy, and IPv6 unique-local. A caller on the public
# internet cannot arrive from one of these, so the addresses they claim are ignored.
_DEFAULT_TRUSTED_PROXIES = (
    "127.0.0.0/8",
    "::1/128",
    "10.0.0.0/8",
    "172.16.0.0/12",
    "192.168.0.0/16",
    "fd00::/8",
)


def _parse_trusted_proxies(raw: str) -> tuple[list, list[str]]:
    """Parse a comma-separated list of proxy IPs/CIDRs into networks and rejects.

    Unset yields the private-range defaults; ``none`` trusts nothing. Returns
    (networks, unparseable entries) and never raises: an entry this cannot read is
    dropped rather than trusted, and startup reports it.
    """
    value = raw.strip()
    if not value:
        return [ipaddress.ip_network(net) for net in _DEFAULT_TRUSTED_PROXIES], []
    if value.lower() == "none":
        return [], []

    networks = []
    rejected = []

    for entry in value.split(","):
        entry = entry.strip()
        if not entry:
            continue
        try:
            networks.append(ipaddress.ip_network(entry, strict=False))
        except ValueError:
            rejected.append(entry)

    return networks, rejected


class Settings:  # App Info
    APP_NAME: str = "MediKeep"
    VERSION: str = "0.77.0"

    DEBUG: bool = os.getenv("DEBUG", "False").lower() == "true"

    # Controls OpenAPI/Swagger docs visibility (decoupled from DEBUG)
    ENABLE_API_DOCS: bool = os.getenv("ENABLE_API_DOCS", "False").lower() == "true"
    # Database Configuration
    DATABASE_URL: str = get_secret(
        "DATABASE_URL",
        (
            f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
            if all((DB_USER, DB_PASS, DB_NAME))
            else ""
        ),
    )

    # SSL Configuration
    # Use standard paths - /app/certs/ for Docker containers, ./certs/ for local development
    SSL_CERTFILE: str = os.getenv(
        "SSL_CERTFILE",
        (
            "/app/certs/localhost.crt"
            if os.path.exists("/app")
            else "./certs/localhost.crt"
        ),
    )
    SSL_KEYFILE: str = os.getenv(
        "SSL_KEYFILE",
        (
            "/app/certs/localhost.key"
            if os.path.exists("/app")
            else "./certs/localhost.key"
        ),
    )
    ENABLE_SSL: bool = os.getenv("ENABLE_SSL", "False").lower() == "true"

    # Security Configuration
    ALGORITHM: str = "HS256"
    SECRET_KEY: str = _resolved_secret_key
    # True when SECRET_KEY was generated for this process and changes on restart
    SECRET_KEY_IS_EPHEMERAL: bool = _secret_key_is_ephemeral

    # CORS Configuration
    CORS_ALLOWED_ORIGINS: list = [
        o.strip()
        for o in os.getenv("CORS_ALLOWED_ORIGINS", "http://localhost:3000").split(",")
        if o.strip()
    ]

    # Token Settings
    ACCESS_TOKEN_EXPIRE_MINUTES: int = int(
        os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "480")
    )  # 8 hours

    # HttpOnly Cookie Authentication (Option C)
    AUTH_COOKIE_NAME: str = "medapp_session"
    AUTH_COOKIE_HTTPONLY: bool = True
    AUTH_COOKIE_SAMESITE: str = "lax"
    AUTH_COOKIE_SECURE: bool = (
        os.getenv("AUTH_COOKIE_SECURE", "False").lower() == "true"
    )
    AUTH_COOKIE_PATH: str = "/"
    AUTH_COOKIE_DOMAIN: str | None = os.getenv("AUTH_COOKIE_DOMAIN", None) or None

    # File Storage
    # Use Windows AppData paths when running as EXE, otherwise use default paths
    UPLOAD_DIR: Path = _get_windows_path_helper("uploads") or Path(
        os.getenv("UPLOAD_DIR", "./uploads")
    )
    MAX_FILE_SIZE: int = int(os.getenv("MAX_FILE_SIZE", str(10 * 1024 * 1024)))  # 10MB
    IMAGING_MAX_UPLOAD_SIZE: int = int(
        os.getenv("IMAGING_MAX_UPLOAD_SIZE", str(2 * 1024 * 1024 * 1024))
    )  # bytes
    IMAGING_EXPORT_MAX_SIZE: int = int(
        os.getenv("IMAGING_EXPORT_MAX_SIZE", str(2 * 1024 * 1024 * 1024))
    )  # bytes

    # Backup Configuration
    # Note: Backups not supported in Windows EXE mode (SQLite-only, no PostgreSQL backups)
    BACKUP_DIR: Path = _get_windows_path_helper("backups") or Path(
        os.getenv("BACKUP_DIR", "./backups")
    )
    BACKUP_RETENTION_DAYS: int = int(
        os.getenv("BACKUP_RETENTION_DAYS", "7")
    )  # Keep it simple initially

    # Enhanced Backup Retention Settings
    BACKUP_MIN_COUNT: int = int(
        os.getenv("BACKUP_MIN_COUNT", "5")
    )  # Always keep at least 5 backups
    BACKUP_MAX_COUNT: int = int(
        os.getenv("BACKUP_MAX_COUNT", "50")
    )  # Warning threshold for too many backups
    # Admin-overridable at runtime; off so upgrades never start deleting backups
    BACKUP_AUTO_CLEANUP_ENABLED: bool = (
        os.getenv("BACKUP_AUTO_CLEANUP_ENABLED", "False").lower() == "true"
    )

    # Trash directory settings
    _windows_uploads = _get_windows_path_helper("uploads")
    TRASH_DIR: Path = (
        (_windows_uploads / "trash")
        if _windows_uploads
        else Path(os.getenv("TRASH_DIR", "./uploads/trash"))
    )
    TRASH_RETENTION_DAYS: int = int(
        os.getenv("TRASH_RETENTION_DAYS", "30")
    )  # Keep deleted files for 30 days

    # Admin-overridable at runtime; 0 keeps rows forever
    ACTIVITY_LOG_RETENTION_DAYS: int = int(
        os.getenv("ACTIVITY_LOG_RETENTION_DAYS", "0")
    )

    # User Registration Control
    ALLOW_USER_REGISTRATION: bool = (
        os.getenv("ALLOW_USER_REGISTRATION", "True").lower() == "true"
    )  # Default: enabled to avoid lockout scenarios

    # Admin-overridable at runtime; see persisted_settings
    RELEASE_CHECK_ENABLED: bool = (
        os.getenv("RELEASE_CHECK_ENABLED", "True").lower() == "true"
    )
    WHATS_NEW_POPUP_ENABLED: bool = (
        os.getenv("WHATS_NEW_POPUP_ENABLED", "True").lower() == "true"
    )

    # Integration URL SSRF Control
    # Controls whether user-configured integration URLs (Paperless/Papra) may
    # target private/loopback addresses (RFC1918 10/172.16/192.168, 127.x).
    # Defaults to True because MediKeep is typically self-hosted with these
    # services on a private LAN/Docker network behind a firewall. Set to False
    # on internet-exposed / multi-user instances to lock integrations down to
    # public addresses only.
    # NOTE: link-local / cloud-metadata addresses (169.254.x, e.g.
    # 169.254.169.254) are ALWAYS blocked regardless of this setting.
    ALLOW_PRIVATE_INTEGRATION_URLS: bool = (
        os.getenv("ALLOW_PRIVATE_INTEGRATION_URLS", "True").lower() == "true"
    )

    # Default Admin Password Configuration
    ADMIN_DEFAULT_PASSWORD: str = get_secret("ADMIN_DEFAULT_PASSWORD", "admin123")

    # SSO Configuration (Simple and Right-Sized)
    #
    # Parsed strictly, unlike the other booleans in this file, because it gates the
    # two flags below that are parsed strictly already. Left loose, SSO_ENABLED=1
    # reads False while SSO_ONLY_MODE=1 reads True, and the pairing check in
    # validate_auth_mode_config() refuses the boot of an instance whose SSO works.
    SSO_ENABLED: bool = _strict_bool("SSO_ENABLED")
    SSO_PROVIDER_TYPE: str = os.getenv("SSO_PROVIDER_TYPE", "oidc")
    SSO_CLIENT_ID: str = get_secret("SSO_CLIENT_ID", "")
    SSO_CLIENT_SECRET: str = get_secret("SSO_CLIENT_SECRET", "")
    SSO_ISSUER_URL: str = os.getenv("SSO_ISSUER_URL", "")
    SSO_REDIRECT_URI: str = os.getenv("SSO_REDIRECT_URI", "")
    SSO_ALLOWED_DOMAINS: list = json.loads(os.getenv("SSO_ALLOWED_DOMAINS", "[]"))

    # Basic rate limiting (simple approach)
    #
    # 30, not 10. Ten per ten minutes per IP was sized for a deliberate click on
    # "Sign in with SSO". Under SSO_AUTO_REDIRECT this endpoint is called on every
    # unauthenticated page load, so a household or an office behind one NAT
    # reaches ten in ordinary use - and under SSO_ONLY_MODE, being rate limited
    # means no way into the app at all until the window rolls off.
    #
    # Loosening it is affordable because the limit exists to bound the in-memory
    # state store, and that store is now swept (see _sweep_expired_states).
    # Per-process either way: the container pins --workers 1.
    SSO_RATE_LIMIT_ATTEMPTS: int = int(os.getenv("SSO_RATE_LIMIT_ATTEMPTS", "30"))
    SSO_RATE_LIMIT_WINDOW_MINUTES: int = int(
        os.getenv("SSO_RATE_LIMIT_WINDOW_MINUTES", "10")
    )

    # Per IP is higher: behind Docker's userland proxy every client can share one address
    LOGIN_MAX_FAILED_ATTEMPTS: int = int(os.getenv("LOGIN_MAX_FAILED_ATTEMPTS", "10"))
    LOGIN_MAX_FAILED_ATTEMPTS_PER_IP: int = int(
        os.getenv("LOGIN_MAX_FAILED_ATTEMPTS_PER_IP", "30")
    )
    LOGIN_FAILED_WINDOW_MINUTES: int = int(
        os.getenv("LOGIN_FAILED_WINDOW_MINUTES", "15")
    )

    # SSO-only mode and IdP auto-redirect.
    #
    # Both default off, so a deployment upgrading to this release behaves exactly
    # as before. Neither is meaningful without SSO_ENABLED, and the combination is
    # refused at startup rather than silently ignored - see
    # validate_auth_mode_config().
    #
    # Env-driven on purpose: there is deliberately no in-app toggle, so a broken
    # IdP or an unlinked admin account cannot lock an operator out of their own
    # instance permanently.
    #
    # SSO_ONLY_MODE     - the server refuses password login and password
    #                     registration; the frontend hides the form.
    # SSO_AUTO_REDIRECT - unauthenticated visitors are sent straight to the IdP.
    #
    # Parsed strictly - see _strict_bool(). An unrecognized value fails the boot
    # rather than reading as False, because False here means "password login is
    # still open" on an instance whose operator believes it is closed.
    SSO_ONLY_MODE: bool = _strict_bool("SSO_ONLY_MODE")
    SSO_AUTO_REDIRECT: bool = _strict_bool("SSO_AUTO_REDIRECT")

    # Operator kill switch: false lets enrolled users sign in with a password alone
    TWO_FACTOR_ENABLED: bool = _strict_bool("TWO_FACTOR_ENABLED", default=True)
    TOTP_ISSUER: str = os.getenv("TOTP_ISSUER", "MediKeep").strip() or "MediKeep"
    # How long a browser may skip the second sign-in step; 0 turns the option off
    TWO_FACTOR_REMEMBER_DAYS: int = int(os.getenv("TWO_FACTOR_REMEMBER_DAYS", "30"))
    TRUSTED_DEVICE_COOKIE_NAME: str = "medapp_trusted_device"

    # MCP (Model Context Protocol) server - see docs/developer-guide/mcp-design.md.
    # FEATURE_MCP_ENABLED is the operator's kill switch: off, the feature does not
    # exist (every MCP route answers 404) and startup revokes every token and turns
    # the instance switch off. On by default; the instance, per-user and user
    # switches stay off. Parsed strictly like the auth flags: a misread value must
    # not be guessed at.
    FEATURE_MCP_ENABLED: bool = _strict_bool("FEATURE_MCP_ENABLED", default=True)
    # Allows MCP over plain HTTP from non-loopback clients. Off by default: bearer
    # tokens and medical records must not cross a network unencrypted.
    MCP_ALLOW_INSECURE_HTTP: bool = _strict_bool("MCP_ALLOW_INSECURE_HTTP")
    # Host header values accepted on /mcp (DNS-rebinding protection), compared
    # without the port. Behind a reverse proxy, add the public hostname.
    MCP_ALLOWED_HOSTS: list = [
        h.strip().lower()
        for h in os.getenv("MCP_ALLOWED_HOSTS", "localhost,127.0.0.1,::1").split(",")
        if h.strip()
    ]
    # Instance switch, set by an admin on Admin > Tools > MCP. Persisted in
    # system_settings and loaded at startup; deliberately never read from the env.
    MCP_INSTANCE_ENABLED: bool = False
    # Longest MCP token lifetime, set by an admin on Admin > Tools > MCP. Persisted
    # in system_settings and loaded at startup; deliberately never read from the env.
    MCP_TOKEN_MAX_DAYS: int = DEFAULT_MCP_TOKEN_MAX_DAYS

    # Snapshot of what the strictly parsed flags above could not parse. An attribute rather
    # than a module global so it is patchable like every other setting, and read
    # after them so the class body has finished populating it.
    AUTH_FLAG_PARSE_ERRORS: dict = dict(_AUTH_FLAG_PARSE_ERRORS)

    # Peers whose X-Forwarded-For / X-Real-IP this app believes. Comma-separated
    # addresses or CIDRs; a bare address is its own /32 or /128. Unset trusts the
    # private ranges above; "none" trusts nothing.
    #
    # The default keeps a proxied deployment working as it always has while ignoring
    # headers from anyone on the public internet - who could otherwise pick their own
    # rate-limit bucket and write their own address into the security log. It does
    # not help the one shape where the peer only looks private: a container exposed
    # directly through Docker's userland proxy, where every caller arrives as the
    # bridge gateway. Set this explicitly there. Startup says which is in force.
    TRUSTED_PROXY_IPS: str = os.getenv("TRUSTED_PROXY_IPS", "")
    TRUSTED_PROXY_NETWORKS, TRUSTED_PROXY_PARSE_ERRORS = _parse_trusted_proxies(
        TRUSTED_PROXY_IPS
    )

    # Hops to skip while walking a chain - see _CDN_FORWARDERS. Not operator-facing:
    # another CDN goes in TRUSTED_PROXY_IPS, which is the stronger grant of the two.
    CDN_FORWARDER_NETWORKS = [ipaddress.ip_network(net) for net in _CDN_FORWARDERS]

    # Paperless-ngx Integration Configuration
    PAPERLESS_REQUEST_TIMEOUT: int = int(
        os.getenv("PAPERLESS_REQUEST_TIMEOUT", "30")
    )  # seconds
    PAPERLESS_CONNECT_TIMEOUT: int = int(
        os.getenv("PAPERLESS_CONNECT_TIMEOUT", "10")
    )  # seconds
    # Extended timeout for upload operations specifically to handle large files
    PAPERLESS_UPLOAD_TIMEOUT: int = int(
        os.getenv("PAPERLESS_UPLOAD_TIMEOUT", "300")
    )  # 5 minutes for uploads
    # Timeout for monitoring processing status - how long to wait without status updates
    PAPERLESS_PROCESSING_TIMEOUT: int = int(
        os.getenv("PAPERLESS_PROCESSING_TIMEOUT", "1800")
    )  # 30 minutes max processing time
    # How often to check processing status
    PAPERLESS_STATUS_CHECK_INTERVAL: int = int(
        os.getenv("PAPERLESS_STATUS_CHECK_INTERVAL", "10")
    )  # Check every 10 seconds
    PAPERLESS_MAX_UPLOAD_SIZE: int = int(
        os.getenv("PAPERLESS_MAX_UPLOAD_SIZE", str(50 * 1024 * 1024))
    )  # 50MB
    PAPERLESS_RETRY_ATTEMPTS: int = int(os.getenv("PAPERLESS_RETRY_ATTEMPTS", "3"))
    PAPERLESS_SALT: str = _derive_salt("paperless")

    # Papra Integration Configuration
    PAPRA_REQUEST_TIMEOUT: int = int(
        os.getenv("PAPRA_REQUEST_TIMEOUT", "30")
    )  # seconds
    PAPRA_CONNECT_TIMEOUT: int = int(
        os.getenv("PAPRA_CONNECT_TIMEOUT", "10")
    )  # seconds
    PAPRA_UPLOAD_TIMEOUT: int = int(
        os.getenv("PAPRA_UPLOAD_TIMEOUT", "300")
    )  # 5 minutes for uploads
    PAPRA_MAX_UPLOAD_SIZE: int = int(
        os.getenv("PAPRA_MAX_UPLOAD_SIZE", str(100 * 1024 * 1024))
    )  # 100MB
    PAPRA_SALT: str = _derive_salt("papra")

    MFA_SALT: str = _derive_salt("mfa")
    # Keys the opaque record ids MCP shows agents (app/mcp/ids.py)
    MCP_IDS_SALT: str = _derive_salt("mcp_ids")

    # Logging Configuration
    LOG_LEVEL: str = os.getenv("LOG_LEVEL", "INFO")
    LOG_DIR: str = _get_windows_path_helper("logs") or os.getenv("LOG_DIR", "./logs")
    LOG_RETENTION_DAYS: int = int(os.getenv("LOG_RETENTION_DAYS", "180"))
    ENABLE_DEBUG_LOGS: bool = os.getenv("DEBUG", "False").lower() == "true"

    # Log Rotation Configuration
    LOG_ROTATION_METHOD: str = os.getenv(
        "LOG_ROTATION_METHOD", "auto"
    )  # auto|python|logrotate
    LOG_ROTATION_SIZE: str = os.getenv(
        "LOG_ROTATION_SIZE", "5M"
    )  # Used by both methods
    LOG_ROTATION_TIME: str = os.getenv(
        "LOG_ROTATION_TIME", "daily"
    )  # daily|weekly|monthly (logrotate only - Python uses size-based rotation only)
    LOG_ROTATION_BACKUP_COUNT: int = int(
        os.getenv("LOG_ROTATION_BACKUP_COUNT", "30")
    )  # Used by both methods
    LOG_COMPRESSION: bool = (
        os.getenv("LOG_COMPRESSION", "True").lower() == "true"
    )  # logrotate only

    # Database Sequence Monitoring (configurable for different environments)
    ENABLE_SEQUENCE_MONITORING: bool = (
        os.getenv("ENABLE_SEQUENCE_MONITORING", "True").lower() == "true"
    )
    SEQUENCE_CHECK_ON_STARTUP: bool = (
        os.getenv("SEQUENCE_CHECK_ON_STARTUP", "True").lower() == "true"
    )
    SEQUENCE_AUTO_FIX: bool = os.getenv("SEQUENCE_AUTO_FIX", "True").lower() == "true"
    SEQUENCE_MONITOR_INTERVAL_HOURS: int = int(
        os.getenv("SEQUENCE_MONITOR_INTERVAL_HOURS", "24")
    )

    # OCR Fallback Configuration
    # Automatic quality-based OCR fallback for lab result PDFs
    OCR_FALLBACK_ENABLED: bool = (
        os.getenv("OCR_FALLBACK_ENABLED", "true").lower() == "true"
    )  # Enable automatic OCR retry when parsing yields poor results
    OCR_FALLBACK_MIN_TESTS: int = int(
        os.getenv("OCR_FALLBACK_MIN_TESTS", "5")
    )  # Minimum tests extracted to consider parsing successful
    OCR_FALLBACK_MAX_RETRIES: int = 1  # Prevent infinite loops (fixed at 1)
    OCR_LANGUAGES: str = os.getenv(
        "OCR_LANGUAGES", "eng"
    )  # Tesseract codes joined with "+", e.g. "eng+deu+ell"

    # Notification Framework Configuration
    NOTIFICATIONS_ENABLED: bool = (
        os.getenv("NOTIFICATIONS_ENABLED", "True").lower() == "true"
    )  # Enable/disable notification system
    NOTIFICATION_RATE_LIMIT_PER_HOUR: int = int(
        os.getenv("NOTIFICATION_RATE_LIMIT_PER_HOUR", "100")
    )  # Max notifications per user per hour (TODO: enforce in send_notification)
    # Admin-overridable at runtime; 0 keeps rows forever
    NOTIFICATION_HISTORY_RETENTION_DAYS: int = int(
        os.getenv("NOTIFICATION_HISTORY_RETENTION_DAYS", "0")
    )
    # NOTIFICATION_ENCRYPTION_SALT: Derived from SECRET_KEY by default, or set explicitly via env var.
    # Note: Rotating SECRET_KEY will invalidate existing channel configs (see property docstring).

    def __init__(self):
        # Ensure upload directory exists with proper error handling
        self._ensure_directory_exists(self.UPLOAD_DIR, "upload")

        # Ensure backup directory exists with proper error handling
        self._ensure_directory_exists(self.BACKUP_DIR, "backup")

    @property
    def NOTIFICATION_ENCRYPTION_SALT(self) -> str:
        """
        Get notification encryption salt.

        If NOTIFICATION_ENCRYPTION_SALT env var is set, use that value.
        Otherwise, derive from SECRET_KEY using SHA-256.

        Note: The encryption key is derived from BOTH SECRET_KEY and this salt
        via PBKDF2. Changing SECRET_KEY will invalidate existing encrypted
        channel configs regardless of this salt value. Setting an explicit salt
        only prevents additional breakage if the default derivation changes.
        """
        explicit_salt = get_secret("NOTIFICATION_ENCRYPTION_SALT")
        if explicit_salt:
            return explicit_salt

        # Derive from SECRET_KEY with a fixed context
        derived = hashlib.sha256(
            f"{self.SECRET_KEY}:notification_channel_config".encode()
        ).hexdigest()
        return derived

    @property
    def sso_configured(self) -> bool:
        """Check if SSO is properly configured"""
        if not self.SSO_ENABLED:
            return False

        basic_config = bool(
            self.SSO_CLIENT_ID and self.SSO_CLIENT_SECRET and self.SSO_REDIRECT_URI
        )

        # OIDC providers need issuer URL
        if self.SSO_PROVIDER_TYPE in ["oidc", "authentik", "authelia", "keycloak"]:
            return basic_config and bool(self.SSO_ISSUER_URL)

        return basic_config

    def validate_sso_config(self):
        """Simple validation with clear error messages"""
        if not self.SSO_ENABLED:
            return

        if self.SSO_PROVIDER_TYPE not in [
            "google",
            "github",
            "oidc",
            "authentik",
            "authelia",
            "keycloak",
        ]:
            raise ValueError(f"Unsupported SSO provider: {self.SSO_PROVIDER_TYPE}")

        if not self.SSO_CLIENT_ID:
            raise ValueError("SSO_CLIENT_ID is required when SSO is enabled")

        if not self.SSO_CLIENT_SECRET:
            raise ValueError("SSO_CLIENT_SECRET is required when SSO is enabled")

        if not self.SSO_REDIRECT_URI:
            raise ValueError("SSO_REDIRECT_URI is required when SSO is enabled")

        if (
            self.SSO_PROVIDER_TYPE in ["oidc", "authentik", "authelia", "keycloak"]
            and not self.SSO_ISSUER_URL
        ):
            raise ValueError("SSO_ISSUER_URL is required for OIDC providers")

    # The flags that only describe how SSO is used, and are therefore meaningless
    # without it. Named once: validate_auth_mode_config reads the attributes by
    # these names, so a new flag is added here and nowhere else.
    SSO_DEPENDENT_FLAGS = ("SSO_ONLY_MODE", "SSO_AUTO_REDIRECT")

    def validate_auth_mode_config(self) -> None:
        """Validate the whole authentication-mode configuration at startup.

        The single entry point for it: the flag checks below, **and** the provider
        checks in validate_sso_config(), which this calls. Nothing else validates
        SSO config any more - SSOService.__init__ used to, at module import, which
        turned a bad config into an import traceback instead of the actionable
        startup error below.

        Deliberately not gated on SSO_ENABLED, unlike validate_sso_config(), which
        returns early when it is false. That early return means it cannot catch a
        flag set *without* SSO_ENABLED - the single most likely misconfiguration,
        and the one that would otherwise boot cleanly into an instance whose login
        form is hidden and whose SSO does not exist.

        Raises ValueError with an actionable message. The caller (startup_event)
        logs it and aborts the boot: failing loudly is the difference between "my
        compose file has a typo" and "nobody can log into the medical records app
        and I don't know why".
        """
        # First, because every check below reads a parsed flag. A value this could
        # not parse is not a flag that is off - it is a flag whose state is
        # unknown, and the enabled_flags check would read it as off and pass.
        if self.AUTH_FLAG_PARSE_ERRORS:
            details = ", ".join(
                f"{name}={raw!r}"
                for name, raw in sorted(self.AUTH_FLAG_PARSE_ERRORS.items())
            )
            raise ValueError(
                f"Unrecognized boolean value for {details}. Accepted: "
                "true/false, 1/0, yes/no, on/off, in any case. If the value above "
                "carries a trailing '# note', quoting it or omitting the space "
                "before the hash is what preserved it - and 'docker run -e' and "
                "Unraid template fields never strip one. "
                "Refusing to start rather than guess: guessing wrong here leaves "
                "password login open on an instance meant to be SSO-only."
            )

        enabled_flags = [
            name for name in self.SSO_DEPENDENT_FLAGS if getattr(self, name)
        ]

        if enabled_flags and not self.SSO_ENABLED:
            flags = " and ".join(enabled_flags)
            raise ValueError(
                f"{flags} {'are' if len(enabled_flags) > 1 else 'is'} enabled but "
                "SSO_ENABLED is not. These settings only control how SSO is used, "
                "so without it there would be no way to sign in at all. Set "
                f"SSO_ENABLED=true and configure an SSO provider, or unset {flags}."
            )

        # Unconditional: validate_sso_config() no-ops when SSO_ENABLED is false, and
        # any flag reaching here implies it is true. A half-configured provider must
        # fail the boot rather than the first login attempt.
        self.validate_sso_config()
        self.validate_login_throttle_config()
        self.validate_two_factor_config()

    def validate_login_throttle_config(self) -> None:
        """Raise ValueError for a sign-in throttle setting that is out of range."""
        # A negative limit or a zero window would silently switch the throttle off
        for name in ("LOGIN_MAX_FAILED_ATTEMPTS", "LOGIN_MAX_FAILED_ATTEMPTS_PER_IP"):
            if getattr(self, name) < 0:
                raise ValueError(
                    f"{name} must be 0 or more (0 turns that limit off), "
                    f"got {getattr(self, name)}."
                )
        if self.LOGIN_FAILED_WINDOW_MINUTES < 1:
            raise ValueError(
                "LOGIN_FAILED_WINDOW_MINUTES must be at least 1, "
                f"got {self.LOGIN_FAILED_WINDOW_MINUTES}."
            )

    def validate_two_factor_config(self) -> None:
        """Raise ValueError for a two-factor setting that is out of range."""
        if not 0 <= self.TWO_FACTOR_REMEMBER_DAYS <= MAX_TWO_FACTOR_REMEMBER_DAYS:
            raise ValueError(
                f"TWO_FACTOR_REMEMBER_DAYS must be between 0 and "
                f"{MAX_TWO_FACTOR_REMEMBER_DAYS} (0 turns the option off), "
                f"got {self.TWO_FACTOR_REMEMBER_DAYS}."
            )

    def _ensure_directory_exists(self, directory: Path, directory_type: str) -> None:
        """Ensure directory exists with proper permission error handling for Docker bind mounts."""
        if not directory.exists():
            try:
                directory.mkdir(parents=True, exist_ok=True)
                logging.info("Created %s directory: %s", directory_type, directory)
            except PermissionError as e:
                logging.error(
                    "Permission denied creating %s directory: %s. "
                    "This is likely a Docker bind mount permission issue. "
                    "Please ensure the container has write permissions to the host directory. "
                    "For bind mounts, you may need to: "
                    "1. Set proper ownership: 'sudo chown -R 1000:1000 /host/path' "
                    "2. Or use Docker volumes instead of bind mounts. "
                    "Error: %s",
                    directory_type,
                    directory,
                    e,
                )
                # Don't raise - allow the app to start; endpoints will handle errors at use time
            except OSError as e:
                logging.error(
                    "Failed to create %s directory %s: %s",
                    directory_type,
                    directory,
                    e,
                )
                # Don't raise - allow the app to start


# Create global settings instance
try:
    settings = Settings()
except Exception as e:
    logging.error("Failed to initialize settings: %s", e)
    raise
