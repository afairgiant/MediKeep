# MCP Server Design

MediKeep is adding a [Model Context Protocol](https://modelcontextprotocol.io) (MCP) server so AI agents (Claude Code, Claude Desktop, Cursor, VS Code and similar) can read, and where explicitly allowed change, a user's medical records. It is being built in phases behind a preview flag. This document describes what exists and the rules every phase follows.

**Status:** phase 1. The `/mcp` endpoint, the feature flag and the admin's instance switch exist. Tokens arrive in phase 2, so no request can authenticate yet.

## Goals

- **Secrecy:** health data reaches an agent only within what its user granted.
- **Integrity:** an agent creates, changes or deletes records only within what its user granted.
- **Off by default**, for the deployment, the instance and each user.
- **Agent vs human:** every agent action is attributable to the token that made it.

## Controls

Every MCP request must pass all of these. They are evaluated in this order:

| Control | Set by | Default | When off |
| --- | --- | --- | --- |
| `FEATURE_MCP_ENABLED` | Deployment (env, read at startup) | off | Every MCP route answers 404 to every caller; the UI hides MCP; each startup turns the instance switch off |
| Instance switch | Admin, **Admin → Tools → MCP** | off | `/mcp` answers 404. A pause: takes effect immediately, without a restart |
| Per-user allow | Admin (phase 2) | not allowed | — |
| User's own switch | User (phase 2) | off | — |
| Token and its scopes | User (phase 2) | — | Uniform 401 |

The feature flag is temporary. When MCP is released it is removed, and the instance switch, per-user allow and the user's own switch remain.

### Why the feature flag gates the backend too

Hiding only the UI would leave the API reachable by anyone who knows the paths. With the flag off:

- `/mcp` answers `404 {"detail": "Not Found"}`.
- `/api/v1/admin/mcp` answers 404 **before authentication** (`require_mcp_feature` is its first dependency), so unauthenticated, non-admin and admin callers get the same response. That router is registered on `api_router` rather than inside the admin package, whose router-wide admin check would otherwise run first.
- `GET /api/v1/features` (authenticated) reports `{"mcp": false}`, and the frontend's `useFeatureFlags()` hides the admin page and sidebar item. The flag is read from the server at runtime because the Docker image and Windows EXE are prebuilt.

### Instance switch storage

The switch is stored in `system_settings` under `mcp_enabled`, but deliberately **outside** `PERSISTED_SETTINGS`, so the generic admin settings API (`/api/v1/admin/settings`) never lists or changes it. `app/mcp/instance.py` loads it into `settings.MCP_INSTANCE_ENABLED` at startup, and `PUT /api/v1/admin/mcp/instance` updates the database and the in-memory value together. The app runs a single worker, so the gate's in-memory read is current. With the flag off, startup overwrites a stored "on" with "off" (fail closed).

## Request flow

`/mcp` and `/mcp/` are routed to `McpGateway` (`app/mcp/auth.py`), an ASGI app in front of the MCP SDK:

1. **Configuration:** feature flag and instance switch → `404`.
2. **Host header** must be in `MCP_ALLOWED_HOSTS`, ignoring the port → `421 invalid_host` (protection against DNS rebinding).
3. **Origin**, when present, must be in `CORS_ALLOWED_ORIGINS` → `403 invalid_origin`. Non-browser clients send none.
4. **HTTPS** (see below) → `403 https_required`.
5. **Declared body size** over 1 MB → `413`. Streamed bodies are capped by the SDK's own limit, set to the same 1 MB.
6. **Failed-authentication limit** per client IP, using the login throttle's numbers (`LOGIN_MAX_FAILED_ATTEMPTS_PER_IP` per `LOGIN_FAILED_WINDOW_MINUTES`) → `429` with `Retry-After`.
7. **Bearer token** from the `Authorization` header only; session cookies and `?token=` are never credentials here. Every failure (missing, malformed or invalid token; and from phase 2 revoked, expired, disallowed user and so on) gets the identical `401 {"error": "invalid_token"}` with `WWW-Authenticate: Bearer error="invalid_token"`. The real reason goes only to the security log (`mcp_auth_failed`), never the token itself.
8. **Concurrency cap:** at most 4 MCP requests in flight; a fifth waits up to 10 s, then gets `429 busy`. The app's database code is synchronous and it runs one worker, so an agent must not be able to starve the people using the web UI.
9. The SDK's `StreamableHTTPSessionManager` (stateless, JSON responses) handles the request. The authenticated principal is passed in the ASGI scope (`mcp.principal`), where tool handlers can read it through `ctx.request`.

### HTTPS

MCP requires HTTPS, except:

- a **direct** connection from loopback (a client on the same machine);
- `MCP_ALLOW_INSECURE_HTTP=true`.

A request from a trusted proxy (`TRUSTED_PROXY_IPS`) that carries any forwarding header (`X-Forwarded-For`, `X-Forwarded-Proto`, `X-Real-IP`, `Forwarded`) is judged by `X-Forwarded-Proto`, never by the proxy's own address. A proxy on the same machine connects from loopback, and would otherwise let plain-HTTP traffic from the internet through. `X-Forwarded-Proto` from an untrusted peer is ignored.

Accepted limitation: with the default trust of private ranges, a LAN client can claim `X-Forwarded-Proto: https` over plain HTTP. This only exposes that client's own token, so the check is a guard against misconfiguration, not against a hostile client.

### OAuth discovery

Until MediKeep becomes an OAuth authorization server (a later phase), `/.well-known/oauth-protected-resource*`, `/.well-known/oauth-authorization-server*` and `/.well-known/openid-configuration*` answer JSON 404. MCP clients probe these after a 401, and without the explicit routes the web app's catch-all would return `index.html`.

### Exposure while the flag is off

With `ENABLE_API_DOCS` on, `/api/v1/openapi.json` still lists the `/admin/mcp` routes when the flag is off. That shows the feature exists, but nothing about data. It is left as is: `tests/api/test_unauthenticated_routes.py` walks the OpenAPI paths to prove that every admin route rejects a signed-out caller.

### Logging

Tool arguments and results will carry health data, so they are never logged. The SDK's logger (`mcp`) is pinned at WARNING because its debug output includes whole JSON-RPC messages. MediKeep's request-logging middleware records only method, path, IP and user agent. At startup the app logs one of (event `mcp_feature_configured`): `MCP: feature not available (FEATURE_MCP_ENABLED=False)`, `MCP: feature available (FEATURE_MCP_ENABLED=True): Use admin switch to enable` (instance switch off), or `MCP: feature available (FEATURE_MCP_ENABLED=True)` (instance switch on).

## Phase 1 spike results

- **SDK:** `mcp` 2.3.0 (pinned in `requirements.txt`) installs alongside FastAPI 0.141.1, Starlette 1.6.0, Pydantic 2.13.5, AnyIO 4.15.1 and PyJWT 2.15.1 without conflicts. Its requirements are Starlette ≥0.27, Pydantic ≥2.12 and PyJWT ≥2.10.1. The 2.x line moved the high-level server class; MediKeep uses the low-level `mcp.server.lowlevel.Server` with constructor-registered handlers (`on_list_tools`, `on_call_tool`).
- **Lifespan:** `StreamableHTTPSessionManager.run()` can be entered once per instance, so `mcp_lifespan()` (`app/mcp/server.py`) creates a new manager per app lifespan and only when the flag is on. It is entered from `app/main.py`'s lifespan.
- **Stateless mode** works, and an authenticated `initialize` through the gateway returns `serverInfo` (tested). A tool handler reads the authenticated principal from `ctx.request.scope["mcp.principal"]` (tested with a `tools/list` handler). A contextvar would be unsafe, because the SDK may run handlers in its own task group.
- **Host/Origin:** the SDK's `TransportSecuritySettings` matches hosts exactly (with `host:*` for any port), and a missing Origin passes. The gateway does its own check first, because it must run before authentication and ignore ports. The SDK is given the same lists as a second check.
- **Client attribution:** with protocol version 2026-07-28, each request is self-contained and carries the client's info. For older protocol versions in stateless mode, `clientInfo` arrives only on `initialize`, so phase 2 records it as the token's "last seen client".
- **Kill switch:** live without a restart (see "Instance switch storage").
- **Security advisories:** checked against GitHub's advisory database on 2026-11-30. Every advisory affecting the 2.x line, including CVE-2026-59951 (unbounded StreamableHTTP session accumulation), was fixed in 2.2.0, so the pinned 2.3.0 is clear of them.
- **Windows EXE:** the SDK is imported statically. Its modules are also listed in `medikeep.spec` `hiddenimports`. The SDK reads package metadata only in its CLI, which the server does not import. Not yet verified with a Windows build.

## Threat model

- **Data leaves MediKeep.** Anything a tool returns enters the agent's context and goes to that model provider under its own terms. MediKeep's levers are minimisation: scopes, field allowlists, one patient at a time, no bulk export, and audit.
- **Prompt injection.** Free text in records (notes, OCR'd lab PDFs) is untrusted input to the agent. The server instructions state that record text is data, not instructions. From the write phases: tool annotations so clients prompt the user, no bulk tools, stricter rate limits for writes and deletes, and every write audited.
- **No existence leakage** (from the read phases). Without read access, nothing may reveal whether data exists: denials look like "not found" or an empty list, never "permission denied".
- **Never more than the user's own access** to a patient (from phase 2). View access means Read at most.

## Code map

| Path | Purpose |
| --- | --- |
| `app/mcp/auth.py` | `McpGateway`: gates, transport checks, failed-auth limit, authentication, concurrency cap |
| `app/mcp/transport.py` | Host, Origin and HTTPS checks |
| `app/mcp/server.py` | SDK server, session manager runtime, `mcp_lifespan()` |
| `app/mcp/instance.py` | Instance switch storage and startup sync |
| `app/mcp/dependencies.py` | `require_mcp_feature` for MCP REST routes |
| `app/mcp/routes.py` | Registers `/mcp` and the OAuth discovery stubs |
| `app/api/v1/admin/mcp.py` | Admin API: `GET /api/v1/admin/mcp`, `PUT /api/v1/admin/mcp/instance` |
| `app/api/v1/endpoints/features.py` | `GET /api/v1/features` |
| `frontend/src/hooks/useFeatureFlags.ts` | Feature flags for the UI (all off until loaded, and on failure) |
| `frontend/src/pages/admin/McpAdmin.tsx` | Admin → Tools → MCP |
