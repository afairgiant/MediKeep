# MediKeep Deployment Guide

Complete guide for deploying MediKeep in production environments.

## Table of Contents

1. [Deployment Overview](#deployment-overview)
2. [Prerequisites](#prerequisites)
3. [Docker Deployment (Recommended)](#docker-deployment-recommended)
4. [Environment Variables Reference](#environment-variables-reference)
5. [SSL/HTTPS Setup](#sslhttps-setup)
6. [Reverse Proxy Configuration](#reverse-proxy-configuration)
7. [Database Setup](#database-setup)
8. [Production Deployment Checklist](#production-deployment-checklist)
9. [Monitoring & Logging](#monitoring--logging)
10. [Backup & Disaster Recovery](#backup--disaster-recovery)
11. [Maintenance](#maintenance)
12. [Troubleshooting](#troubleshooting)

## Deployment Overview

### Architecture

MediKeep uses a multi-stage Docker build that combines:

- **Frontend**: React application (built with Node.js 20)
- **Backend**: FastAPI (Python 3.12)
- **Database**: PostgreSQL 15-18 (15.8 in the sample compose)
- **File Storage**: Local filesystem with volume mounts

```
┌──────────────────┐
│   Reverse Proxy  │ (Optional: Nginx, Caddy, Traefik)
│   SSL/TLS Term   │
└────────┬─────────┘
         │
┌────────▼─────────┐
│   MediKeep App   │ Port 8000 (HTTP/HTTPS)
│ Frontend+Backend │
└────────┬─────────┘
         │
┌────────▼─────────┐
│   PostgreSQL 15  │ Port 5432
└──────────────────┘
```

### Deployment Options

1. **Docker Compose** (Recommended) - Easiest, most consistent
2. **Docker with External Database** - Use your own PostgreSQL server

### Security Considerations

- All passwords and secrets MUST be changed from defaults
- HTTPS is strongly recommended for production
- Database should not be exposed externally
- Regular backups are essential for medical data
- Access logs must be monitored for suspicious activity

## Prerequisites

### System Requirements

**Minimum:**

- 2 CPU cores
- 2 GB RAM
- 20 GB disk space
- Docker 24.0+ and Docker Compose v2

**Recommended:**

- 4 CPU cores
- 4 GB RAM
- 100 GB disk space (for medical records and backups)
- SSD storage for database
- Regular backup strategy

### Software Requirements

- Docker 24.0 or later
- Docker Compose v2 (not legacy `docker-compose`)
- PostgreSQL 15-18 (included in Docker setup)
- SSL certificates (for HTTPS)

### Network Requirements

- Port 8000 (or custom APP_PORT) available
- Port 5432 for PostgreSQL (only if external access needed)
- Outbound internet access (for SSO providers, if used)

## Docker Deployment (Recommended)

### Quick Start (5 Minutes)

#### 1. Create Project Directory

```bash
mkdir medikeep
cd medikeep
```

#### 2. Create docker-compose.yml

```yaml
services:
  # PostgreSQL Database Service
  postgres:
    # PostgreSQL 15-18 supported; changing this major on an existing volume requires pg_upgrade
    image: postgres:15.8-alpine
    container_name: medikeep-db
    environment:
      POSTGRES_DB: ${DB_NAME:-medical_records}
      POSTGRES_USER: ${DB_USER:-medapp}
      POSTGRES_PASSWORD: ${DB_PASSWORD}
    volumes:
      - postgres_data:/var/lib/postgresql/data
    ports:
      - '5432:5432' # Remove this line in production (internal only)
    healthcheck:
      test:
        [
          'CMD-SHELL',
          'pg_isready -U ${DB_USER:-medapp} -d ${DB_NAME:-medical_records}',
        ]
      interval: 10s
      timeout: 5s
      retries: 5
    restart: unless-stopped
    networks:
      - medikeep-network

  # Combined Frontend + Backend Application Service
  medikeep-app:
    image: ghcr.io/afairgiant/medikeep:latest
    container_name: medikeep-app
    ports:
      - ${APP_PORT:-8000}:8000
    environment:
      # Database Configuration
      DB_HOST: postgres
      DB_PORT: 5432
      DB_NAME: ${DB_NAME:-medical_records}
      DB_USER: ${DB_USER:-medapp}
      DB_PASSWORD: ${DB_PASSWORD}

      # Security
      SECRET_KEY: ${SECRET_KEY:?Set SECRET_KEY in .env for persistent JWTs}
      ADMIN_DEFAULT_PASSWORD: ${ADMIN_DEFAULT_PASSWORD:-admin123}

      # Application Settings
      TZ: ${TZ:-America/New_York}
      LOG_LEVEL: ${LOG_LEVEL:-INFO}
      DEBUG: ${DEBUG:-false}
      ENABLE_API_DOCS: ${ENABLE_API_DOCS:-false}

      # SSL Configuration (optional)
      ENABLE_SSL: ${ENABLE_SSL:-false}

      # SSO Configuration (optional)
      SSO_ENABLED: ${SSO_ENABLED:-false}

      # Optional: Enable for bind mounts
      #PUID: ${PUID}
      #PGID: ${PGID}

    volumes:
      - app_uploads:/app/uploads
      - app_logs:/app/logs
      - app_backups:/app/backups
      # Uncomment for HTTPS:
      # - ./certs:/app/certs:ro
    depends_on:
      postgres:
        condition: service_healthy
    healthcheck:
      test: ['CMD', 'curl', '-f', 'http://localhost:8000/health']
      interval: 30s
      timeout: 10s
      retries: 3
    restart: unless-stopped
    networks:
      - medikeep-network

# Named volumes for data persistence
volumes:
  postgres_data:
    driver: local
  app_uploads:
    driver: local
  app_logs:
    driver: local
  app_backups:
    driver: local

# Network for service communication
networks:
  medikeep-network:
    driver: bridge
```

#### 3. Create .env File

```bash
# Create .env file with your configuration
cat > .env << 'EOF'
# Database Configuration
DB_NAME=medical_records
DB_USER=medapp
DB_PASSWORD=your-very-secure-database-password-here

# Application Port
APP_PORT=8000

# Security - REQUIRED (auto-generates ephemeral key if not set)
SECRET_KEY=your-very-secure-secret-key-min-32-chars-for-jwt-tokens

# Default Admin Password (only affects fresh installations)
ADMIN_DEFAULT_PASSWORD=your-secure-admin-password

# Timezone
TZ=America/New_York

# Logging
LOG_LEVEL=INFO
DEBUG=false
ENABLE_API_DOCS=false  # Set to true to expose Swagger docs

# SSL (set to true after setting up certificates)
ENABLE_SSL=false

# SSO (optional)
SSO_ENABLED=false
EOF
```

**IMPORTANT**: Edit the `.env` file and change:

- `DB_PASSWORD` to a strong, unique password
- `SECRET_KEY` to a secure random string (minimum 32 characters)
- `ADMIN_DEFAULT_PASSWORD` to a secure password

Generate secure keys:

```bash
# Generate SECRET_KEY (Linux/Mac)
openssl rand -hex 32

# Or use Python
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

#### 4. Start the Application

```bash
docker compose up -d
```

#### 5. Verify Deployment

```bash
# Check container status
docker compose ps

# View logs
docker compose logs -f

# Check health
curl http://localhost:8000/health
```

#### 6. Access the Application

Open your browser to: `http://localhost:8000`

Default credentials (change immediately):

- Username: `admin`
- Password: Value of `ADMIN_DEFAULT_PASSWORD` (default: `admin123`)

### Docker Volume Management

#### Using Docker Volumes (Recommended)

Docker volumes are managed by Docker and have no permission issues:

```yaml
volumes:
  - app_uploads:/app/uploads
  - app_logs:/app/logs
  - app_backups:/app/backups
```

Backup volumes:

```bash
# Backup a volume
docker run --rm -v medikeep_app_backups:/data -v $(pwd):/backup alpine tar czf /backup/backups.tar.gz -C /data .

# Restore a volume
docker run --rm -v medikeep_app_backups:/data -v $(pwd):/backup alpine tar xzf /backup/backups.tar.gz -C /data
```

#### Using Bind Mounts

For easier access to files from the host:

```yaml
volumes:
  - ./uploads:/app/uploads
  - ./logs:/app/logs
  - ./backups:/app/backups
```

**Important**: Fix permissions first:

```bash
# Create directories
mkdir -p uploads logs backups

# Set ownership (use your user ID)
sudo chown -R 1000:1000 uploads logs backups

# Or use PUID/PGID in docker-compose.yml:
environment:
  PUID: 1000  # Your user ID: id -u
  PGID: 1000  # Your group ID: id -g
```

See [BIND_MOUNT_PERMISSIONS.md](../BIND_MOUNT_PERMISSIONS.md) for detailed troubleshooting.

### Read-Only Root Filesystem

MediKeep can run with a read-only root filesystem, but `/tmp` must stay writable. Uploads larger than about 1 MB (including uploaded backup files) are buffered there before they are saved, and backups and OCR also use it. Without it, large uploads fail with a 500 error, the app logs `request_body_buffer_failed`, and it logs a `temp_dir_unwritable` warning at startup.

Docker Compose:

```yaml
medikeep-app:
  read_only: true
  tmpfs:
    - /tmp
  volumes:
    - app_uploads:/app/uploads
    - app_logs:/app/logs
    - app_backups:/app/backups
```

Kubernetes:

```yaml
# in the pod spec
volumes:
  - name: tmp
    emptyDir: {}
# in the container spec
securityContext:
  readOnlyRootFilesystem: true
volumeMounts:
  - name: tmp
    mountPath: /tmp
```

Notes:

- `/app/uploads`, `/app/logs` and `/app/backups` still need writable volumes.
- If you set a size limit on the tmpfs or `emptyDir`, leave room for the database dump, which is staged there while a backup is built, and for twice the size of the largest backup file you upload for restore: the upload is held there twice while it is saved to `/app/backups`. A restore also stages a database dump there while it creates the safety backup for a full restore, even when the backup being restored is already in `/app/backups`. Extracting the backup itself does not use `/tmp`: restored files are staged on the uploads volume and the database dump under `/app/backups`.
- Restores work on a read-only root. They replace the contents of `/app/uploads` in place, leaving the trash directory (`TRASH_DIR`) alone.
- A Docker tmpfs and a `medium: Memory` `emptyDir` live in RAM and count against the container's memory limit. A plain `emptyDir` uses node disk.
- `PUID`/`PGID` cannot be used with a read-only root: the entrypoint changes the container user by editing `/etc/passwd`. Use Docker volumes, or set ownership on the host instead.
- To use a different writable path instead of `/tmp`, set `TMPDIR` to it.

### Building from Source

To build your own image instead of using the pre-built one:

```yaml
medikeep-app:
  build:
    context: .
    dockerfile: docker/Dockerfile
  # ... rest of configuration
```

Then build and start:

```bash
docker compose build
docker compose up -d
```

### Updating the Application

```bash
# Pull latest image
docker compose pull

# Recreate containers with new image
docker compose up -d

# Check logs for migration status
docker compose logs -f medikeep-app
```

Database migrations run automatically on container startup.

When upgrading from 0.76.1 or earlier, read
[Upgrading from 0.76.1 or earlier](../wiki/Installation-Guide.md#upgrading-from-0761-or-earlier-times-are-now-stored-in-utc)
first. It covers the database's time zone and `TZ`, which the upgrade uses even when the database is UTC.

## Environment Variables Reference

Complete reference of all configuration options from `app/core/config.py`.

### Core Application Settings

| Variable   | Type    | Default    | Description                                      |
| ---------- | ------- | ---------- | ------------------------------------------------ |
| `APP_NAME` | string  | `MediKeep` | Application name (hardcoded)                     |
| `VERSION`  | string  | `0.33.1`   | Application version (hardcoded)                  |
| `DEBUG`    | boolean | `true`     | Enable debug mode (set to `false` in production) |

### Database Configuration

| Variable       | Type    | Default        | Required | Description                                            |
| -------------- | ------- | -------------- | -------- | ------------------------------------------------------ |
| `DB_HOST`      | string  | `localhost`    | Yes      | PostgreSQL host                                        |
| `DB_PORT`      | integer | `5432`         | No       | PostgreSQL port                                        |
| `DB_NAME`      | string  | -              | Yes      | Database name                                          |
| `DB_USER`      | string  | -              | Yes      | Database user                                          |
| `DB_PASSWORD`  | string  | -              | Yes      | Database password                                      |
| `DATABASE_URL` | string  | Auto-generated | No       | Full connection string (overrides individual settings) |

**Example:**

```env
DB_HOST=postgres
DB_PORT=5432
DB_NAME=medical_records
DB_USER=medapp
DB_PASSWORD=secure-password-here
```

### Security Configuration

| Variable                      | Type    | Default                   | Required | Description                                |
| ----------------------------- | ------- | ------------------------- | -------- | ------------------------------------------ |
| `SECRET_KEY`                  | string  | *(auto-generated)*        | Recommended | JWT signing key (min 32 chars). Auto-generates ephemeral key if not set; JWTs and encrypted configs won't survive restarts without it, and two-factor cannot be turned on. See [Two-Factor Authentication](#two-factor-authentication) |
| `ALGORITHM`                   | string  | `HS256`                   | No       | JWT algorithm (hardcoded)                  |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | integer | `480`                     | No       | JWT token expiration (8 hours)             |
| `ADMIN_DEFAULT_PASSWORD`      | string  | `admin123`                | No       | Default admin password for fresh installs  |
| `ALLOW_USER_REGISTRATION`     | boolean | `true`                    | No       | Allow new user registration                |
| `RELEASE_CHECK_ENABLED`       | boolean | `true`                    | No       | **Check for updates**: shows signed-in users when a newer version is out, in the page footer and next to the version number in their settings. Release notes are not affected. Can be changed in **Admin > Settings > General** |
| `WHATS_NEW_POPUP_ENABLED`     | boolean | `true`                    | No       | **Show release notes after an upgrade**: each user sees the new version's notes once, at their first sign-in after an upgrade. Can be changed in **Admin > Settings > General** |
| `ALLOW_PRIVATE_INTEGRATION_URLS` | boolean | `true`                 | No       | Allow Paperless/Papra integration URLs that resolve to private/internal addresses (localhost, `10.x`, `172.16-31.x`, `192.168.x`). Defaults to `true` for self-hosted setups where these services run on a private LAN/Docker network. Set to `false` on internet-exposed / multi-user instances to restrict integrations to public addresses (SSRF hardening). Link-local / cloud-metadata addresses (`169.254.x`) are **always** blocked regardless of this setting. Integration connections are pinned to the validated addresses, and redirects to a different host, port or scheme are refused. |
| `DEBUG`                       | boolean | `false`                   | No       | Enable debug mode                          |
| `ENABLE_API_DOCS`             | boolean | `false`                   | No       | Expose OpenAPI/Swagger docs at `/api/v1/openapi.json` |
| `CORS_ALLOWED_ORIGINS`        | string  | `http://localhost:3000`   | No       | Comma-separated list of allowed CORS origins |

**Example:**

```env
SECRET_KEY=c7f9a8b2d3e4f5g6h7i8j9k0l1m2n3o4p5q6r7s8t9u0v1w2x3y4z5
ACCESS_TOKEN_EXPIRE_MINUTES=480
ADMIN_DEFAULT_PASSWORD=MySecurePassword123!
ALLOW_USER_REGISTRATION=true
```

### SSL/HTTPS Configuration

| Variable       | Type    | Default                    | Required       | Description             |
| -------------- | ------- | -------------------------- | -------------- | ----------------------- |
| `ENABLE_SSL`   | boolean | `false`                    | No             | Enable HTTPS            |
| `SSL_CERTFILE` | string  | `/app/certs/localhost.crt` | If SSL enabled | Path to SSL certificate |
| `SSL_KEYFILE`  | string  | `/app/certs/localhost.key` | If SSL enabled | Path to SSL private key |

**Example:**

```env
ENABLE_SSL=true
SSL_CERTFILE=/app/certs/medikeep.crt
SSL_KEYFILE=/app/certs/medikeep.key
```

### File Storage Configuration

| Variable                  | Type    | Default      | Description                                         |
| ------------------------- | ------- | ------------ | --------------------------------------------------- |
| `UPLOAD_DIR`              | path    | `./uploads`  | Upload directory path                               |
| `MAX_FILE_SIZE`           | integer | `10485760`   | Max file size in bytes (10MB)                       |
| `IMAGING_MAX_UPLOAD_SIZE` | integer | `2147483648` | Max DICOM import upload (a `.dcm` or a CD-export ZIP) in bytes (2GB) |
| `IMAGING_EXPORT_MAX_SIZE` | integer | `2147483648` | Max total size in bytes (2GB) of the DICOM files in one patient data export; larger exports are refused with 413. Export ZIPs are built under `UPLOAD_DIR/.imaging-staging`, so the uploads volume needs free space for the largest export (times concurrent exports) |

**Example:**

```env
UPLOAD_DIR=/app/uploads
MAX_FILE_SIZE=15728640  # 15MB
```

### Backup Configuration

| Variable                      | Type    | Default     | Description                    |
| ----------------------------- | ------- | ----------- | ------------------------------ |
| `BACKUP_DIR`                  | path    | `./backups` | Backup directory path          |
| `BACKUP_RETENTION_DAYS`       | integer | `7`         | Days to keep backups           |
| `BACKUP_MIN_COUNT`            | integer | `5`         | Minimum successful backups to always keep; failed attempts don't count |
| `BACKUP_MAX_COUNT`            | integer | `50`        | Warning threshold for backups  |
| `BACKUP_AUTO_CLEANUP_ENABLED` | boolean | `false`     | **Delete old backups automatically**: after each scheduled backup, apply the retention settings above to all backups, including manual ones. Off by default so upgrading never deletes backups. Can be changed in **Admin > Settings > Backups** |

Scheduled backups run in the time zone set by `TZ`, or the host's time zone when `TZ` is
unset. The schedule is set in **Admin > Settings > Backups**: every N hours (1-168), daily,
weekly on one or more days, or monthly on a day from 1 to 28. Interval schedules count from when the last backup started,
or from when the schedule was saved if that is later, so a restart does not postpone the
next one. If a scheduled backup was missed while the app was down, one backup runs about
5 minutes after startup, unless the regular run comes sooner. Saving a schedule never
starts a backup straight away. Backup ages for retention are measured in UTC.

**Example:**

```env
BACKUP_DIR=/app/backups
BACKUP_RETENTION_DAYS=30
BACKUP_MIN_COUNT=10
BACKUP_MAX_COUNT=100
```

### Trash/Soft Delete Configuration

| Variable               | Type    | Default           | Description                       |
| ---------------------- | ------- | ----------------- | --------------------------------- |
| `TRASH_DIR`            | path    | `./uploads/trash` | Trash directory for deleted files |
| `TRASH_RETENTION_DAYS` | integer | `30`              | Days to keep deleted files        |

**Example:**

```env
TRASH_DIR=/app/uploads/trash
TRASH_RETENTION_DAYS=60
```

### Activity and Notification History Retention

A cleanup job runs daily at 03:30 (facility time) and once a few minutes after startup. `0` keeps rows forever.
Both can be changed in **Admin > Settings > Data and storage**.

| Variable                              | Type    | Default | Description                                                                                                   |
| ------------------------------------- | ------- | ------- | ------------------------------------------------------------------------------------------------------------- |
| `ACTIVITY_LOG_RETENTION_DAYS`         | integer | `0`     | Days to keep activity log entries (record changes, sign-ins and their IP addresses). `0`, or 1-3650 |
| `NOTIFICATION_HISTORY_RETENTION_DAYS` | integer | `0`     | Days to keep sent-notification history. `0`, or 2-3650                                                       |

Older activity entries also disappear from the Audit Log and Recent Activity. The `security.log` file is not
affected; it follows the log rotation settings.

### Sign-in Throttling

| Variable                           | Type    | Default | Description                                                        |
| ---------------------------------- | ------- | ------- | ------------------------------------------------------------------ |
| `LOGIN_MAX_FAILED_ATTEMPTS`        | integer | `10`    | Failed password checks allowed per username from one client IP per window; `0` turns this limit off |
| `LOGIN_MAX_FAILED_ATTEMPTS_PER_IP` | integer | `30`    | Failed password checks allowed per client IP per window; `0` turns this limit off |
| `LOGIN_FAILED_WINDOW_MINUTES`      | integer | `15`    | Window length; at least `1`                                        |

Covers password sign-in and the GitHub account-linking step. Only failures count, so
someone who signs in correctly is never slowed down. Once a username or address runs
out, sign-in answers `429` until the oldest failure is more than one window old, even
with the right password. Counters live in process memory and reset when the container
restarts, so restarting is the quickest way to let a locked-out person back in.

The username limit is counted separately for each client IP, so wrong passwords sent
from one address do not lock the account for people signing in from elsewhere. Where
every client appears to come from the same address (see below), the username limit is
effectively shared, and someone who knows a username can keep that account locked out
of password sign-in. If that happens, restart the container, or set
`LOGIN_MAX_FAILED_ATTEMPTS=0` and rely on the per-IP limit.

A negative limit, or a window under one minute, stops the container at startup.

The per-IP limit is higher because behind Docker's userland proxy, or a reverse proxy
that is not trusted (see [Trusted Proxy Configuration](#trusted-proxy-configuration)),
every client can appear to come from the same address.

### Two-Factor Authentication

Users can turn on authenticator-app codes (TOTP) for their own account in Settings.
Nobody is enrolled by default, and SSO sign-ins never ask for a code, since the
identity provider is responsible for its own multi-factor checks.

| Variable             | Type    | Default    | Description |
| -------------------- | ------- | ---------- | ----------- |
| `TWO_FACTOR_ENABLED` | boolean | `true`     | Emergency switch. `false` lets users who turned on two-factor sign in with their password alone, and stops anyone turning it on. Accepts true/false, 1/0, yes/no, on/off; any other value stops the container at startup |
| `TWO_FACTOR_REMEMBER_DAYS` | integer | `30` | How long "Don't ask again on this browser" lasts after a code is entered. `0` removes the option and stops honouring browsers remembered before. 0 to 365; anything else stops the container at startup |
| `TOTP_ISSUER`        | string  | `MediKeep` | Name shown next to the account in authenticator apps; useful when you run more than one instance |
| `MFA_SALT`           | string  | *(derived from `SECRET_KEY`)* | Salt for encrypting authenticator secrets. Leave unset unless you have a reason to pin it |

These are not in the example compose files. Add them to the app service's
`environment:` when you need them.

**Keep `SECRET_KEY` stable.** Authenticator secrets are encrypted with a key derived
from `SECRET_KEY`. If it changes, or is restored onto a host with a different one,
those secrets can no longer be read. Users then sign in with one of their backup
codes, which are hashed rather than encrypted and keep working. While `SECRET_KEY` is
unset, and the server generates a new one at each start, nobody can turn two-factor on.

**Recovering an account:**

1. The user signs in with a backup code, then turns two-factor off and on again in
   Settings to get a new authenticator and new codes
2. If they have no backup codes left, reset their two-factor from the host:

   ```bash
   docker exec -it medikeep-app python app/scripts/reset_user_mfa.py --username alice
   ```

   This deletes their authenticator secret and backup codes and signs out all their
   sessions. Their password is unchanged.
3. If several users are locked out at once, for example after a lost `SECRET_KEY`,
   set `TWO_FACTOR_ENABLED=false` and restart. Everyone signs in with a password while
   you sort it out. Startup logs a warning for as long as it is off and users are
   enrolled

The second sign-in step is held in memory for 5 minutes. A restart in between just
means signing in with the password again.

### SSO Configuration

| Variable                        | Type       | Default | Required       | Description                                                               |
| ------------------------------- | ---------- | ------- | -------------- | ------------------------------------------------------------------------- |
| `SSO_ENABLED`                   | boolean    | `false` | No             | Enable SSO authentication                                                 |
| `SSO_PROVIDER_TYPE`             | string     | `oidc`  | If SSO enabled | Provider: `google`, `github`, `oidc`, `authentik`, `authelia`, `keycloak` |
| `SSO_CLIENT_ID`                 | string     | -       | If SSO enabled | OAuth client ID                                                           |
| `SSO_CLIENT_SECRET`             | string     | -       | If SSO enabled | OAuth client secret                                                       |
| `SSO_ISSUER_URL`                | string     | -       | For OIDC       | OIDC issuer URL                                                           |
| `SSO_REDIRECT_URI`              | string     | -       | If SSO enabled | OAuth redirect URI                                                        |
| `SSO_ALLOWED_DOMAINS`           | JSON array | `[]`    | No             | Allowed email domains                                                     |
| `SSO_RATE_LIMIT_ATTEMPTS`       | integer    | `30`    | No             | Max `POST /api/v1/auth/sso/initiate` calls per IP per window              |
| `SSO_RATE_LIMIT_WINDOW_MINUTES` | integer    | `10`    | No             | Rate limit window                                                         |
| `SSO_ONLY_MODE`                 | boolean    | `false` | No             | Refuse password login and password registration; requires `SSO_ENABLED`   |
| `SSO_AUTO_REDIRECT`             | boolean    | `false` | No             | Send unauthenticated visitors straight to the IdP; requires `SSO_ENABLED` |

**SSO rate limiting:** these two variables throttle `POST /api/v1/auth/sso/initiate`,
the unauthenticated endpoint that starts the sign-in redirect. Exceeding the limit
returns `429` with `Retry-After` and `X-RateLimit-*` headers. The limit is **per client
IP**, and counters live in process memory - they are not shared between workers and
reset when the container restarts.

Two consequences worth knowing before tuning these:

- The limit is per client address, which behind a reverse proxy means the address
  the proxy reports in `X-Forwarded-For` — believed by default only from a proxy on
  a private network. See [Trusted Proxy Configuration](#trusted-proxy-configuration).
- Each sign-in attempt is one attempt against the limit. With `SSO_AUTO_REDIRECT` on,
  an unauthenticated page load starts one without anyone clicking anything, so a
  household or CGNAT range sharing one address can plausibly reach the limit. The
  default was raised from 10 to
  30 per 10 minutes for exactly that reason; raise `SSO_RATE_LIMIT_ATTEMPTS` further if
  anyone is turned away in ordinary use. Under `SSO_ONLY_MODE` there is no
  password login to fall back on, so being throttled means no way in until the window
  rolls off — and on a self-hosted instance the person who happens to be throttled may
  well be you, with no second account to check from. What the limit actually bounds is how
  much sign-in state any *one* client address can mint; it is not a global ceiling, since
  enough distinct live addresses still grow the store. That global bound is a separate
  10,000-entry cap on the SSO state store, which evicts the oldest entries rather than
  growing without limit. So tune this limit for the household, not for the worst case —
  the worst case is held elsewhere.

**SSO-only mode and auto-redirect:** `SSO_ONLY_MODE` makes the identity provider the
only way in — `POST /auth/login` and `POST /auth/register` return `403` before any
credential check, and the login page hides the password form rather than drawing one
every submission of which is refused. `SSO_AUTO_REDIRECT` sends an unauthenticated
visitor arriving at `/login` to the IdP without interaction.

> **`/login?local=1` suppresses the redirect, not `SSO_ONLY_MODE`.** It is the escape
> hatch for reaching the login page while auto-redirect is on — under `SSO_ONLY_MODE`
> the password form stays hidden either way, since the server refuses those
> credentials no matter which URL asked for the form. Any `reason=` on the login URL
> (a sign-out, an expired session) suppresses the redirect the same way, so ending a
> session does not bounce straight back to a provider that still holds its own.

| `SSO_ENABLED` | `SSO_ONLY_MODE` | `SSO_AUTO_REDIRECT` | Result                                                           |
| ------------- | --------------- | ------------------- | ---------------------------------------------------------------- |
| `false`       | `false`         | `false`             | Current behavior, unchanged                                      |
| `false`       | either flag set | either flag set     | **Startup failure** with an explicit error                       |
| `true`        | `false`         | `false`             | Standard SSO — login form plus an SSO button                     |
| `true`        | `true`          | `false`             | `/auth/login` and `/auth/register` return `403`; password form hidden |
| `true`        | `false`         | `true`              | Visitors are sent to the IdP; password login still works via `?local=1` |
| `true`        | `true`          | `true`              | Pure SSO front door — no password form, no button to click        |

**The app refuses to start** if *either* flag is set without `SSO_ENABLED`, or with an
incomplete provider configuration. The failure is logged from the startup hook with
the offending variable named. This is deliberate: booting with password login refused
and no working SSO means nobody can sign in, and that is far harder to diagnose after
the fact.

**These two flags and `SSO_ENABLED` are parsed strictly.** `true`/`false`, `1`/`0`,
`yes`/`no`, and `on`/`off` are accepted in any case; an empty value means unset.
Anything else fails the boot with an error naming the variable and showing what it was
set to, rather than being read as `false`. Everywhere else `false` merely means "off",
but for `SSO_ONLY_MODE` it means password login is still open, so a misread value would
leave an instance accepting credentials its operator believes are refused — with
nothing in the logs to say so. `SSO_ENABLED` is parsed the same way because it gates
the other two: read loosely, `SSO_ENABLED=1` would resolve to `false` while
`SSO_ONLY_MODE=1` resolved to `true`, and that pairing refuses the boot of an instance
whose SSO is configured and working.

Compose strips `#` comments from env files when the hash is unquoted and preceded by a
space, and trims whitespace. That holds after a quoted value too, so `true # sso only`
and `"true" # sso only` both arrive as `true`. The values that actually arrive unreadable
are a typo (`fasle`), a hash *inside* the quotes (`"true # sso only"`), a hash with no
space before it (`true# sso only`), or anything set through a vehicle that does no such
parsing — an Unraid template field, a literal in the compose `environment:` block, or a
`docker run -e` argument quoted to keep the hash. An unquoted `-e VAR=true # note` typed
at a shell is fine: the shell strips the comment before Docker is invoked.

If `SSO_ONLY_MODE` is combined with registration disabled, no new user can enter by
any self-service route. That is valid for a sealed instance and is logged as a startup
warning rather than a failure.

**Recovering from a locked-out instance.** There is deliberately no in-app toggle for
these settings, so a broken IdP cannot make itself unfixable:

1. Set `SSO_ONLY_MODE=false` and recreate the container (`docker compose up -d`, or
   your equivalent — a plain `docker restart` reuses the old environment). Then sign in
   locally. This is the primary path and the only one that works when the IdP itself is
   unreachable. Two conditions on it:
   - **Clear `SSO_AUTO_REDIRECT` too, or use `/login?local=1`.** Left on, it bounces
     you to the provider that is down before you ever see the password form.
   - **Some account must have a local password.** Accounts created through the IdP
     (`auth_method='sso'`) have none; a local account that later linked an identity is
     `hybrid` and keeps its own. If every account is pure SSO, turn the flag off and
     then create a password admin per step 2 — `--promote` preserves a password that is
     not there.

     The instance checks this for you on a normal startup: if `SSO_ONLY_MODE` is on and
     no account has a usable password, startup logs a `sso_only_no_local_password`
     warning saying this step will not recover anything. Seeing it in `docker logs`
     while things are working is the cheapest time to fix it. The check queries the
     database, so it is skipped when `SKIP_MIGRATIONS=true` — do not read a quiet boot
     in that mode as confirmation that a local password exists.
2. Run `create_emergency_admin.py` inside the container
   (`docker compose exec -it medikeep-app python app/scripts/create_emergency_admin.py …`),
   or directly from the repo root on a host install.
   - **No admin rights, SSO working:** `--username <existing> --promote`. Promotion
     grants admin and preserves the existing password.
   - **No account with a password:** `--username <new-name> --force`. `--force` is
     required because admin accounts do exist, they simply cannot answer a password
     prompt. Creating one does not help while `SSO_ONLY_MODE=true` — password login is
     refused for it too — so pair it with step 1.
   - **Omit `--password`** in both cases; the script prompts twice, hidden, keeping the
     credential out of shell history and `ps`.
3. Startup validation catches the most likely misconfiguration before it takes effect.

**Example (Google):**

```env
SSO_ENABLED=true
SSO_PROVIDER_TYPE=google
SSO_CLIENT_ID=your-client-id.apps.googleusercontent.com
SSO_CLIENT_SECRET=your-client-secret
SSO_REDIRECT_URI=https://medikeep.example.com/auth/sso/callback
SSO_ALLOWED_DOMAINS=["example.com"]
```

**Example (OIDC/Keycloak):**

```env
SSO_ENABLED=true
SSO_PROVIDER_TYPE=keycloak
SSO_CLIENT_ID=medikeep
SSO_CLIENT_SECRET=your-secret
SSO_ISSUER_URL=https://keycloak.example.com/realms/master
SSO_REDIRECT_URI=https://medikeep.example.com/auth/sso/callback
```

### Trusted Proxy Configuration

| Variable            | Type   | Default          | Required | Description                                                   |
| ------------------- | ------ | ---------------- | -------- | ------------------------------------------------------------- |
| `TRUSTED_PROXY_IPS` | string | private ranges   | No       | Peers whose `X-Forwarded-For` / `X-Real-IP` headers are believed |

`X-Forwarded-For` and `X-Real-IP` are ordinary request headers — anything that can
reach the app can send them, so the app reads them only from peers it trusts, and
otherwise uses the socket address. That address is what rate limits bucket on and
what the security log and activity trail record.

Unset, the app trusts loopback and the private ranges (`10/8`, `172.16/12`,
`192.168/16`, `fd00::/8`), which is where a reverse proxy on a Docker network or the
same host connects from. A caller on the public internet cannot arrive from one of
those, so their headers are ignored. Most deployments need nothing here.

Set it explicitly in two cases:

```bash
# Pin one proxy, so no other private peer is believed
TRUSTED_PROXY_IPS=172.18.0.5

# Trust nothing: the container is exposed directly, and every caller arrives as a
# Docker bridge address that only looks private
TRUSTED_PROXY_IPS=none
```

**Your proxy must set both headers itself, not pass the client's along.** The nginx and
Apache examples later in this guide do (`proxy_set_header X-Real-IP $remote_addr` and
`X-Forwarded-For $proxy_add_x_forwarded_for`), as do Traefik, Caddy and Nginx Proxy
Manager by default. It matters most for `X-Real-IP`: `X-Forwarded-For` is a chain your
proxy appends to, so a value a visitor invents is discarded, while `X-Real-IP` is a
single value with nothing to check it against. A proxy that forwards the visitor's copy
of it lets that visitor choose the address this app records.

**Cloudflare and other CDNs need nothing here.** When a CDN sits in front of your own
reverse proxy, its edge addresses are recognised and stepped over so the visitor behind
them is the address recorded. Cloudflare's published ranges ship with the app. Note the
asymmetry: an edge is skipped *within* a chain your proxy vouched for, but a request
arriving straight from one is not trusted — otherwise anyone could point their own
Cloudflare account at your origin and choose their address. If you run a CDN straight to
this app with no reverse proxy of your own, or one whose ranges are not bundled, add its
ranges to `TRUSTED_PROXY_IPS`.

An entry that cannot be parsed is logged as a warning and ignored rather than
stopping the container. The startup log states which mode is in force:

```
Client IP resolution: forwarded headers honored from private ranges (default), 6 network(s).
```

### Paperless-ngx Integration

| Variable                          | Type    | Default                         | Description                      |
| --------------------------------- | ------- | ------------------------------- | -------------------------------- |
| `PAPERLESS_REQUEST_TIMEOUT`       | integer | `30`                            | API request timeout (seconds)    |
| `PAPERLESS_CONNECT_TIMEOUT`       | integer | `10`                            | Connection timeout (seconds)     |
| `PAPERLESS_UPLOAD_TIMEOUT`        | integer | `300`                           | Upload timeout (5 minutes)       |
| `PAPERLESS_PROCESSING_TIMEOUT`    | integer | `1800`                          | Max processing time (30 minutes) |
| `PAPERLESS_STATUS_CHECK_INTERVAL` | integer | `10`                            | Status check interval (seconds)  |
| `PAPERLESS_MAX_UPLOAD_SIZE`       | integer | `52428800`                      | Max upload size (50MB)           |
| `PAPERLESS_RETRY_ATTEMPTS`        | integer | `3`                             | Number of retry attempts         |
| `PAPERLESS_SALT`                  | string  | `paperless_integration_salt_v1` | Encryption salt                  |

**Example:**

```env
PAPERLESS_REQUEST_TIMEOUT=60
PAPERLESS_UPLOAD_TIMEOUT=600
PAPERLESS_MAX_UPLOAD_SIZE=104857600  # 100MB
```

### MCP (AI Agent Access)

MCP lets AI agents reach medical records through the Model Context Protocol at `/mcp`. It is available unless `FEATURE_MCP_ENABLED=false`, and stays off until an admin turns it on and allows each account. See [mcp-design.md](mcp-design.md).

| Variable                  | Type    | Default                   | Description |
| ------------------------- | ------- | ------------------------- | ----------- |
| `FEATURE_MCP_ENABLED`     | boolean | `true`                    | Operator kill switch. Off: every MCP route answers 404, the MCP admin page is hidden, and each startup revokes every MCP token and turns the MCP instance switch off. Users' MCP settings are kept: after turning the flag back on, an admin turns the instance switch on again and users create new tokens. On: an admin can turn MCP on at **Admin → Tools → AI access (MCP)**. An unreadable value stops the app from starting. |
| `MCP_ALLOWED_HOSTS`       | list    | `localhost,127.0.0.1,::1` | Comma-separated host names accepted on `/mcp` (protection against DNS rebinding); the port is ignored. Add the name clients use to reach MediKeep, e.g. `medikeep.example.com` or `192.168.1.10`. |
| `MCP_ALLOW_INSECURE_HTTP` | boolean | `false`                   | Allow MCP over plain HTTP from clients other than the machine MediKeep runs on. Leave off unless the network is trusted: tokens and records would cross it unencrypted. |

MCP requires HTTPS except for clients on the same machine. Behind a reverse proxy, the proxy must send `X-Forwarded-Proto` and be listed in `TRUSTED_PROXY_IPS` (the default trusts private ranges). Under Docker, a client on the Docker host itself still arrives from the bridge network, not loopback, so it needs HTTPS or `MCP_ALLOW_INSECURE_HTTP=true`.

**Example:**

```env
MCP_ALLOWED_HOSTS=medikeep.example.com,localhost
```

### Logging Configuration

| Variable             | Type    | Default  | Description                                    |
| -------------------- | ------- | -------- | ---------------------------------------------- |
| `LOG_LEVEL`          | string  | `INFO`   | Log level: `DEBUG`, `INFO`, `WARNING`, `ERROR` |
| `LOG_DIR`            | string  | `./logs` | Log directory path                             |
| `LOG_RETENTION_DAYS` | integer | `180`    | Days to keep logs                              |
| `ENABLE_DEBUG_LOGS`  | boolean | `false`  | Enable debug logging                           |

**Example:**

```env
LOG_LEVEL=INFO
LOG_DIR=/app/logs
LOG_RETENTION_DAYS=365
```

### Log Rotation Configuration

| Variable                    | Type    | Default | Description                                 |
| --------------------------- | ------- | ------- | ------------------------------------------- |
| `LOG_ROTATION_METHOD`       | string  | `auto`  | Method: `auto`, `python`, `logrotate`       |
| `LOG_ROTATION_SIZE`         | string  | `5M`    | Size threshold (e.g., `5M`, `10M`, `1G`)    |
| `LOG_ROTATION_TIME`         | string  | `daily` | Time interval: `daily`, `weekly`, `monthly` |
| `LOG_ROTATION_BACKUP_COUNT` | integer | `30`    | Number of rotated files to keep             |
| `LOG_COMPRESSION`           | boolean | `true`  | Compress rotated logs                       |

**Example:**

```env
LOG_ROTATION_METHOD=logrotate
LOG_ROTATION_SIZE=10M
LOG_ROTATION_TIME=daily
LOG_ROTATION_BACKUP_COUNT=60
LOG_COMPRESSION=true
```

In Docker, logrotate is automatically configured. See [Log Rotation](#log-rotation) section.

### Database Sequence Monitoring

| Variable                          | Type    | Default | Description                |
| --------------------------------- | ------- | ------- | -------------------------- |
| `ENABLE_SEQUENCE_MONITORING`      | boolean | `true`  | Enable sequence monitoring |
| `SEQUENCE_CHECK_ON_STARTUP`       | boolean | `true`  | Check sequences at startup |
| `SEQUENCE_AUTO_FIX`               | boolean | `true`  | Auto-fix sequence issues   |
| `SEQUENCE_MONITOR_INTERVAL_HOURS` | integer | `24`    | Monitoring interval        |

**Example:**

```env
ENABLE_SEQUENCE_MONITORING=true
SEQUENCE_CHECK_ON_STARTUP=true
SEQUENCE_AUTO_FIX=true
```

### Lab PDF OCR

| Variable                 | Type    | Default | Description                                                                 |
| ------------------------ | ------- | ------- | --------------------------------------------------------------------------- |
| `OCR_LANGUAGES`          | string  | `eng`   | Tesseract languages for scanned PDFs, joined with `+`                       |
| `OCR_FALLBACK_ENABLED`   | boolean | `true`  | Retry with OCR when a lab parser finds too few tests in a digital PDF       |
| `OCR_FALLBACK_MIN_TESTS` | integer | `5`     | Test count below which the OCR fallback runs                                |

The Docker image includes English (`eng`), German (`deu`) and Greek (`ell`). Keep `eng` in the list, since lab reports in any language use Latin-script abbreviations and units. Each extra language slows OCR down; digital PDFs that parse without OCR are unaffected. Languages that are not installed are skipped with a warning in the log.

**Example:**

```env
OCR_LANGUAGES=eng+deu+ell
```

### Docker-Specific Variables

| Variable | Type    | Default            | Description                                 |
| -------- | ------- | ------------------ | ------------------------------------------- |
| `PUID`   | integer | `1000`             | User ID for file permissions (bind mounts)  |
| `PGID`   | integer | `1000`             | Group ID for file permissions (bind mounts) |
| `TZ`     | string  | `America/New_York` | Container timezone                          |

**Example:**

```env
PUID=1000
PGID=1000
TZ=Europe/London
```

### Docker Secrets (`_FILE` Pattern)

MediKeep supports the Docker `_FILE` convention used by the official PostgreSQL image. Instead of passing secrets as plain environment variables, you can point to a file containing the secret value.

**How it works:** For any supported variable (e.g., `DB_PASSWORD`), set `DB_PASSWORD_FILE=/run/secrets/db_password` and MediKeep will read the secret from that file at startup.

**Precedence:** If both `VAR` and `VAR_FILE` are set, the direct `VAR` value wins and a warning is logged.

| `_FILE` Variable | Corresponding Variable |
|---|---|
| `DB_USER_FILE` | `DB_USER` |
| `DB_PASSWORD_FILE` | `DB_PASSWORD` |
| `DATABASE_URL_FILE` | `DATABASE_URL` |
| `SECRET_KEY_FILE` | `SECRET_KEY` |
| `ADMIN_DEFAULT_PASSWORD_FILE` | `ADMIN_DEFAULT_PASSWORD` |
| `SSO_CLIENT_ID_FILE` | `SSO_CLIENT_ID` |
| `SSO_CLIENT_SECRET_FILE` | `SSO_CLIENT_SECRET` |
| `PAPERLESS_SALT_FILE` | `PAPERLESS_SALT` |
| `MFA_SALT_FILE` | `MFA_SALT` |
| `NOTIFICATION_ENCRYPTION_SALT_FILE` | `NOTIFICATION_ENCRYPTION_SALT` |

#### Example: Docker Compose with File-Based Secrets

1. **Create secret files:**

```bash
mkdir -p secrets
echo -n "my-database-password" > secrets/db_password.txt
echo -n "my-jwt-secret-key-min-32-chars-long" > secrets/secret_key.txt
chmod 600 secrets/*.txt
```

2. **Update `docker-compose.yml`:**

```yaml
services:
  postgres:
    # PostgreSQL 15-18 supported; changing this major on an existing volume requires pg_upgrade
    image: postgres:15.8-alpine
    environment:
      POSTGRES_DB: medical_records
      POSTGRES_USER: medapp
      POSTGRES_PASSWORD_FILE: /run/secrets/db_password
    secrets:
      - db_password

  medikeep-app:
    image: ghcr.io/afairgiant/medikeep:latest
    environment:
      DB_HOST: postgres
      DB_PORT: 5432
      DB_NAME: medical_records
      DB_USER: medapp
      DB_PASSWORD_FILE: /run/secrets/db_password
      SECRET_KEY_FILE: /run/secrets/secret_key
    secrets:
      - db_password
      - secret_key

secrets:
  db_password:
    file: ./secrets/db_password.txt
  secret_key:
    file: ./secrets/secret_key.txt
```

The secrets are processed in two layers:
- **Shell entrypoint** resolves `_FILE` vars before Python starts (critical for `DATABASE_URL` which is needed at import time)
- **Python helper** (`app/core/secrets.py`) handles any remaining `_FILE` lookups within the application

## SSL/HTTPS Setup

### Using Self-Signed Certificates (Development/Testing)

#### 1. Generate Certificates

```bash
# Create certificates directory
mkdir certs
cd certs

# Generate self-signed certificate (valid for 1 year)
openssl req -x509 -newkey rsa:2048 \
  -keyout localhost.key \
  -out localhost.crt \
  -days 365 \
  -nodes \
  -subj "/CN=localhost"

cd ..
```

#### 2. Mount Certificates in Docker

Edit `docker-compose.yml`:

```yaml
volumes:
  - app_uploads:/app/uploads
  - app_logs:/app/logs
  - app_backups:/app/backups
  - ./certs:/app/certs:ro # Add this line
```

#### 3. Enable SSL

Update `.env`:

```env
ENABLE_SSL=true
```

#### 4. Restart Container

```bash
docker compose down
docker compose up -d
```

Access via: `https://localhost:8000`

**Note**: Browsers will show a security warning for self-signed certificates. Click "Advanced" and "Proceed to localhost".

### Using Let's Encrypt (Production)

For production, use Let's Encrypt with a reverse proxy (recommended) or certbot directly.

#### Option 1: With Reverse Proxy (Recommended)

Use Nginx, Caddy, or Traefik to handle SSL termination. See [Reverse Proxy Configuration](#reverse-proxy-configuration).

#### Option 2: Direct with Certbot

```bash
# Install certbot
sudo apt-get install certbot

# Generate certificate
sudo certbot certonly --standalone -d medikeep.example.com

# Copy certificates
sudo cp /etc/letsencrypt/live/medikeep.example.com/fullchain.pem ./certs/medikeep.crt
sudo cp /etc/letsencrypt/live/medikeep.example.com/privkey.pem ./certs/medikeep.key
sudo chown $(id -u):$(id -g) ./certs/*

# Update .env
ENABLE_SSL=true
SSL_CERTFILE=/app/certs/medikeep.crt
SSL_KEYFILE=/app/certs/medikeep.key
```

Set up auto-renewal:

```bash
# Add to crontab
0 3 * * * certbot renew --post-hook "cp /etc/letsencrypt/live/medikeep.example.com/*.pem /path/to/certs/ && docker compose restart medikeep-app"
```

### Using Custom Certificates

If you have certificates from your organization:

```bash
# Copy certificates to certs directory
cp your-cert.crt certs/medikeep.crt
cp your-key.key certs/medikeep.key

# Update .env
ENABLE_SSL=true
SSL_CERTFILE=/app/certs/medikeep.crt
SSL_KEYFILE=/app/certs/medikeep.key
```

### Testing HTTPS

```bash
# Check certificate
openssl s_client -connect localhost:8000 -showcerts

# Test with curl
curl -k https://localhost:8000/health

# Check in browser
# Visit: https://localhost:8000
```

## Reverse Proxy Configuration

Using a reverse proxy is recommended for production to handle SSL termination and additional security.

> **The `X-Forwarded-For` these examples set is believed by default** when the proxy
> connects from a private address, which is the usual case. See
> [Trusted Proxy Configuration](#trusted-proxy-configuration) for when to set
> `TRUSTED_PROXY_IPS` explicitly.

### Nginx Configuration

The examples below cap request bodies at 100MB with `client_max_body_size`. Imaging
imports send a whole CD export (often 300MB to 2GB) in one request, so raise it to at
least `IMAGING_MAX_UPLOAD_SIZE`, at minimum for `/api/v1/imaging-studies/import`, or
those imports fail with `413` from the proxy. Uploads are streamed to disk under
`UPLOAD_DIR`, so the uploads volume needs room for the upload plus the imported images.

#### Basic HTTP

```nginx
# /etc/nginx/sites-available/medikeep
server {
    listen 80;
    server_name medikeep.example.com;

    # Increase timeouts for large uploads
    client_max_body_size 100M;
    client_body_timeout 300s;

    location / {
        proxy_pass http://localhost:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;

        # Timeouts for long uploads
        proxy_connect_timeout 300s;
        proxy_send_timeout 300s;
        proxy_read_timeout 300s;
    }

    # Health check endpoint (optional)
    location /health {
        proxy_pass http://localhost:8000/health;
        access_log off;
    }
}
```

#### HTTPS with Let's Encrypt

```nginx
# /etc/nginx/sites-available/medikeep
server {
    listen 80;
    server_name medikeep.example.com;
    return 301 https://$server_name$request_uri;
}

server {
    listen 443 ssl http2;
    server_name medikeep.example.com;

    # SSL Configuration
    ssl_certificate /etc/letsencrypt/live/medikeep.example.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/medikeep.example.com/privkey.pem;
    ssl_protocols TLSv1.2 TLSv1.3;
    ssl_ciphers HIGH:!aNULL:!MD5;
    ssl_prefer_server_ciphers on;

    # HSTS (optional but recommended)
    add_header Strict-Transport-Security "max-age=31536000; includeSubDomains" always;

    # File upload limits
    client_max_body_size 100M;
    client_body_timeout 300s;

    # Gzip compression
    gzip on;
    gzip_vary on;
    gzip_min_length 1024;
    gzip_types text/plain text/css text/xml text/javascript application/javascript application/json;

    location / {
        proxy_pass http://localhost:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto https;

        # Timeouts
        proxy_connect_timeout 300s;
        proxy_send_timeout 300s;
        proxy_read_timeout 300s;
    }

    # Static files caching (if serving static directly)
    location ~* \.(jpg|jpeg|png|gif|ico|css|js)$ {
        proxy_pass http://localhost:8000;
        expires 1y;
        add_header Cache-Control "public, immutable";
    }
}
```

Enable and test:

```bash
sudo ln -s /etc/nginx/sites-available/medikeep /etc/nginx/sites-enabled/
sudo nginx -t
sudo systemctl reload nginx
```

### Apache Configuration

```apache
# /etc/apache2/sites-available/medikeep.conf
<VirtualHost *:80>
    ServerName medikeep.example.com
    Redirect permanent / https://medikeep.example.com/
</VirtualHost>

<VirtualHost *:443>
    ServerName medikeep.example.com

    # SSL Configuration
    SSLEngine on
    SSLCertificateFile /etc/letsencrypt/live/medikeep.example.com/fullchain.pem
    SSLCertificateKeyFile /etc/letsencrypt/live/medikeep.example.com/privkey.pem

    # Security headers
    Header always set Strict-Transport-Security "max-age=31536000; includeSubDomains"
    Header always set X-Frame-Options "SAMEORIGIN"
    Header always set X-Content-Type-Options "nosniff"

    # Proxy configuration
    ProxyPreserveHost On
    ProxyPass / http://localhost:8000/
    ProxyPassReverse / http://localhost:8000/

    # Upload limits
    LimitRequestBody 104857600  # 100MB

    # Timeout settings
    ProxyTimeout 300
</VirtualHost>
```

Enable modules and site:

```bash
sudo a2enmod proxy proxy_http ssl headers
sudo a2ensite medikeep
sudo apache2ctl configtest
sudo systemctl reload apache2
```

### Traefik Configuration (Docker Labels)

```yaml
services:
  medikeep-app:
    image: ghcr.io/afairgiant/medikeep:latest
    labels:
      - 'traefik.enable=true'
      - 'traefik.http.routers.medikeep.rule=Host(`medikeep.example.com`)'
      - 'traefik.http.routers.medikeep.entrypoints=websecure'
      - 'traefik.http.routers.medikeep.tls.certresolver=letsencrypt'
      - 'traefik.http.services.medikeep.loadbalancer.server.port=8000'

      # HTTP to HTTPS redirect
      - 'traefik.http.routers.medikeep-http.rule=Host(`medikeep.example.com`)'
      - 'traefik.http.routers.medikeep-http.entrypoints=web'
      - 'traefik.http.routers.medikeep-http.middlewares=redirect-to-https'
      - 'traefik.http.middlewares.redirect-to-https.redirectscheme.scheme=https'
```

### Caddy Configuration

Caddy automatically handles HTTPS with Let's Encrypt:

```caddy
# Caddyfile
medikeep.example.com {
    reverse_proxy localhost:8000

    # Upload limits
    request_body {
        max_size 100MB
    }

    # Timeouts
    timeouts {
        read 5m
        write 5m
    }
}
```

Start Caddy:

```bash
caddy run --config Caddyfile
```

## Database Setup

### Using Docker Compose Database (Recommended)

The included `docker-compose.yml` already configures PostgreSQL. No additional setup needed.

### Using External PostgreSQL

If using an existing PostgreSQL server:

#### 1. Create Database

```sql
-- Connect as postgres user
psql -U postgres

-- Create database and user
CREATE DATABASE medical_records;
CREATE USER medapp WITH ENCRYPTED PASSWORD 'secure-password-here';
GRANT ALL PRIVILEGES ON DATABASE medical_records TO medapp;

-- Grant schema permissions
\c medical_records
GRANT ALL ON SCHEMA public TO medapp;
GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA public TO medapp;
GRANT ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public TO medapp;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON TABLES TO medapp;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON SEQUENCES TO medapp;
```

#### 2. Update docker-compose.yml

Remove the postgres service and update app environment:

```yaml
services:
  medikeep-app:
    image: ghcr.io/afairgiant/medikeep:latest
    environment:
      DB_HOST: your-postgres-host.example.com
      DB_PORT: 5432
      DB_NAME: medical_records
      DB_USER: medapp
      DB_PASSWORD: secure-password-here
      # ... other variables
```

### Database Performance Tuning

For production PostgreSQL, tune these settings in `postgresql.conf`:

```ini
# Connection settings
max_connections = 100
shared_buffers = 256MB
effective_cache_size = 1GB
maintenance_work_mem = 64MB
checkpoint_completion_target = 0.9
wal_buffers = 16MB
default_statistics_target = 100
random_page_cost = 1.1  # For SSD
effective_io_concurrency = 200  # For SSD
work_mem = 4MB
min_wal_size = 1GB
max_wal_size = 4GB
```

Restart PostgreSQL after changes:

```bash
sudo systemctl restart postgresql
```

### Running Migrations Manually

Migrations run automatically on container startup. To run manually:

```bash
# Inside container
docker exec -it medikeep-app python -m alembic -c alembic/alembic.ini upgrade head

# Or from host (if you have the code)
cd /path/to/medikeep
python -m alembic -c alembic/alembic.ini upgrade head
```

### Database Backup (PostgreSQL)

```bash
# Manual backup
docker exec medikeep-db pg_dump -U medapp medical_records > backup.sql

# Restore
docker exec -i medikeep-db psql -U medapp medical_records < backup.sql

# Automated backup (cron)
0 2 * * * docker exec medikeep-db pg_dump -U medapp medical_records | gzip > /backups/db_$(date +\%Y\%m\%d).sql.gz
```

See [Backup & Disaster Recovery](#backup--disaster-recovery) for application-level backups.

## Production Deployment Checklist

Use this checklist before going live:

### Security

- [ ] Changed default admin password (`ADMIN_DEFAULT_PASSWORD`)
- [ ] Set strong `SECRET_KEY` (minimum 32 random characters)
- [ ] Changed database password (`DB_PASSWORD`)
- [ ] Set `DEBUG=false`
- [ ] Enabled HTTPS (`ENABLE_SSL=true`)
- [ ] Configured SSL certificates (not self-signed)
- [ ] Database not exposed externally (removed port `5432` mapping)
- [ ] Reviewed SSO configuration (if enabled)
- [ ] Set up firewall rules
- [ ] Configured fail2ban or similar (optional)

### Data Protection

- [ ] Configured automated backups
- [ ] Tested backup restoration process
- [ ] Set appropriate `BACKUP_RETENTION_DAYS`
- [ ] Configured `TRASH_RETENTION_DAYS` for file recovery
- [ ] Backups stored on separate server/service
- [ ] Documented recovery procedures

### Performance

- [ ] Database on SSD storage
- [ ] Sufficient disk space allocated (100GB+ recommended)
- [ ] Reverse proxy configured with caching
- [ ] Log rotation enabled and tested
- [ ] Database performance tuned
- [ ] Resource limits set (Docker memory/CPU)

### Monitoring

- [ ] Application and security logs reviewed regularly
- [ ] Health check endpoint monitored (`/health`)
- [ ] Disk space monitored (uploads, backups, logs)
- [ ] Database connection verified
- [ ] Log retention policy defined

### Documentation

- [ ] Admin credentials documented securely
- [ ] Backup procedures documented
- [ ] Disaster recovery plan created
- [ ] Environment variables documented
- [ ] SSL certificate renewal process documented
- [ ] Contact information for on-call staff

### Testing

- [ ] Tested user registration flow
- [ ] Tested file uploads (photos, lab results)
- [ ] Tested backup creation and restoration
- [ ] Verified HTTPS redirects
- [ ] Tested under load (optional)
- [ ] Verified log rotation
- [ ] Tested on target browsers

### Compliance (if applicable)

- [ ] HIPAA compliance reviewed (if handling US PHI)
- [ ] GDPR compliance reviewed (if handling EU data)
- [ ] Data retention policies implemented
- [ ] Access logging enabled
- [ ] Encryption at rest configured (if required)
- [ ] Audit trail reviewed

## Monitoring & Logging

### Application Logs

#### Log Locations

All logs are stored in `/app/logs/` (or `LOG_DIR`):

- `app.log` - Application logs (API calls, user activity)
- `security.log` - Security events (failed logins, access attempts)

#### Accessing Logs

```bash
# Docker Compose
docker compose logs -f medikeep-app

# View application logs
docker exec medikeep-app tail -f /app/logs/app.log

# View security logs
docker exec medikeep-app tail -f /app/logs/security.log

# Search logs
docker exec medikeep-app grep "ERROR" /app/logs/app.log
```

### Log Rotation

MediKeep includes automatic log rotation using logrotate (in Docker) or Python rotation.

#### Docker (Automatic)

Logrotate is pre-configured in Docker images:

- Rotates when size exceeds 5MB OR daily (whichever comes first)
- Keeps 30 rotated files
- Compresses old logs
- Configuration: `/etc/logrotate.d/medikeep`

View rotation config:

```bash
docker exec medikeep-app cat /etc/logrotate.d/medikeep
```

Force rotation (testing):

```bash
docker exec medikeep-app logrotate -f /etc/logrotate.d/medikeep
```

#### Manual/Development

Set in `.env`:

```env
LOG_ROTATION_METHOD=python
LOG_ROTATION_SIZE=10M
LOG_ROTATION_TIME=daily
LOG_ROTATION_BACKUP_COUNT=30
LOG_COMPRESSION=true
```

See [LOG_ROTATION.md](../working_docs/Done%20or%20Semi%20Done/LOG_ROTATION.md) for details.

### Health Monitoring

#### Health Check Endpoint

```bash
curl http://localhost:8000/health
```

Response:

```json
{
  "status": "ok",
  "app": "MediKeep",
  "version": "0.71.0"
}
```

This is a liveness check only: it confirms the process is serving requests and
does not check the database.

#### Docker Health Checks

Built into `docker-compose.yml`:

```bash
# Check container health
docker ps
# Look for "healthy" status

# View health check logs
docker inspect medikeep-app | jq '.[0].State.Health'
```

### Basic Health Monitoring Script

```bash
#!/bin/bash
# monitor.sh - Basic health monitoring

check_health() {
    response=$(curl -s -o /dev/null -w "%{http_code}" http://localhost:8000/health)
    if [ "$response" != "200" ]; then
        echo "ALERT: MediKeep health check failed (HTTP $response)"
        # Send alert (email, Slack, PagerDuty, etc.)
    fi
}

check_disk() {
    usage=$(df /var/lib/docker/volumes | tail -1 | awk '{print $5}' | sed 's/%//')
    if [ "$usage" -gt 80 ]; then
        echo "ALERT: Disk usage at ${usage}%"
    fi
}

check_health
check_disk
```

Add to crontab:

```bash
*/5 * * * * /path/to/monitor.sh
```

## Backup & Disaster Recovery

### Application Backup System

MediKeep includes a comprehensive backup system accessible via:

1. **Admin Dashboard** (Web UI)
2. **Backup CLI** (Command-line for automation)

#### Backup Types

- **Database Only** - PostgreSQL dump
- **Files Only** - Uploaded photos, lab results
- **Full Backup** - Database + Files

### Using the Backup CLI

See [README_BACKUP_CLI.md](../../app/scripts/README_BACKUP_CLI.md) for complete documentation.

#### Creating Backups

```bash
# Database backup
docker exec medikeep-app backup_db

# Files backup
docker exec medikeep-app backup_files

# Full system backup (recommended)
docker exec medikeep-app backup_full "Daily automated backup"
```

#### Listing Backups

```bash
# List all backups
docker exec medikeep-app restore list

# List only database backups
docker exec medikeep-app restore list database
```

#### Restoring from Backup

```bash
# 1. Preview restore (ALWAYS do this first)
docker exec medikeep-app restore preview 123

# 2. Review warnings and get confirmation code

# 3. Execute restore with confirmation code
docker exec medikeep-app restore restore 123 123_1430
```

**Important**: The restore process automatically creates a safety backup before restoring, and stops if that backup cannot be opened. A files or full restore replaces the contents of the uploads directory, except the trash directory (`TRASH_DIR`), which backups do not include:

- The restored files are written to a staging folder inside the uploads directory first, so the uploads volume needs free space for them during the restore. A full restore also needs free space in `/app/backups`, on top of the backups already there, for its safety backup ZIP and for the database dump (`database.dump`, or `database.sql` in older backups) it extracts while restoring the database. A corrupt or unreadable backup fails at this step, before the database or any existing file is changed.
- Existing files are only removed once every restored file is written. If moving them into place fails, the error names the `.restore-previous-*` folder inside the uploads directory that still holds them.
- Later restores leave any earlier `.restore-*` folders in place. Backups include `.restore-previous-*` folders but never `.restore-staging-*` folders. Delete them yourself once you have recovered what you need.
- Restoring a backup skips any `.restore-*` folders inside it. If you restore onto a replacement host and need files from a `.restore-previous-*` folder, extract them from the backup ZIP yourself (under `uploads/.restore-previous-*/`). Files in a `.restore-staging-*` folder are in no backup: copy any you need straight from the old uploads volume. Check either copy before deleting the folder or retiring the old volume.
- A files backup, or a full backup whose manifest lists a files component (every full backup MediKeep creates), is a snapshot: if it holds no files, restoring it empties the uploads directory (except the trash). A full backup with no manifest files component and no `uploads/` entries restores only the database and leaves files alone.
- If the error log contains a `restore_incomplete` entry, the restore changed data before failing; restore the safety backup it names to roll back.
- Only one restore runs at a time across the web app and the `restore` command. A second one is refused (HTTP 409 in the API) until the first finishes.

### Automated Backup Schedule

#### Using Cron

```bash
# Add to host crontab
crontab -e
```

```cron
# Daily database backup at 2 AM
0 2 * * * docker exec medikeep-app backup_db "Daily automated backup" >> /var/log/medikeep-backup.log 2>&1

# Weekly full backup on Sunday at 3 AM
0 3 * * 0 docker exec medikeep-app backup_full "Weekly full backup" >> /var/log/medikeep-backup.log 2>&1

# Cleanup old backups monthly (handled by retention policy)
0 4 1 * * docker exec medikeep-app python -c "from app.services.backup_service import BackupService; BackupService().cleanup_old_backups()"
```

### Backup Retention Policy

Configure in `.env`:

```env
# Keep backups for 30 days
BACKUP_RETENTION_DAYS=30

# Always keep at least 5 backups
BACKUP_MIN_COUNT=5

# Warn if more than 50 backups
BACKUP_MAX_COUNT=50
```

### Backup Storage

#### Docker Volumes

Backups are stored in `/app/backups` volume:

```bash
# Backup the backup volume
docker run --rm \
  -v medikeep_app_backups:/data \
  -v $(pwd):/backup \
  alpine tar czf /backup/backups-$(date +%Y%m%d).tar.gz -C /data .
```

#### External Storage

Mount external storage for backups:

```yaml
volumes:
  - /mnt/nas/medikeep-backups:/app/backups
```

Or use cloud storage:

```bash
# Sync to S3
aws s3 sync /var/lib/docker/volumes/medikeep_app_backups/_data s3://my-bucket/medikeep-backups/

# Sync to Azure Blob
azcopy sync /var/lib/docker/volumes/medikeep_app_backups/_data "https://account.blob.core.windows.net/backups"
```

### Disaster Recovery Procedures

#### Complete System Failure

1. **Restore Infrastructure**:

```bash
# Install Docker
curl -fsSL https://get.docker.com | sh

# Create medikeep directory
mkdir -p /opt/medikeep
cd /opt/medikeep
```

2. **Restore Configuration**:

```bash
# Copy docker-compose.yml and .env from backups
# Or recreate from documentation
```

3. **Restore Data Volumes**:

```bash
# Restore backup volume
docker volume create medikeep_app_backups
docker run --rm \
  -v medikeep_app_backups:/data \
  -v $(pwd):/backup \
  alpine tar xzf /backup/backups-20250104.tar.gz -C /data

# Create empty volumes
docker volume create medikeep_postgres_data
docker volume create medikeep_app_uploads
docker volume create medikeep_app_logs
```

4. **Start Services**:

```bash
docker compose up -d
```

5. **Restore from Backup**:

```bash
# List available backups
docker exec medikeep-app restore list

# Preview and restore
docker exec medikeep-app restore preview <backup_id>
docker exec medikeep-app restore restore <backup_id> <confirmation_code>
```

#### Data Corruption

1. **Identify corruption**: Check logs
2. **Stop services**: `docker compose down`
3. **Restore from last known good backup**
4. **Verify data integrity**
5. **Restart services**: `docker compose up -d`

### Testing Backup/Restore

**Test quarterly** to ensure backups work:

```bash
# 1. Create test backup
docker exec medikeep-app backup_full "Disaster recovery test"

# 2. Note the backup ID
BACKUP_ID=$(docker exec medikeep-app restore list | grep "Disaster recovery test" | awk '{print $1}')

# 3. In a TEST environment, restore
docker exec medikeep-app restore preview $BACKUP_ID
# Review and restore
docker exec medikeep-app restore restore $BACKUP_ID <confirmation_code>

# 4. Verify data integrity
# - Check patient records
# - Verify file uploads
# - Test login
```

Document results and update procedures as needed.

## Maintenance

### Updating MediKeep

#### Minor Updates

```bash
# Pull latest image
docker compose pull

# Restart with new image
docker compose up -d

# Verify update
docker compose logs -f medikeep-app
```

Database migrations run automatically.

#### Major Updates

For major version changes:

1. **Read release notes** for breaking changes
2. **Create full backup**:
   ```bash
   docker exec medikeep-app backup_full "Pre-upgrade backup v0.33.1 to v1.0.0"
   ```
3. **Update image tag** in docker-compose.yml (if pinned)
4. **Pull and restart**:
   ```bash
   docker compose pull
   docker compose up -d
   ```
5. **Monitor logs** for migration errors:
   ```bash
   docker compose logs -f medikeep-app
   ```
6. **Test critical functions**:
   - Login
   - Patient record access
   - File uploads
   - Backup creation

### Database Maintenance

#### Vacuum and Analyze

```bash
# Regular maintenance (weekly)
docker exec medikeep-db psql -U medapp -d medical_records -c "VACUUM ANALYZE;"

# Full vacuum (monthly, during low usage)
docker exec medikeep-db psql -U medapp -d medical_records -c "VACUUM FULL ANALYZE;"
```

Add to crontab:

```cron
0 3 * * 0 docker exec medikeep-db psql -U medapp -d medical_records -c "VACUUM ANALYZE;"
```

#### Re-index

```bash
# Reindex database (quarterly)
docker exec medikeep-db psql -U medapp -d medical_records -c "REINDEX DATABASE medical_records;"
```

### Log Cleanup

Logs are automatically rotated. Manual cleanup:

```bash
# Remove old rotated logs (older than 180 days)
docker exec medikeep-app find /app/logs -name "*.gz" -mtime +180 -delete

# Check log disk usage
docker exec medikeep-app du -sh /app/logs
```

### Docker Cleanup

```bash
# Remove unused images
docker image prune -a

# Remove unused volumes (CAUTION)
docker volume prune

# Remove unused networks
docker network prune

# Complete cleanup (excludes volumes)
docker system prune -a
```

### Certificate Renewal

#### Let's Encrypt (with reverse proxy)

Automatic with Caddy. For Nginx/Apache:

```bash
# Test renewal
sudo certbot renew --dry-run

# Add to crontab
0 3 1 * * certbot renew --post-hook "systemctl reload nginx"
```

#### Manual Certificates

Replace certificates in `certs/` directory and restart:

```bash
# Copy new certificates
cp new-cert.crt certs/medikeep.crt
cp new-cert.key certs/medikeep.key

# Restart container
docker compose restart medikeep-app
```

## Troubleshooting

### Lost Admin Access Recovery

If your admin account was demoted, deleted, or you never had one on a fresh install, MediKeep ships with an emergency recovery script that works against the database directly. This does **not** require a working admin session — it runs inside the container with database credentials only.

**One-line recovery for the default `admin` account:**

```bash
docker exec -it <container_name> python app/scripts/create_emergency_admin.py --username admin
```

The script auto-detects whether the target user exists:

- **User exists and is not admin** → promotes them to `role='admin'` **in place, preserving their password, email, and other fields**. The user logs in immediately with their existing credentials.
- **User does not exist** → creates a new admin user. Prompts interactively for a password (or pass `--password` non-interactively). The new user is forced to change their password at first login.
- **User already has admin role** → exits `0` with "nothing to do" (safe no-op, not an error).

**Other scenarios:**

```bash
# Explicitly promote a non-default user when other admins are present
docker exec -it medikeep-app \
  python app/scripts/create_emergency_admin.py --username alice --promote

# Create an additional admin user when admins already exist (non-emergency)
docker exec -it medikeep-app \
  python app/scripts/create_emergency_admin.py --username extra --force
```

**Audit trail:** every successful promotion or creation writes to both `logs/security.log` (event `emergency_admin_promoted` or `emergency_admin_created`) and the `activity_logs` table with `metadata.source='emergency_admin_script'`, so the action shows up in the admin activity log UI after recovery.

**Startup self-check:** MediKeep logs a `WARNING`-level security event on every startup when it detects zero admin users in a non-empty database. The log message includes the exact recovery command. Check `logs/security.log` for event `admin_user_demoted_no_other_admins` or `no_admin_users_detected` if you are unsure whether you are in a recoverable lockout state.

Full documentation of all flags, scenarios, exit codes, and troubleshooting: [`app/scripts/README_EMERGENCY_ADMIN.md`](../../app/scripts/README_EMERGENCY_ADMIN.md).

### Common Deployment Issues

#### Container Won't Start

**Symptoms**: Container exits immediately

**Diagnosis**:

```bash
# Check logs
docker compose logs medikeep-app

# Check container status
docker compose ps
```

**Common Causes**:

1. **Database connection failure**:

   ```bash
   # Check database is running
   docker compose ps postgres

   # Test connection
   docker exec medikeep-db pg_isready -U medapp
   ```

2. **Missing environment variables**:

   ```bash
   # Verify .env file exists
   cat .env

   # Check required variables
   docker compose config
   ```

3. **Port already in use**:

   ```bash
   # Check what's using port 8000
   sudo lsof -i :8000

   # Change APP_PORT in .env
   ```

#### Database Connection Problems

**Error**: `could not connect to server: Connection refused`

**Solutions**:

1. **Check database is healthy**:

   ```bash
   docker compose ps postgres
   docker compose logs postgres
   ```

2. **Verify credentials**:

   ```bash
   # Test connection
   docker exec medikeep-db psql -U medapp -d medical_records -c "SELECT 1;"
   ```

3. **Check network**:

   ```bash
   # Verify containers are on same network
   docker network ls
   docker network inspect medikeep_medikeep-network
   ```

4. **Reset database**:
   ```bash
   docker compose down -v  # WARNING: Deletes all data
   docker compose up -d
   ```

#### SSL/HTTPS Issues

**Error**: `HTTPS enabled but certificates not found`

**Solutions**:

1. **Verify certificate files**:

   ```bash
   # Check files exist
   ls -la certs/

   # Should show: localhost.crt, localhost.key
   ```

2. **Check volume mount**:

   ```bash
   # Verify mount in docker-compose.yml
   docker compose config | grep certs

   # Should show: - ./certs:/app/certs:ro
   ```

3. **Check inside container**:

   ```bash
   docker exec medikeep-app ls -la /app/certs/
   ```

4. **Regenerate certificates**:
   ```bash
   cd certs
   openssl req -x509 -newkey rsa:2048 -keyout localhost.key -out localhost.crt -days 365 -nodes -subj "/CN=localhost"
   docker compose restart medikeep-app
   ```

**Error**: Browser shows "NET::ERR_CERT_AUTHORITY_INVALID"

**Solution**: This is normal for self-signed certificates. Click "Advanced" → "Proceed to localhost". For production, use proper CA-signed certificates.

#### Permission Denied Errors

**Error**: `Permission denied: /app/uploads`

**Solutions**:

1. **Use Docker volumes** (recommended):

   ```yaml
   volumes:
     - app_uploads:/app/uploads # Not ./uploads
   ```

2. **Fix bind mount permissions**:

   ```bash
   # Set ownership
   sudo chown -R 1000:1000 uploads logs backups

   # Or use PUID/PGID
   PUID=1000 PGID=1000 docker compose up -d
   ```

See [BIND_MOUNT_PERMISSIONS.md](../BIND_MOUNT_PERMISSIONS.md) for complete guide.

#### Migration Failures

**Error**: `alembic.util.exc.CommandError: Can't locate revision identified by`

**Solutions**:

1. **Check migration status**:

   ```bash
   docker exec medikeep-app python -m alembic -c alembic/alembic.ini current
   docker exec medikeep-app python -m alembic -c alembic/alembic.ini history
   ```

2. **Force to head** (if database is empty):

   ```bash
   docker exec medikeep-app python -m alembic -c alembic/alembic.ini stamp head
   docker exec medikeep-app python -m alembic -c alembic/alembic.ini upgrade head
   ```

3. **Reset migrations** (WARNING: loses data):
   ```bash
   docker compose down
   docker volume rm medikeep_postgres_data
   docker compose up -d
   ```

### Performance Problems

#### Slow Application Response

**Diagnosis**:

```bash
# Check container resources
docker stats medikeep-app

# Check database performance
docker exec medikeep-db psql -U medapp -d medical_records -c "
SELECT pid, age(clock_timestamp(), query_start), usename, query
FROM pg_stat_activity
WHERE query != '<IDLE>' AND query NOT ILIKE '%pg_stat_activity%'
ORDER BY query_start desc;
"
```

**Solutions**:

1. **Increase container resources**:

   ```yaml
   deploy:
     resources:
       limits:
         cpus: '2'
         memory: 4G
       reservations:
         cpus: '1'
         memory: 2G
   ```

2. **Tune PostgreSQL** (see [Database Performance Tuning](#database-performance-tuning))

3. **Enable caching** with reverse proxy

4. **Check disk I/O**:
   ```bash
   docker exec medikeep-db iostat -x 1
   ```

#### High Memory Usage

**Diagnosis**:

```bash
docker stats medikeep-app
```

**Solutions**:

1. **Reduce workers** (if customized)
2. **Adjust database connections**
3. **Enable log rotation**
4. **Clear old backups**:
   ```bash
   docker exec medikeep-app ls -lh /app/backups
   ```

### Log Analysis

#### Finding Errors

```bash
# Recent errors
docker exec medikeep-app grep -i error /app/logs/app.log | tail -20

# Failed logins
docker exec medikeep-app grep "failed login" /app/logs/security.log

# Database errors
docker compose logs postgres | grep -i error
```

#### Debug Mode

Enable detailed logging temporarily:

```env
# .env
LOG_LEVEL=DEBUG
DEBUG=true
```

Restart:

```bash
docker compose restart medikeep-app
```

**Remember**: Disable debug mode in production after troubleshooting.

### Getting Help

If issues persist:

1. **Check existing issues**: https://github.com/afairgiant/MediKeep/issues
2. **Collect diagnostic information**:

   ```bash
   # System info
   docker version
   docker compose version

   # Container status
   docker compose ps
   docker compose logs > medikeep-logs.txt

   # Configuration (remove secrets!)
   docker compose config
   ```

3. **Create GitHub issue** with:
   - MediKeep version
   - Docker version
   - docker-compose.yml (sanitized)
   - Error logs
   - Steps to reproduce

## Additional Resources

- **Main README**: [README.md](../../README.md)
- **Backup CLI Guide**: [README_BACKUP_CLI.md](../../app/scripts/README_BACKUP_CLI.md)
- **SSO Setup**: [SSO_SETUP_GUIDE.md](../SSO_SETUP_GUIDE.md)
- **SSO Quick Start**: [SSO_QUICK_START.md](../SSO_QUICK_START.md)
- **Bind Mount Permissions**: [BIND_MOUNT_PERMISSIONS.md](../BIND_MOUNT_PERMISSIONS.md)
- **Log Rotation**: [LOG_ROTATION.md](../working_docs/Done%20or%20Semi%20Done/LOG_ROTATION.md)
- **HTTPS Setup**: [README_HTTPS.md](../working_docs/Done%20or%20Semi%20Done/README_HTTPS.md)

---

**Last Updated**: 2026-02-20
**MediKeep Version**: 0.53.0
