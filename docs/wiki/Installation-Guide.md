# Installation Guide

This guide covers how to install and set up MediKeep for personal or family use.

---

## Quick Start (Docker)

The fastest way to get MediKeep running - no need to clone the repository.

### 1. Create a project folder

```bash
mkdir medikeep
cd medikeep
```

### 2. Create docker-compose.yml

Create a file named `docker-compose.yml` with this content:

```yaml
services:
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
    healthcheck:
      test:
        [
          'CMD-SHELL',
          'pg_isready -U ${DB_USER:-medapp} -d ${DB_NAME:-medical_records}',
        ]
      interval: 60s
      timeout: 10s
      retries: 3
      start_period: 30s
    restart: unless-stopped
    networks:
      - medikeep-network

  medikeep-app:
    image: ghcr.io/afairgiant/medikeep:latest
    container_name: medikeep-app
    ports:
      - ${APP_PORT:-8005}:8000
    environment:
      DB_HOST: postgres
      DB_PORT: 5432
      DB_NAME: ${DB_NAME:-medical_records}
      DB_USER: ${DB_USER:-medapp}
      DB_PASSWORD: ${DB_PASSWORD}
      SECRET_KEY: ${SECRET_KEY:?Set SECRET_KEY in .env for persistent JWTs}
      DEBUG: ${DEBUG:-false}
      ENABLE_API_DOCS: ${ENABLE_API_DOCS:-false}
      LOG_LEVEL: ${LOG_LEVEL:-INFO}
      TZ: ${TZ:-UTC}
    volumes:
      - app_uploads:/app/uploads
      - app_logs:/app/logs
      - app_backups:/app/backups
    depends_on:
      postgres:
        condition: service_healthy
    restart: unless-stopped
    networks:
      - medikeep-network

volumes:
  postgres_data:
  app_uploads:
  app_logs:
  app_backups:

networks:
  medikeep-network:
    driver: bridge
```

### 3. Create .env file

Create a file named `.env` with your configuration:

```bash
# Database
DB_NAME=medical_records
DB_USER=medapp
DB_PASSWORD=choose-a-secure-password

# Application
APP_PORT=8005
SECRET_KEY=generate-a-random-secret-key
LOG_LEVEL=INFO
TZ=America/New_York
```

> **Tip:** Generate a secure secret key with: `openssl rand -hex 32`

### 4. Start MediKeep

```bash
docker compose up -d
```

### 5. Access MediKeep

Open **http://localhost:8005** in your browser.

Default credentials: `admin` / `admin123`

> **Important:** Change the default password immediately after first login!

---

## Kubernetes with Helm (Community)

