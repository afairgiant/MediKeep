# MCP Server Design

MediKeep is adding a [Model Context Protocol](https://modelcontextprotocol.io) (MCP) server so AI agents (Claude Code, Claude Desktop, Cursor, VS Code and similar) can read, and where explicitly allowed change, a user's medical records. It is being built in phases behind a preview flag. This document describes what exists and the rules every phase follows.

**Status:** phase 6.
- **Phase 1:** the `/mcp` endpoint, the feature flag and the admin's instance switch.
- **Phase 2:**
  - per-user access (the admin's allow, the user's switch and access matrix);
  - personal API tokens;
  - every revocation path;
  - the first two tools, `get_my_access` and `list_patients`.
- **Phase 3:** the user's side in the UI, **Settings → AI access (MCP)** (see "User interface"), and the user guide `docs/wiki/MCP-Integration.md`.
- **Phase 4:** a slimmer User Management table and a tabbed per-user dialog.
- **Phase 5:** the admin's per-user controls in the UI: the user list and bulk actions on the admin MCP page, and a section in the dialog's Security tab.
- **Phase 6:** agent activity in the admin Audit Log (see "Audit").
- Only `patient: read` is implemented so far.

## Goals

- **Secrecy:** health data reaches an agent only within what its user granted.
- **Integrity:** an agent creates, changes or deletes records only within what its user granted.
- **Off by default**, for the deployment, the instance and each user.
- **Agent vs human:** every agent action is attributable to the token that made it.

## Controls

Every MCP request must pass all of these. They are evaluated in this order:

| Control | Set by | Default | When off |
| --- | --- | --- | --- |
| `FEATURE_MCP_ENABLED` | Deployment (env, read at startup) | off | Every MCP route answers 404 to every caller; the UI hides MCP; each startup resets all MCP access (see "Resetting all access") |
| Instance switch | Admin, **Admin → Tools → AI access (MCP)** | off | `/mcp` answers 404. A pause: takes effect immediately, without a restart; tokens and settings are kept |
| Admin allows the user | Admin, `/api/v1/admin/mcp/users` | not allowed | The user cannot turn MCP on; disallowing revokes their tokens and turns their switch off |
| User's own switch | User, `/api/v1/users/me/mcp/enabled` | off | Every token of the user gets the uniform 401 |
| Token | User, `/api/v1/users/me/mcp/tokens` | none | Uniform 401 |

The feature flag is temporary. When MCP is released it is removed, and the instance switch, the admin's allow and the user's own switch remain.

### Why the feature flag gates the backend too

Hiding only the UI would leave the API reachable by anyone who knows the paths. With the flag off:

- `/mcp` answers `404 {"detail": "Not Found"}`.
- `/api/v1/admin/mcp*` and `/api/v1/users/me/mcp*` answer 404 **before authentication** (`require_mcp_feature` is the routers' first dependency), so unauthenticated, signed-in and admin callers get the same response.
  - The admin router is registered on `api_router` rather than inside the admin package, whose router-wide admin check would otherwise run first.
  - The user router is registered before `users.router`.
- `GET /api/v1/features` (authenticated) reports `{"mcp": false}`, and the frontend's `useFeatureFlags()` hides the admin page and sidebar item. The flag is read from the server at runtime because the Docker image and Windows EXE are prebuilt.
- The three MCP notification events are left out of Settings → Notifications.

### Instance switch storage

- The switch is stored in `system_settings` under `mcp_enabled`, but deliberately **outside** `PERSISTED_SETTINGS`, so the generic admin settings API (`/api/v1/admin/settings`) never lists or changes it.
- `app/mcp/instance.py` loads it into `settings.MCP_INSTANCE_ENABLED` at startup.
- `PUT /api/v1/admin/mcp/instance` updates the database and the in-memory value together. The app runs a single worker, so the gate's in-memory read is current.

The longest token lifetime is stored the same way, under `mcp_token_max_days` (see "Tokens").

## Access model

### Per-user access (`mcp_user_access`)

One row per user who has ever been touched by MCP; a user without a row has the defaults (not allowed, switched off, all-None matrix). The row is created on first change, safely when two requests race (savepoint plus unique `user_id`).

- `allowed`, with `allowed_changed_by` and `allowed_changed_at`: the admin's decision. "Allow all" covers the users that exist at that moment; new users always start not allowed.
- `enabled`: the user's switch. It can be turned on only while the user is allowed and the instance is on. Off blocks every token at once.
- `scopes`: the **access matrix**, `{category: level}`. It is the ceiling for every token of the user.
- `notice`, `notice_at`: why access was last taken away without the user doing it (`admin_disallowed`, `admin_revoked`, `feature_disabled`, `restore`), shown as a banner on Settings → AI access (MCP). Cleared when the user turns MCP on or creates a token.

### Scopes (`app/mcp/scopes.py`)

- **Levels:** `none < read < write < delete`. A higher level implies the lower ones.
- **Read-only categories:** `patient`, `documents` and `directory` never go above read.
- **What is offered:** `IMPLEMENTED_LEVELS` caps every category at what its tools implement. Phase 2 implements `patient: read` only.
  - `parse_scopes` refuses anything above the cap.
  - `load_scopes` cuts stored values back to it, so it fails closed if code is rolled back.
- **Effective scopes** are the token's scopes intersected with the user's current matrix, computed on every request. Narrowing the matrix narrows every token at once. Widening it never widens a token, because a token's scopes are a snapshot taken at creation.
- **Never more than the user's own access:** a token reaches only patients the user **owns** (`owner_user_id`, checked directly, not with `can_access_patient`, which also admits shares).
  - The check is repeated on every request and in every tool's query.
  - A patient the user no longer owns disappears from the token. A token left with none gets the uniform 401.
  - The view/edit cap for shared patients will be needed only if shared patients are ever opened to MCP (deferred).

### Tokens (`mcp_tokens`, `mcp_token_patients`)

- **Format:** `mkp_` plus `secrets.token_urlsafe(32)`. Only its SHA-256 is stored (unique index), which is enough for a high-entropy secret.
  - It is shown once, in a response marked `Cache-Control: no-store`.
  - The first six characters of the random part are kept as `token_prefix` for display.
- **Expiry:** required. Default 1 day, at most the admin's **longest lifetime**. At most 20 active tokens per user.
- **Longest lifetime** (decided in phase-3 testing):
  - Set by an admin on Admin → Tools → AI access (MCP), from 1 to 9,125 days (25 years); it starts at 365. It replaced the `MCP_TOKEN_MAX_DAYS` environment variable.
  - Stored in `system_settings` under `mcp_token_max_days`, outside `PERSISTED_SETTINGS`, and read into `settings.MCP_TOKEN_MAX_DAYS` at startup and after a restore. An unreadable or out-of-range value means 365.
  - It also applies to existing tokens: a token ends at `min(expires_at, created_at + limit)` (`effective_expiry`). While it has not expired, changing the limit moves that date, never past its own expiry.
  - **Expiry is final.** When the limit changes, every token that the old or new limit has ended gets that end written into `expires_at` (`revocation.make_expiry_final`), so raising the limit never revives it. A token expired by the limit is like any other expired token: uniform 401, not counted toward the 20, not listed.
  - Long lifetimes mean a leaked token stays usable until revoked; the revocation triggers above all still apply. "Never expires" was considered and not added.
- **Scopes:** they default to the whole matrix and may be narrower, never wider. A token must grant something.
- **Patients:** owned patients only.
  - A missing patient and another user's patient give the same error, so the API does not reveal which ids exist.
  - More than one patient requires `patient: read`, so the agent can tell them apart.
- **Names:** at most 100 characters, without control characters. The client name an agent reports is cleaned the same way.
- **Use:** `last_used_at` and `last_used_ip` are written at most once a minute per address. `last_client_name` is self-reported, so it is shown but never trusted.
- **Re-authentication** before creating a token or widening the matrix:
  - **Accounts with a password** (outside `SSO_ONLY_MODE`): the current password, plus a code when two-factor is on. Wrong values count toward the two-factor settings limit and are logged (`two_factor_reauth_failed`).
  - **Accounts without one, or under `SSO_ONLY_MODE`:** a sign-in within the last 10 minutes.
    - This is measured by the session's `auth_time` claim, which only `complete_login` sets.
    - The phase-2 spike found that `iat` cannot serve: `reissue_session` (after revoke-others, a password change or turning two-factor off) mints a fresh `iat` without any sign-in.
    - `get_current_user` keeps the session's claims on `request.state.session_claims`.

### Revocation

Revoking sets `revoked_at` and `revoked_reason`. Rows are kept for the audit trail and purged 90 days after the token ended (see "Retention").

| Trigger | Tokens revoked | `revoked_reason` |
| --- | --- | --- |
| The user revokes one | that one | `user_revoked` |
| "Sign out other devices" (`/users/me/sessions/revoke-others`) | all of the user's | `sessions_revoked` |
| Change password with `revokeMcpTokens` (default true) | all of the user's | `password_changed` |
| Admin disallows the user, revokes their tokens, or revokes one | all, or the one | `admin_revoked` |
| Account deactivated (any path through `CRUDUser.update`) | all of the user's | `user_deactivated` |
| Admin resets the password | all of the user's | `admin_password_reset` |
| Admin resets two-factor, unless `revoke_mcp_tokens=false` | all of the user's | `two_factor_reset` |
| A token's last patient is deleted (`PatientManagementService.delete_patient`) | that token | `patient_deleted` |
| Startup with the flag off | everyone's | `feature_disabled` |
| A database or full backup restore | everyone's | `restore` |

Deactivated, password-reset and two-factor-reset accounts are refused by the token gates anyway. The revocation makes sure reactivating the account or setting the new password does not bring the tokens back. A patient deleted outside the hook (e.g. the admin model editor) still leaves a token without patients, which is refused. Tokens are deliberately not tied to `session_version`, which would revoke them on every password change and override the user's choice.

The revocation primitives live in `app/mcp/revocation.py`, which imports nothing but models, so `CRUDUser` can use them without an import cycle.

### Resetting all access

`app/mcp/lifecycle.py` revokes every token, turns the instance switch off and puts every user's access back to the defaults (not allowed, off, all-None matrix). It runs:

- **at startup with `FEATURE_MCP_ENABLED` off** (`sync_at_startup`). The flag is read only at startup, so a restart is the only point where it can go from on to off. It is idempotent: a second run changes nothing, and a token already revoked keeps its original reason.
- **after a database or full restore**, whatever the flag (`RestoreService._reset_mcp_access`). A restored database could otherwise bring back revoked tokens or a switched-on instance. The running process is switched off first. If the reset fails (a dump made before the MCP tables existed, say), MCP stays off and the restore still succeeds.

Users who had MCP on or held an active token get one `mcp_access_reset` notification, published in the background once the reset has committed. Notifications reach only users who enabled that event for a channel; preferences default to off.

## User interface

**Settings → AI access (MCP)** (`frontend/src/components/settings/mcp/`), shown only while the feature flag is on; `/settings?tab=mcp` falls back to General otherwise.

- **Status:** the user's switch (turning on is disabled while the instance is off or the user is not allowed; turning off always works), explanations, and the notice banner.
- **Access matrix:** one row per record type, grouped, with only the catalog's levels; types with none offered say "Not available yet". While MCP is unavailable to the user, levels can only be lowered. Saving re-authenticates only when the change widens access, and warns first if a multi-patient token would lose `patient: read`.
- **Tokens:** a compact list (no wide table) with what each token can do **now** (its scopes within the matrix), its patients, expiry and last use, and a revoke button.
- **Wizard:** name and expiry, patients, optional narrowing, re-authentication, then the secret, once.
  - **No connection instructions in the app** (decided in phase-3 testing). An example for one client favours it over the others, a menu of examples would go stale as clients change their configuration, and generic details were judged unhelpful too. The user guide gives the facts any client needs (address, transport, header), without client-specific examples.
- **HTTP warning:** shown when the page is on plain HTTP and not on this machine.
- **SSO re-authentication:** accounts without a password are asked to sign in again only when the server refuses (`reauth_required`). The unfinished change is kept in `sessionStorage` (per user, 15 minutes, never a password or secret), the user signs in through the provider, and returns to Settings → AI access (MCP) with the wizard at its confirm step. The SSO callback route normally sends signed-in users away; `SSOCallbackRoute` lets one through only when the callback's `state` is the one this tab started, so a callback link made by someone else still cannot change who a signed-in user is. This round trip is covered by unit tests but has not been run against a real identity provider. A sign-in with a live provider session may not prompt for credentials, so it proves control of the browser's provider session, not that the person is at the keyboard.
- **Change password:** an "Also revoke MCP tokens" checkbox, ticked by default (`revokeMcpTokens`).

**Admin** (shown only while the feature flag is on):

- **The AI access (MCP) page** lists users (50 to a page) with one status each, searchable (debounced, since every list request is a security-log event) and filterable. Bulk actions apply to ticked rows, and the selection is dropped whenever the page, search or filter changes. "All users" actions send `{"all": true}` and are always confirmed, allowing included.
- **The per-user dialog** (`UserDetailsDialog`) opens from the page on its Security tab, by the same `?user=&tab=` address User Management uses (`useUserDialogAddress`), so Back closes it. `McpSection` loads `GET /admin/mcp/users/{id}` itself and reloads after any action in the dialog.
- **Other confirmations** (deactivate, reset password) say tokens will be revoked; the two-factor reset offers `revoke_mcp_tokens`, ticked.

MCP response timestamps carry a UTC offset, because browsers read a timestamp without one as local time. In development, Vite proxies `/mcp` to the backend, so clients use the same address as the app, as in a real install.

## Request flow

`/mcp` and `/mcp/` are routed to `McpGateway` (`app/mcp/auth.py`), an ASGI app in front of the MCP SDK:

1. **Configuration:** feature flag and instance switch → `404`.
2. **Host header** must be in `MCP_ALLOWED_HOSTS`, ignoring the port → `421 invalid_host` (protection against DNS rebinding).
3. **Origin**, when present, must be in `CORS_ALLOWED_ORIGINS` → `403 invalid_origin`. Non-browser clients send none.
4. **HTTPS** (see below) → `403 https_required`.
5. **Declared body size** over 1 MB → `413`. Streamed bodies are capped by the SDK's own limit, set to the same 1 MB.
6. **Failed-authentication limit** per client IP, using the login throttle's numbers (`LOGIN_MAX_FAILED_ATTEMPTS_PER_IP` per `LOGIN_FAILED_WINDOW_MINUTES`) → `429` with `Retry-After`.
7. **Bearer token** from the `Authorization` header only; session cookies and `?token=` are never credentials here. `mcp_token_service.authenticate` runs in a worker thread on its own session and checks, in order:
   - the format;
   - the hash lookup;
   - revoked, then expired;
   - the user is active and has no pending password change;
   - the user is allowed and has MCP on;
   - at least one of the token's patients is still owned.

   Every refusal gets the identical `401 {"error": "invalid_token"}` with `WWW-Authenticate: Bearer error="invalid_token"`. The real reason goes only to the security log (`mcp_auth_failed`, with the user id when the token was known), never the token itself. A database failure answers `503` and does not count as a failed attempt.
8. **Per-token limit:** 120 requests a minute → `429` with `Retry-After`.
9. **Concurrency cap:** at most 4 MCP requests in flight; a fifth waits up to 10 s, then gets `429 busy`. The app's database code is synchronous and it runs one worker, so an agent must not be able to starve the people using the web UI.
10. The SDK's `StreamableHTTPSessionManager` (stateless, JSON responses) handles the request. The authenticated `McpPrincipal` (user, token, effective scopes, owned patient ids) is passed in the ASGI scope (`mcp.principal`), where tool handlers read it through `ctx.request`.

An MCP token is not a session: `/api/v1` routes decode only session JWTs, so an `mkp_` token gets their ordinary 401.

### HTTPS

MCP requires HTTPS, except:

- a **direct** connection from loopback (a client on the same machine);
- `MCP_ALLOW_INSECURE_HTTP=true`.

A request from a trusted proxy (`TRUSTED_PROXY_IPS`) that carries any forwarding header (`X-Forwarded-For`, `X-Forwarded-Proto`, `X-Real-IP`, `Forwarded`) is judged by `X-Forwarded-Proto`, never by the proxy's own address. A proxy on the same machine connects from loopback, and would otherwise let plain-HTTP traffic from the internet through. `X-Forwarded-Proto` from an untrusted peer is ignored.

Accepted limitation: with the default trust of private ranges, a LAN client can claim `X-Forwarded-Proto: https` over plain HTTP. This only exposes that client's own token, so the check is a guard against misconfiguration, not against a hostile client.

### OAuth discovery

Until MediKeep becomes an OAuth authorization server (a later phase), `/.well-known/oauth-protected-resource*`, `/.well-known/oauth-authorization-server*` and `/.well-known/openid-configuration*` answer JSON 404. MCP clients probe these after a 401, and without the explicit routes the web app's catch-all would return `index.html`.

## Tools

`app/mcp/tools.py`. Each tool runs with the request's principal, in a worker thread with its own session. Outputs contain allowed fields only; a field the token may not see is left out, never set to null.

| Tool | Returns |
| --- | --- |
| `get_my_access` | The token's name and expiry and its effective access per category. With `patient: read`, also the patients it can reach |
| `list_patients` | The token's owned patients: opaque id, first and last name, birth date. Empty without `patient: read` |

- Both are marked `readOnlyHint`, take no arguments and refuse any (JSON-RPC `-32602`, as for an unknown tool).
- An unexpected failure returns a tool error, "Something went wrong (reference …)". The server log gets the reference and the exception type only, because a database error's text can quote record values.

### Opaque ids (`app/mcp/ids.py`)

- Database ids are sequential, so an agent that saw two of them could tell how many records were created in between. MCP never shows them.
- An id is `<prefix>_<base64url>` (`pat_…` for patients). The second part is deterministic AES-SIV encryption of `category:id` under a key derived per token: HKDF from `SECRET_KEY`, with the `MCP_IDS_SALT` setting as salt.
- Ids are stable for one token, differ between tokens and reveal no order or count. A forged id, or one from another token, fails to decrypt.
- If `SECRET_KEY` is ephemeral, ids change on restart and agents must list again.

### Audit (`app/mcp/audit.py`)

Every tool call writes a `viewed` activity entry in the same session as the tool's work; if the entry cannot be written the call fails, so no read goes unaudited.

- **Columns:** `actor_type = "mcp"` and `mcp_token_id`. Both are new on `activity_logs`; null means a person.
- **Snapshot:** the token's name, prefix and the client's name are also copied into the entry's metadata. Token rows are purged 90 days after they end, and the foreign key is then cleared (`SET NULL`), so the copy keeps the attribution for as long as the activity log keeps the entry.
- **No record contents:** entries never hold patient names or any other record contents.
- **Key names** live in `AgentMetadata` (`app/models/activity_log.py`), used by every writer and reader of these entries.
- **Client name:** self-reported, so it is cleaned (`clean_name`: no control characters, at most 100 characters) before it is copied into an entry, as it is for the token's own record. Administrators read it in the Audit Log.

**In the admin Audit Log** (`app/api/v1/admin/activity_log.py`, `frontend/src/pages/admin/AuditLog.jsx`):
- Entries carry `actor_type`, `agent_token_name` and `agent_client`, read from the snapshot by `ActivityLog` properties that answer only when `actor_type` is `mcp`. The token table is not joined, because its rows are purged. A person's entry cannot pose as an agent's by carrying the keys in its metadata.
- `actor_type=mcp` filters the list and the CSV export (any other value is `422`). The export has a final `Via` column.
- The **Device** column says "MCP client" for an agent's entry, whatever user agent it sent (even none, or a browser-like one), with the raw user agent on hover when there is one. The CSV export's `User Agent` column stays raw.
- The page shows "via MCP: token (client)" under the username, with no extra column, clamped to two lines with the full text on hover. The **Who acted** filter and the Security tab's link (`/admin/audit-log?user=<id>&actor=mcp`) belong to the feature and are hidden with the flag off; past attribution is shown whatever the flag says, because it is history.
- The page waits for the feature flags before its first load, so a filtered link never shows unfiltered entries first. Values in the address that are not understood are ignored.
- **Dashboards:** both "Recent activity" lists (the admin's, and the user's own at `/patients/recent-activity/`) show the same line, through the shared `AgentLabel`. The user's list also holds other users' entries on a patient they share, so it gives the token and client names only on the viewer's own entries; for anyone else's it says only that an agent acted. A token's name is private to its owner and to administrators.

Changes to MCP access (by the user or an admin) are recorded with `record_account_change`, as other account changes are: an activity entry on the user, with the admin as actor when it was an admin, plus a security log entry.

### Client attribution

With protocol 2026-07-28 each request carries the client's info, and `last_client_name` is updated from it. For older protocol versions in stateless mode, `clientInfo` arrives only on `initialize`, which the SDK answers itself, so the name is not recorded for those clients.

## Notifications

| Event | Sent when |
| --- | --- |
| `mcp_token_created` | A token is created |
| `mcp_access_revoked_by_admin` | An admin disallows the user or revokes their tokens |
| `mcp_access_reset` | The flag-off startup or a restore reset all access |

## Retention

`run_data_retention` deletes tokens revoked or expired more than 90 days ago. Their patients go with them (foreign-key cascade), and activity entries keep the token's name in their metadata. The MCP tables are not in the admin model editor, because they hold token hashes and scopes.

**Agent entries have no retention of their own.** They follow `ACTIVITY_LOG_RETENTION_DAYS` (default `0`, keep everything), like every other entry. A separate setting would be a second thing to explain for little gain. If an installation sets a retention, a value of at least 90 days keeps an agent's activity for as long as its token is still listed. A shorter value also removes the record of what agents did, which matters for investigating a misbehaving agent.

### Exposure while the flag is off

With `ENABLE_API_DOCS` on, `/api/v1/openapi.json` still lists the MCP routes when the flag is off. That shows the feature exists, but nothing about data. It is left as is: `tests/api/test_unauthenticated_routes.py` walks the OpenAPI paths to prove that every admin route rejects a signed-out caller.

### Logging

Tool arguments and results carry health data, so they are never logged.

- **SDK logger:** pinned at WARNING, because its debug output includes whole JSON-RPC messages.
- **Request logging:** MediKeep's middleware records only method, path, IP and user agent.
- **Startup message** (event `mcp_feature_configured`), one of:
  - `MCP: feature not available (FEATURE_MCP_ENABLED=False)`
  - `MCP: feature available (FEATURE_MCP_ENABLED=True): Use admin switch to enable` (instance switch off)
  - `MCP: feature available (FEATURE_MCP_ENABLED=True)` (instance switch on)

## Phase 1 spike results

- **SDK:** `mcp` 2.3.0 (pinned in `requirements.txt`) installs alongside FastAPI 0.141.1, Starlette 1.6.0, Pydantic 2.13.5, AnyIO 4.15.1 and PyJWT 2.15.1 without conflicts.
  - Its requirements are Starlette ≥0.27, Pydantic ≥2.12 and PyJWT ≥2.10.1.
  - The 2.x line moved the high-level server class. MediKeep uses the low-level `mcp.server.lowlevel.Server` with constructor-registered handlers (`on_list_tools`, `on_call_tool`).
- **Lifespan:** `StreamableHTTPSessionManager.run()` can be entered once per instance, so `mcp_lifespan()` (`app/mcp/server.py`) creates a new manager per app lifespan and only when the flag is on. It is entered from `app/main.py`'s lifespan.
- **Stateless mode** works.
  - A tool handler reads the authenticated principal from `ctx.request.scope["mcp.principal"]`.
  - A contextvar would be unsafe, because the SDK may run handlers in its own task group.
- **Host/Origin:** the SDK's `TransportSecuritySettings` matches hosts exactly (with `host:*` for any port), and a missing Origin passes.
  - The gateway does its own check first, because it must run before authentication and ignore ports.
  - The SDK is given the same lists as a second check.
- **Kill switch:** live without a restart (see "Instance switch storage").
- **Security advisories:** checked against GitHub's advisory database on 2026-11-30. Every advisory affecting the 2.x line, including CVE-2026-59951 (unbounded StreamableHTTP session accumulation), was fixed in 2.2.0, so the pinned 2.3.0 is clear of them.
- **Windows EXE:** the SDK is imported statically. Its modules are also listed in `medikeep.spec` `hiddenimports`. The SDK reads package metadata only in its CLI, which the server does not import. Not yet verified with a Windows build.

## Threat model

- **Data leaves MediKeep.** Anything a tool returns enters the agent's context and goes to that model provider under its own terms. MediKeep's levers are minimisation: scopes, field allowlists, one patient at a time, no bulk export, and audit.
- **Prompt injection.** Free text in records (notes, OCR'd lab PDFs) is untrusted input to the agent.
  - The server instructions and tool descriptions state that record text is data, not instructions.
  - From the write phases: tool annotations so clients prompt the user, no bulk tools, stricter rate limits for writes and deletes, and every write audited.
- **No existence leakage.** Without read access, nothing may reveal whether data exists: denials look like "not found" or an empty list, never "permission denied".
  - Phase 2 applies this to authentication (one 401), token creation (one answer for missing and foreign patients) and `list_patients` (empty without `patient: read`).
- **Never more than the user's own access** to a patient: tokens reach only owned patients, re-checked on every request.

## Code map

| Path | Purpose |
| --- | --- |
| `app/mcp/auth.py` | `McpGateway`: gates, transport checks, failed-auth and per-token limits, authentication, concurrency cap |
| `app/mcp/transport.py` | Host, Origin and HTTPS checks |
| `app/mcp/server.py` | SDK server, tool handlers, session manager runtime, `mcp_lifespan()` |
| `app/mcp/tools.py` | Tool definitions and what each returns |
| `app/mcp/principal.py` | `McpPrincipal`: who a request acts for, with what access |
| `app/mcp/scopes.py` | Categories, levels, what is implemented, effective scopes |
| `app/mcp/ids.py` | Opaque record ids |
| `app/mcp/audit.py` | Activity entries for tool calls |
| `app/api/v1/admin/activity_log.py` | Admin Audit Log API: agent fields, the `actor_type` filter, the export's `Via` column |
| `frontend/src/pages/admin/AuditLog.jsx` | The Audit Log page: the **Who acted** filter, filters from the address |
| `frontend/src/components/shared/AgentLabel.tsx` | The "via MCP: token (client)" line, in the Audit Log and both Dashboard lists |
| `app/mcp/revocation.py` | Revoking tokens, without other application imports |
| `app/mcp/lifecycle.py` | Resetting all access at startup (flag off) and after a restore |
| `app/mcp/db.py` | Database sessions for the gateway and tools (swapped in tests) |
| `app/mcp/instance.py` | Instance switch storage and startup sync |
| `app/mcp/dependencies.py` | `require_mcp_feature` for MCP REST routes |
| `app/mcp/routes.py` | Registers `/mcp` and the OAuth discovery stubs |
| `app/models/mcp.py` | `McpUserAccess`, `McpToken`, `McpTokenPatient` |
| `app/services/mcp_access_service.py` | Allow and disallow, the user's switch and matrix, bulk actions, the reset |
| `app/services/mcp_token_service.py` | Token creation, listing and authentication |
| `app/api/v1/admin/mcp.py` | Admin API under `/api/v1/admin/mcp` |
| `frontend/src/components/admin/McpTokenLifetimeCard.tsx` | Longest token lifetime on Admin → Tools → AI access (MCP) |
| `app/api/v1/endpoints/mcp_access.py` | User API under `/api/v1/users/me/mcp` |
| `app/api/v1/endpoints/features.py` | `GET /api/v1/features` |
| `frontend/src/hooks/useFeatureFlags.ts` | Feature flags for the UI (all off until loaded, and on failure) |
| `frontend/src/pages/admin/McpAdmin.tsx` | Admin → Tools → AI access (MCP) |
| `frontend/src/components/admin/mcp/` | The page's user list, bulk actions and their confirmation |
| `frontend/src/components/admin/userDetails/McpSection.tsx` | One user's AI access, in the dialog's Security tab |
| `frontend/src/hooks/useUserDialogAddress.ts` | Opening the per-user dialog from the address |
| `frontend/src/services/api/mcpAdminApi.ts` | The admin API client |
| `frontend/src/components/settings/mcp/` | Settings → AI access (MCP) |
| `frontend/src/services/api/mcpApi.ts` | The user API client |