For Kubernetes users, [HelmForge](https://helmforge.dev) publishes a community-maintained MediKeep Helm chart. This is not the primary deployment path maintained by the MediKeep project, but it provides a Kubernetes-native option with PostgreSQL, persistent uploads and backups, service exposure, probes, security contexts, and other production-oriented defaults.

Before installing, make sure you have a working Kubernetes cluster, `kubectl` configured for that cluster, and Helm 3 installed.

### 1. Add the HelmForge repository

```bash
helm repo add helmforge https://repo.helmforge.dev
helm repo update
```

### 2. Install MediKeep

```bash
helm install medikeep helmforge/medikeep \
  --namespace medikeep \
  --create-namespace
```

### 3. Access MediKeep locally

```bash
kubectl -n medikeep port-forward svc/medikeep 8000:8000
```

Open **http://localhost:8000** in your browser.

On fresh installations, MediKeep creates the default `admin` user. Set a secure initial admin password through Helm values or change the default password immediately after first login.

For production values, existing Secrets, external PostgreSQL, Ingress, Gateway API, and persistence examples, see the [HelmForge MediKeep chart documentation](https://helmforge.dev/docs/charts/medikeep) and [chart source](https://github.com/helmforgedev/charts/tree/main/charts/medikeep).

If you run into chart-specific Kubernetes or Helm issues, please report them to the [HelmForge charts repository](https://github.com/helmforgedev/charts/issues).

---

## System Requirements

### Minimum

| Resource | Requirement           |
| -------- | --------------------- |
| CPU      | 2 cores               |
| RAM      | 2 GB                  |
| Disk     | 20 GB                 |
| Docker   | 24.0+ with Compose v2 |

### Recommended

| Resource | Requirement |
| -------- | ----------- |
| CPU      | 4 cores     |
| RAM      | 4 GB        |
| Disk     | 50 GB SSD   |

---

## Configuration Options

### Essential Settings

| Variable      | Description                         | Required |
| ------------- | ----------------------------------- | -------- |
| `DB_PASSWORD` | Database password                   | Yes      |
| `SECRET_KEY`  | JWT signing key (use random string). Auto-generates ephemeral key if not set; required for persistent JWTs. | Recommended |

### Optional Settings

| Variable          | Description                                          | Default               |
| ----------------- | ---------------------------------------------------- | --------------------- |
| `APP_PORT`        | Port to access MediKeep                              | 8005                  |
| `DB_NAME`         | Database name                                        | medical_records       |
| `DB_USER`         | Database user                                        | medapp                |
| `LOG_LEVEL`       | Logging level                                        | INFO                  |
| `TZ`              | Timezone                                             | UTC                   |
| `DEBUG`           | Enable debug mode                                    | false                 |
| `ENABLE_API_DOCS` | Expose OpenAPI/Swagger docs                          | false                 |
| `CORS_ALLOWED_ORIGINS` | Comma-separated list of allowed CORS origins    | http://localhost:3000 |

### Docker Secrets (Optional)

You can pass sensitive values via mounted files instead of plain environment variables. Set `VAR_FILE=/run/secrets/filename` for any of: `DB_USER`, `DB_PASSWORD`, `DATABASE_URL`, `SECRET_KEY`, `ADMIN_DEFAULT_PASSWORD`, `SSO_CLIENT_ID`, `SSO_CLIENT_SECRET`, `PAPERLESS_SALT`, `NOTIFICATION_ENCRYPTION_SALT`.

See [Deployment Guide](Deployment-Guide#docker-secrets-_file-pattern) for full details and examples.

### SSO Configuration (Optional)

To enable SSO login, add these to your `.env`:

```bash
SSO_ENABLED=true
SSO_PROVIDER_TYPE=github  # google, github, oidc, authentik, authelia, keycloak
SSO_CLIENT_ID=your-client-id
SSO_CLIENT_SECRET=your-client-secret
SSO_REDIRECT_URI=http://localhost:8005/auth/sso/callback

# Optional: make SSO the only way in. Both default to false and both require
# SSO_ENABLED=true (the app refuses to start otherwise). /login?local=1 skips the
# automatic redirect but does NOT re-enable password login.
SSO_ONLY_MODE=false
SSO_AUTO_REDIRECT=false
```

See [SSO Quick Start](SSO-Quick-Start) for detailed setup.

---

## Post-Installation

### 1. Change Default Password

Immediately after first login:

1. Go to **Settings**
2. Find the **Security** section
3. Click **Change Password**

### 2. Create Patient Profiles

1. Go to **Patients** in the sidebar
2. Click **Add Patient**
3. Add yourself and any family members

### 3. Set Up Backups

MediKeep includes built-in backup functionality. You can also manually backup:

```bash
# Database backup
docker compose exec postgres pg_dump -U medapp medical_records > backup.sql
```

---

## Updating MediKeep

```bash
# Pull the latest image
docker compose pull

# Restart with the new version
docker compose up -d
```

### Upgrading from 0.76.1 or earlier: times are now stored in UTC

Earlier versions stored many date-times as local time in the PostgreSQL server's time zone. The
upgrade converts them to UTC when MediKeep starts. The database bundled with the Docker setup
uses UTC unless you changed it, so on that setup nothing needs converting for this reason.
`TZ` matters on every setup, as described below.

Before you upgrade:

- **Make a backup.**
- **Do not change the database server's time zone first.** The conversion reads it to know what
  the stored values mean. To check it: `docker compose exec postgres psql -U medapp medical_records -c "SHOW timezone"`.
- **Check `TZ`.** Whatever the database's time zone, two kinds of rows are converted using `TZ`:
  - Dexcom readings already imported. CSV files carry no time zone, so set `TZ` to where the
    device's clock is.
  - Blood donation readings, which were saved at noon UTC and move to noon in `TZ`.

  The Docker setup sets `TZ` to America/New_York unless you change it, so there both are read
  as New York time. If `TZ` is not set at all it is UTC, and neither is changed.

Afterwards:

- If you restore a backup made before the upgrade, restart MediKeep so it is converted, and
  restore it onto a database server with the same time zone as the one that made it.

What the conversion cannot recover:

- Times entered during the repeated hour when daylight saving time ends can be off by one hour.
- It assumes the server's time zone has not changed since the values were stored.
- A Dexcom reading whose time was changed after import is converted like the other imported
  readings, because nothing records that it was changed.
- A blood donation reading that an earlier upgrade created and that was edited afterwards can have
  its creation time (`created_at`) shifted by the database server's offset from UTC. Nothing is
  shifted on a UTC server, and the time of the reading itself is right.
- SQLite installations are not converted. Dexcom readings imported there earlier keep their
  device time, so importing the same file again can add them a second time.

---

## Troubleshooting

### Container won't start

Check logs:

```bash
docker compose logs medikeep-app
docker compose logs postgres
```

### Database connection error

1. Make sure PostgreSQL is healthy:
   ```bash
   docker compose ps
   ```
2. Verify `DB_PASSWORD` in `.env` matches what PostgreSQL was initialized with

### Port already in use

Change `APP_PORT` in your `.env`:

```bash
APP_PORT=8006
```

### Reset everything and start fresh

```bash
# Stop and remove containers and volumes
docker compose down -v

# Start fresh
docker compose up -d
```

> **Warning:** This deletes all data!

---

## Advanced: Development Setup

If you want to contribute to MediKeep or run from source, see the [Developer Guide](Developer-Guide) and [Quick Start Guide](Quick-Start-Guide).

---

## Next Steps

- [User Guide](User-Guide) - Learn how to use MediKeep
- [Deployment Guide](Deployment-Guide) - Production deployment with HTTPS
- [FAQ](FAQ) - Common questions
