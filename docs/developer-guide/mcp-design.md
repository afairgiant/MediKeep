# MCP Server Design

MediKeep is adding a [Model Context Protocol](https://modelcontextprotocol.io) (MCP) server so AI agents (Claude Code, Claude Desktop, Cursor, VS Code and similar) can read, and where explicitly allowed change, a user's medical records. It is being built in phases behind a preview flag. This document describes what exists and the rules every phase follows.

**Status:** phase 8 (in progress).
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
- **Phase 7:** read tools for every record type (see "Tools"), and a compact token list with a Details dialog.
- **Phase 8 (in progress):** create and update tools (see "Writes"). So far vitals, visits, lab results, medications, procedures, allergies, conditions, immunizations, medical equipment, blood donations, insurance, emergency contacts, injuries, symptoms, family history and treatments: they offer None, Read and Write, and every other category offers None and Read.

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
- **Capped categories:** `documents` and `directory` never go above read (`READ_ONLY_CATEGORIES`); `patient` never goes above write (`NO_DELETE_CATEGORIES`), because deleting a patient deletes every record under it.
- **What is offered:** `IMPLEMENTED_LEVELS` caps every category at what its tools implement: read for every category, and write for those in `WRITABLE_CATEGORIES` (patient details, vitals, visits, lab results, medications, procedures, allergies, conditions, immunizations, medical equipment, blood donations, insurance, emergency contacts, injuries, symptoms, family history and treatments so far). Delete follows in a later phase.
  - `parse_scopes` refuses anything above the cap.
  - `load_scopes` cuts stored values back to it, so it fails closed if code is rolled back.
- **Renaming a category** needs a migration of the stored scopes, because `load_scopes` ignores a name it does not know. Visits were first shipped as `encounters` and are `visits` since migration `e3a91c5d7b42`, which renames the key in `mcp_user_access.scopes` and `mcp_tokens.scopes`. The export's own scope for visits is still `encounters`; `records.py` maps it, so a document's parent is shown as `visits`.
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
| A token's last patient moves to another owner (`PatientManagementService.transfer_patient_ownership`); the patient also leaves every other token | that token | `patient_transferred` |
| Startup with the flag off | everyone's | `feature_disabled` |
| A database or full backup restore | everyone's | `restore` |

Deactivated, password-reset and two-factor-reset accounts are refused by the token gates anyway. The revocation makes sure reactivating the account or setting the new password does not bring the tokens back. A patient deleted outside the hook (e.g. the admin model editor) still leaves a token without patients, which is refused. Tokens are deliberately not tied to `session_version`, which would revoke them on every password change and override the user's choice.

The revocation primitives live in `app/mcp/revocation.py`, which imports nothing but models, so `CRUDUser` can use them without an import cycle.

### Revoking every token: the kill switch and restores

`app/mcp/lifecycle.py` revokes every token in two cases. Users' MCP settings (the admin's allow, their own switch and matrix) are never cleared.

- **The kill switch: a startup with `FEATURE_MCP_ENABLED` off** (`sync_at_startup`). The flag is read only at startup, so a restart is the only point where it can go from on to off. Every token is revoked (`feature_disabled`) and the instance switch is turned off; everything else is kept, so with the flag back on an admin turns the instance on and users create new tokens. It is idempotent: a second run changes nothing, and a token already revoked keeps its original reason.
  - **It cannot be lost.** The startup first commits a marker (`mcp_kill_switch_pending` in system settings), then revokes the tokens and turns the instance off, clearing the marker in that same commit. If that fails, startup carries on with MCP off in memory, and the marker stays. The next startup applies it whatever the flag, and so does an administrator turning the instance on (`PUT /admin/mcp/instance`), which fails rather than turn MCP on if it cannot. So a failed kill switch cannot leave tokens that work again later. The one gap: if the database cannot be written at all during that startup, there is nothing to record.
- **After a database or full restore**, whatever the flag (`RestoreService._revoke_mcp_tokens`). Every token is revoked (`restore`), because a restored token may have been revoked or may have expired after the backup was made (user decision, 2026-12-04). Every other MCP setting, the admin's (instance switch, token lifetime, per-user allow) and each user's (switch, matrix), is restored data like any other, which keeps the restore consistent. The running process is switched off first and loads the restored switch and lifetime once the tokens are revoked, as at startup, so the feature flag still applies in memory. Nothing is written: with the flag off, the stored switch stays as it was in the backup, and the next startup's kill switch turns it off. A restored kill-switch marker is cleared, since the tokens it would revoke are already revoked. If revoking fails (a dump made before the MCP tables existed, say), MCP stays off in that process and the restore still succeeds. The restore CLI (`app/scripts/restore_cli.py`) runs in its own process, so the running server keeps its loaded instance switch and token lifetime until it restarts; the CLI says to restart. The CLI registers no notification handlers, so it sends no `mcp_access_reset` notification; users see the restore notice in Settings.

Users who held an active token get the matching Settings notice and one `mcp_access_reset` notification, published in the background once the revocation has committed. Notifications reach only users who enabled that event for a channel; preferences default to off.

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
6. **Failed-authentication limit** per client IP, using the login throttle's numbers (`LOGIN_MAX_FAILED_ATTEMPTS_PER_IP` per `LOGIN_FAILED_WINDOW_MINUTES`) → `429` with `Retry-After`. Only a wrong token counts: a request without one guesses nothing, and clients may probe without one first.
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

`app/mcp/tools.py`. Each tool runs with the request's principal, in a worker thread with its own session. Outputs are allowlists written by hand; a field the token may not see is left out, never set to null.

| Tool | Returns |
| --- | --- |
| `get_my_access` | The token's name and expiry and its effective access per category. With `patient: read`, also the patients it can reach |
| `list_patients` | The token's owned patients, each with its profile: opaque id, name, birth date, gender, relationship to the account owner, address, blood type, height (inches), weight (pounds), the primary care physician (`{id, name}`, left out without read access to the directory) and `updated_at`. Empty without `patient: read` |
| `update_patients` | The changed patient, as `list_patients` shows it. Only for a token with write on `patient` (see "Patient profile") |
| `list_records` | One page of one kind of record for one patient (or the whole directory) |
| `get_record` | One record in full, by the opaque id `list_records` gave; or one patient's profile (category `patients`), by the id `list_patients` gave |
| `create_<kind>` | A new record, in full as `get_record` shows it. Only for a token with write on the kind's category |
| `update_<kind>` | The changed record, in full. Only for a token with write on the kind's category |
| `create_links`, `update_links`, `remove_links` | The links made or changed (with each link's new `updated_at`), or the pairs removed. Only for a token with write on both kinds of at least one pair that can be linked (see "Record links") |

- The four read tools are marked `readOnlyHint`. `get_my_access` and `list_patients` take no arguments and refuse any (JSON-RPC `-32602`, as for an unknown tool); the record tools check their own arguments (see "Arguments").
- An unexpected failure returns a tool error, "Something went wrong (reference …)". The server log (`mcp_tool_failed`) gets the reference (`mcp_error_reference`), the tool and the exception type only, because a database error's text can quote record values.
- A tool returns a `ToolResult` (`app/mcp/result.py`): its data, what to write in the activity log, and, when an empty answer hides a denial, the real reason.

### Writes (`app/mcp/writes.py`, `app/mcp/writables.py`)

`create_<kind>` and `update_<kind>` exist for each kind in `WRITABLES` (`writables.py`), which must match `WRITABLE_CATEGORIES` (checked at import). A kind marked `creatable=False` has only the update tool. A `Writable` with a `standalone` is not a registry kind (the patient profile, below): it says for itself what a registry entry says, and how its row is found and shown, while `update_record` stays the one update path. Patient details, vitals, visits, lab results, lab test components, medications, procedures, allergies, conditions, immunizations, medical equipment, blood donations, insurance, emergency contacts, injuries, symptoms (with their episodes), family history (with each member's conditions), treatments and imaging studies (update only) are done.

- **Granted or absent.** `tools/list` shows a write tool only to a token whose effective scopes include write on its category, so narrowing the user's matrix takes the tools from tokens already issued. A call to a tool the token was not granted gets exactly the JSON-RPC error for a tool that does not exist ("Unknown tool: …"), checked before anything else about the call.
- **Shape.** Create takes an optional top-level `patient_id` (needed when the token covers several patients) and a `record` object. Update takes the record's `id`, the `updated_at` it was read with, and a `changes` object; only the fields in `changes` are written and null clears one. Both objects refuse unknown fields. The error names a refused field only when it is one of the kind's own columns (`reminder_enabled`, `practitioner_id`, `bmi`), so a stray key is never repeated back; `patient_id` or `id` inside them is refused with an error naming the field, because where a record lives is never taken from the record.
- **What can be set** is a hand-written list per kind: the fields the web form offers, with their units and ranges in the tool's input schema. For vitals: the reading's time, blood pressure, heart rate, temperature (°F), weight (lb), oxygen saturation, respiratory rate, blood glucose (mg/dL), A1C, glucose context, pain, location, device, notes and the practitioner. Not height (copied from the patient's profile on create, as the web form does; update leaves it alone), BMI or the import source. For visits: reason, day, start time, visit type, priority, location, chief complaint, duration, diagnosis, treatment plan, follow-up instructions, notes, tags, the practitioner and the condition. Not the reminder settings (see "Visits and reminders" below). For lab results: test name and code, category, type, facility, status, interpretation, ordered and completed days, a single value with its unit and reference range, notes, tags and the practitioner. Not `is_panel`, files, or the links to other records; a panel's components are tools of their own (inner rows, below). For medications: name, alternative name, type, dosage, frequency, route, indication, status, start and end days, notes, side effects, tags, the practitioner and the pharmacy. Not the reminder settings (see "Medications" below) or the links to conditions, visits and other records. For procedures: name, type, code, day, status, outcome, description, notes, facility, setting, complications, duration, anesthesia type and notes, tags and the practitioner. Not the condition (see "Procedures" below) or the links to visits, lab results and other records. For allergies, conditions, immunizations, medical equipment and blood donations see "Flat records" below; none of them takes the links held in association rows (those are the link tools'). Names are checked against the model's columns and both schemas at import.
- **Checks, in order:** the arguments' shape; each value's JSON type (a bool is not a number, a number is finite and within the integer bound); text length, measured without outer spaces as the schemas measure it, while the text itself goes on untouched for the schema to trim; a moment (a vitals reading's time) must carry a zone or `Z`, because one without would be read as the facility's local time; a day is `YYYY-MM-DD` and a visit's start time is `HH:MM` with no zone, as MediKeep stores and shows it; a choice must be one of the field's list, compared in lower case; the patient (named, or the token's only one, still owned by the user); references; then the kind's own Create schema (ranges, lengths, choices and other rules). Errors name the field and the rule ("systolic_bp: …") and never repeat what was sent.
- **Choices are the web form's lists.** The backend takes any text for a visit's type, priority and location, but the form offers fixed lists and could not show anything else, so agents may send only those (user decision; priority is routine or urgent, although the model's enum also names emergency). A stored value outside a list is left alone unless the agent changes that field. A medication's route, status and type are the other way round: the backend checks them (`VALID_ROUTES` in `app/schemas/medication.py`, the `MedicationStatus` and `MedicationType` enums) and MCP takes those lists, so a status of `cancelled` is accepted although the web form's status list does not offer it.
- **Updates meet the create rules.** The stored record with the changes laid over it is validated against the Create schema, so an update cannot save what a create would refuse, including rules that span fields or that an Update schema lacks. An update is refused for what the agent sent and for what the change newly breaks, never for what was already wrong with the stored record (saved before a rule existed, say), whether the fault is in one field, even a required one such as the reading's time, or in the record as a whole. Such old faults are not named in errors and not written. Stored times, which are UTC without a zone, are marked as UTC first, so that a rule does not read them as facility time. Only the sent fields reach the CRUD layer, as an Update schema with just those fields set, so `MERGED_RULES` still apply. When an old field fault stops the whole-record check from running, those rules are what holds, so a kind whose Create schema has a cross-field rule must repeat it in `MERGED_RULES` (checked at import).
- **References** use the opaque id from `list_records` (`practitioner` for vitals, visits, lab results, medications, procedures, conditions, immunizations, medical equipment and insurance, `condition` for visits, `pharmacy` for medications, `medication` for allergies). The token must be able to read the target's scope, and a patient record must belong to the same patient. Otherwise, as for a forged id, the answer is "Referenced <kind> record could not be found or does not exist."
- **Stale writes.** Update locks the row (`FOR UPDATE`, inside the token's patient scope) and compares its `updated_at` with the one sent. If they differ nothing is written: "The record changed since you read it". The comparison is exact, and the sent value must carry a time zone, as every moment an agent sends does (a zone-less one would be read as server-local time; `get_record` always gives the `Z`). A value that is the stored one with digits of its seconds cut off, as a client keeping only milliseconds sends, is refused with its own error ("updated_at has lost digits"), since reading the record again would give the same digits. The patient and referenced rows are locked with `FOR KEY SHARE` so they cannot be deleted before the write lands.
- **One transaction.** `mcp_write_session()` (`app/mcp/db.py`) runs the CRUD layer with `join_transaction_mode="create_savepoint"`, so its commits only release savepoints inside one outer transaction. The record and its activity entry are committed together; if the entry cannot be written, nothing is saved and the agent gets the "Something went wrong" error. The CRUD layer is used directly rather than the endpoints' `handle_*_with_logging`, so the entry can be written with the agent as actor.
- **Rate limit.** At most 30 writes per minute per token (`write_limiter`), counted per attempt before any checks, on top of the 120 requests per minute. Past it the tool error says how many seconds to wait. Reads are not counted.
- **Annotations.** `readOnlyHint` false on both; `destructiveHint` false on create and true on update, so clients that ask before risky calls ask before an update.
- **Returns** the record in full, as `get_record` shows it, including the new `updated_at` for the next update.
- **Unique constraints:** none on vitals, visits, lab results, medications, procedures, allergies, conditions, immunizations, medical equipment, blood donations, insurance or emergency contacts (checked in the models); each kind is reviewed as it is added.
- **Fields that cannot be null** (a lab result's `status`) are marked `non_nullable` on the field: left out of a new record they get the schema's default, an update refuses to clear them, and the input schema does not offer null. `writables._check` fails at import for a column that is NOT NULL and neither required nor marked, so a later kind cannot offer a field that an update would turn into a database error.
- **Text.** Every writable kind trims outer spaces from the text it takes, and text of only spaces is no value (null; a required name of only spaces is refused by its minimum length). One rule in `app/schemas/text_fields.py` (`trim_text` for optional fields, `trim_name` for required ones), declared on a mixin shared by a kind's create and update schemas so the two cannot drift. It runs before the length limits, so a length is measured without outer spaces, as `_checked` measures it. Rows saved earlier keep what they hold until the field is sent. This changes the REST API for the kinds that did not do it: vitals, lab results and lab test components stored text of only spaces as an empty string (components did not trim on update at all), procedures stored text as sent, and medication names, dosage, frequency and indication were handled field by field. `tests/mcp/test_writable_text.py` runs over every kind in `WRITABLES` (and fails if a kind has no minimal record there), so a new kind is held to the rule; its fields are added to the schema's mixin when the kind is built. Lab test components also keep `abbreviation` and `test_code` in capitals, on update as on create (`_ComponentTextChecks`). A text column that cannot be null (an allergy's reaction) uses `trim_stored_text`, which stores no text as the empty string the web form saves, and the field is marked `stored_empty` so the guard test expects `""` and not null. For allergies, conditions, immunizations, medical equipment and blood donations this changes the REST API in the same way (spaces trimmed, text of only spaces stored as null, a required name of only spaces refused).
- **Lab results.** The web form sends the whole record on each edit and works out nothing for the result itself; `is_panel` is set only when it stages components, so it is not writable (a result is a panel by having components). Choices are the form's lists (`stat` is a valid test type for the backend but not offered by the form, so it is refused when sent and kept when stored). A lab result's `updated_at` is empty on rows saved before #1376 was fixed; such a row reads back `updated_at: null`, an update sends that null, and it matches only while the stored value is still null (the first write gives it a time). A value is stored as entered, in the unit given: there is no plausible range that holds for every test, so only the schema's absolute limit applies. The form hides a result's own value, unit, reference range and interpretation once it is a panel or has components (they belong to the components), so an update that sets one of them on such a result is refused (`Writable.check_update`); clearing one is allowed, because it only removes what the form hides.
- **Medications.** A new medication is active unless the agent sends a status (`Writable.fill_on_create`: the web form starts it as active and never saves one without a status; the backend would store none). `medication_type` is `non_nullable` (a new one is a prescription), the status can be cleared, and the name cannot. The backend has no limit on `indication`, so MCP caps it at 500 characters (any text field without a length gets the 200-character default, which the tool's input schema would not show). Their text follows the shared rule in "Text" below. The effective period may end the day it starts (`MERGED_RULES` already repeated the create rule for the REST update, so an end date sent alone is checked against the stored start). Reminders are not readable or settable by agents (phase 11b), but the scheduler sends them only for an active medication inside its start and end dates, and quotes its name and dosage, so an update can stop, restart or reword reminders a person set; the tool's description says so. This follows the visits decision (an agent may change the date and the fields a reminder quotes). A medication's links to conditions, visits, treatments and other records are association rows and not part of these tools.
- **Inner rows (lab test components).** A `Writable` with a `Parent` is an inner row: its tools are granted by the parent's scope (`Writable.scope`, so `lab_results` write gives `create_lab_components` and `update_lab_components`), its ids are their own kind (`cmp_`, per token like any id), and it is never a category: `list_records` and `get_record` refuse it, and it is shown only inside its record. `writables._check` verifies that the parent's registry `Child` carries the same kind, model and foreign key. An inner row has no `patient_id`, so a lookup joins to its record and filters on the token's patients (`records.child_statement`): another patient's component, a forged id and another token's id all read as "Test component record could not be found or does not exist."
  - **Create takes a list.** `create_lab_components` takes the lab result's id and `records`, 1 to 100 (the web's own bulk limit, `MAX_BULK_COMPONENTS`). Every record is checked before any is written, an error names the record by position (`records[2]: ...`), and the rows are saved together with the call's single activity entry or not at all (a forced database error part way saves nothing). The lab result row is locked `FOR UPDATE` and its patient `FOR SHARE`, so the display order cannot race. `display_order` is set by the server: after the highest existing number, or after the count if some rows have none, in the order sent. A result that holds a single result of its own (a value or interpretation, no components, not a panel) is refused, as the form hides the components editor for it. An empty result becomes a panel by gaining components, as in the web, so `is_panel` is never set.
  - **The status is calculated unless sent.** `app/services/lab_component_status.py` is the backend copy of the web form's `calculateStatus` (numeric bounds inclusive and first, then the reference range text with "<" and ">" exclusive; qualitative positive or detected is abnormal, negative or undetected normal; textual has none). The create schema's `auto_calculate_status` uses it without the range text, so a REST create is unchanged; MCP uses it with the text, as the form does. An agent may send a status (any of the backend's six: normal, abnormal, critical, high, low, borderline), for a flag the report gives that the calculation cannot; a status sent stands, even beside a value that reads differently, and is the agent's explicit choice. Without one, an update recalculates it when the result type, value, qualitative value or either range changed, and leaves the stored status alone when nothing can be compared (user decision: an agent changes only what it names, so a status is never cleared as a side effect; the form clears it when its inputs are emptied). Sending null asks for the calculation again, or clears the status when there is nothing to compare. The two copies are listed in the technical debt.
  - **Updates** use the same machinery as any kind (`Writable.follow_on_change` adds the status to the sent values before the Create schema validates the merged record). The Update schema's own rules apply: a quantitative value cannot be cleared, and a change of result type needs the new type's result and the old type's fields set to null in the same call. A range end sent alone is checked against the stored other end (`MERGED_RULES`, also applied by the REST update).
  - **What can be set** for a component: test name, abbreviation and code, result type, value, unit, qualitative or textual result, reference range (ends and text), status, canonical test name, category and notes. Not the display order or the lab result. The canonical name is the key trends group by; the web form picks it from a list that lives only in the frontend (`constants/testLibrary`), the backend takes any text, and so does MCP (see the choice lists debt entry).
  - **One activity entry per call.** A create is logged as an update of the lab result ("Added 3 test components to Lab Result: <name>", `records_added` in the metadata); an update is logged against the component, with the lab result's patient (`log_crud_activity(patient_id=...)`, since a component has none of its own) and a description naming the lab result. The web logs a single component's create, update and delete (as `lab_test_component` entries with no patient) but not its bulk create. No record values are logged.
- **Procedures.** The date and status are checked against each other, as in the web API: a day after today only for a scheduled, postponed or cancelled procedure, and then at most 10 years ahead. An update is checked against the stored other value (the create schema over the stored and sent values, and `MERGED_RULES` behind it), so moving only the status of a scheduled procedure to completed is refused while its day is ahead, and the reverse. `procedure_name`, `date` and `status` are required and a status is never filled in for a new procedure: the web form starts one as scheduled, which would mislabel a past procedure that an agent records without a status, and the create schema requires one anyway. Type, setting and anesthesia type are free text with the schema's lengths, as in the form people use (`ProcedureFormWrapper`; the select lists in `medicalFormFields/procedure.js` are not what that form shows). The condition is shown on reads but cannot be set: the web form has no condition field and `ProcedureUpdate` has no `condition_id` (only create accepts one), so an agent cannot set or clear it and an update leaves a stored one alone. The duration is bounded at the largest 32-bit integer in the shared schema, for REST and MCP alike, because the tool's `maximum` only documents the limit and a larger value used to fail in the database on PostgreSQL. A procedure's links to visits, lab results, injuries and imaging studies are association rows handled by the link tools.
- **Dates that may not be in the future.** Tool descriptions state the intended rule: not after today in the person's own time zone. The shared schemas do not all apply it that way yet (some compare with the server's date and can refuse a person's own today; see #1402), and the descriptions are not to be reworded to match them.
- **Flat records (allergies, conditions, immunizations, medical equipment, blood donations).** Their create and update endpoints are plain pass-throughs to the CRUD layer, with no logic beyond the schemas, so nothing needed moving into a shared service. The one exception is the immunization CRUD, which resolves `standardized_vaccine_id` from the name (and a WHO code) on create, and on update when a code or a new name is sent (or any name, for a record with no link: a linked record keeps its link while the name is unchanged, since the web form sends the name with every save); MCP does not offer the WHO code (the form only sets it from its vaccine autocomplete) and relies on the name match, which is what the form sends when the name changes. An update that re-sends the stored vaccine name matches it again. Choice fields follow one rule: where the backend accepts only a fixed list (statuses, severity, route, donation type) the tool offers the backend's list, as for medications (so a condition can be `recurrence` or `relapse` and an allergy `unconfirmed`, which the forms do not list); where the backend takes any text but the form has a select (an immunization's site, equipment type) it offers the form's list, as for visits. `status` is never cleared on allergies, conditions and equipment. A new allergy, condition or item of equipment is active unless a status is sent, as in the form (conditions through `fill_on_create`; the others from the schema default).
  - **Allergies.** `reaction` is NOT NULL in the model but optional in the schema, so creating one without a reaction failed in the database (a 500 on REST); the web form always sends an empty string. The schemas now store no reaction (absent, null or only spaces) as `""`, for REST and MCP, and a null clears it to `""`. The form's `reaction_type` has no column and is not offered. The linked medication is a reference (`medication`).
  - **Conditions.** `diagnosis` is the required name and `condition_name` an optional alternative, as in the form. Onset and end days are checked against each other and against the stored other value, as for medications. Conditions opened the link pairs lab result with condition and condition with medication; visit with condition stays closed.
  - **Immunizations.** `dose_number` is bounded at the largest 32-bit integer in the shared schema, for REST and MCP (the form stops at 10, the backend had no limit and the column failed above 32 bits). Route is the backend's list, which includes `intravenous`, as the form offers; the shared schema used to refuse it, so saving one from the web app failed. Expiry and the day given are checked against each other and the stored other value.
  - **Medical equipment.** The type list is the form's and the backend's (20 types); the backend also accepts any other text, but MCP offers the list, with `other`. The service dates are checked against each other and the stored other.
  - **Blood donations.** Units are the stored ones: temperature in degrees Fahrenheit, hemoglobin in g/dL, blood pressure in mmHg (the form converts from the person's units; an agent converts first, which the tool descriptions say). The ranges are the schema's (blood pressure 60 to 250 over 30 to 150, temperature 80 to 115, hemoglobin 3 to 25); a Celsius reading is refused as out of range, not read as a low temperature. The systolic must exceed the diastolic, on create and against the stored other value on update: the CRUD update already checked this (for dict input too, which its tests cover), and `BloodDonationUpdate.MERGED_RULES` now carries the same rule so the import check holds. There is no practitioner on a donation.
- **One primary.** A patient has at most one primary insurance of each type and one primary emergency contact. The rule lives in the CRUD layer (`app/crud/insurance.py`, `app/crud/emergency_contact.py`), so the web app, REST and MCP all keep it: a write that marks a record clears the mark from the others in the same commit (contacts active or not). This is a change MCP makes to records the agent did not name, and the field descriptions say so. A record that loses the mark gets a new `updated_at`. Only the written record gets an activity entry. Records already saved with two primaries stay until one is next saved as primary.
- **Insurance.** `coverage_details` and `contact_info` are groups (`Field` kind `object`): the keys are the web form's, each description naming the insurance types whose form shows it (`_COVERAGE`, `_INSURER_CONTACT` in `writables.py`). An update changes only the keys sent, null removes a key, and stored keys that are not named stay (older records hold `primary_care_physician`, which is not offered). No schema checks a key, so `app/mcp/writes.py` applies every rule: amounts at least 0, covered shares 0 to 100, plan types from the form's lists, phone numbers by the shared phone rule, and a website that is http, https or has no scheme (the web page shows it as a link). A key of another type is refused unless it is being cleared. The type is set on create and an update cannot change it (`Field.create_only`); the web app and REST still can, and a record changed there keeps the old type's keys. As in the form, and unlike the server: prescription insurance needs `bin_number` and `pcn_number` (on create, and neither can be cleared), and the practitioner (primary care physician) is for medical insurance. Older records that break these still take unrelated changes. Amounts are in US dollars, as MediKeep shows them.
- **Emergency contacts.** Create goes through `create_for_patient` (`Writable.save_new`), as the web endpoint does. Relationships are the backend's 25, which are the form's.
- **REST changes with these two kinds.** An update now applies the create's field rules (the two share their field validators; the check of `coverage_details` by insurance type still runs on create only): blank or null for a value every record has, and an invalid `relationship_to_holder`, return 422 instead of being saved or failing in the database with a 500. Text is trimmed as for the other kinds.
- **Injuries.** The type is picked by name (`injury_type`, as reads show it) from the shared list in `injury_types`; agents cannot add one (`Writable.lookups`, `Lookup`). The name is matched whole and without regard to case in Python, not with the `ILIKE` of `CRUDInjuryType.get_by_name`, so `%` and `_` are not wildcards. An unknown name is refused with the names there are, which the web dropdown shows every user. Blank or null clears the type. A new injury is active unless a status is sent. **REST change:** create and update share their field validators: an update refuses null for the name, body part or status (it used to fail in the database) and a body part of only spaces, and name, body part and mechanism are trimmed before their length rules.
- **Symptoms and episodes.** Episodes are inner rows (`create_symptom_occurrences`, `update_symptom_occurrences`), a batch as for lab components, under the symptoms scope; ids are `occ_`. `time_of_day`, which the form no longer offers, is not writable. An episode has no activity type of its own, so its entry points at the symptom. **Dates (user decision):** `last_occurrence_date` is the latest episode's, or empty; `first_occurrence_date`, which a person enters, only moves earlier. `CRUDSymptomParent.follow_occurrences` does both in the episode's own commit, with the symptom row locked, Logging an episode always changes the symptom's `updated_at`; re-dating or deleting one changes it when the symptom's dates move. Migration `242d1e012af0` applies the same rules to stored symptoms, keeping the old dates in `corrected_symptom_dates` for the downgrade (Windows EXE installs do not run it). `first_occurrence_date` is now editable (web, REST and MCP), but not to a day after a logged episode. Short lists (`Field` kind `list`) are trimmed and deduplicated by the schemas and keep their case. A resolved status does not fill in `resolved_date`, as the web form does: agents send both. **REST changes:** the date rules above (logging an older episode used to move the last date back, and saving any episode replaced the first date with the earliest episode's); a symptom update applies `first_occurrence_date`, which it used to ignore; updates refuse null or blank for the values every symptom and episode has; an episode's `resolved_date` can no longer be in the future (the form already refused it).
- **Family history.** A family member is a record (`create_family_history`, `update_family_history`); their conditions are inner rows (`create_family_conditions`, `update_family_conditions`) under the family history scope, with ids `fcnd_`. Only the token's own patients' members are reachable, not history shared by another user. A new condition batch is logged against the member; an update against the condition. **A death year on a new member marks them deceased** when `is_deceased` is left out (user decision); on an update both are sent. **REST changes:** that mark (the row used to be saved as not deceased until the web next listed it); birth and death years after the current year are refused, replacing a fixed limit of 2030; updates refuse null or blank for a member's name and relationship, `is_deceased` and a condition's name (a null was a 500); text is trimmed and a blank name refused, while a blank `gender`, `severity`, `status` or `condition_type`, which used to be refused, is saved as null.
- **Treatments.** `create_treatments` and `update_treatments`: name, type (any text; the tool lists the form's codes), status, mode, start and end days, dosage, frequency, description, notes, tags, the practitioner and the condition, and also `treatment_category`, `location` and `outcome`, which the web app does not show yet (user decision). A new treatment is **planned** unless a status is sent, as the form starts it (the schema alone would store active; user decision). Status and mode cannot be cleared. A start day after today is accepted only for a planned, on-hold or cancelled treatment, checked against the stored other value on update. Its links to medications, visits, lab results and equipment are record links (below); the links from symptoms and injuries stay read-only. **REST changes:** text is trimmed, a name needs 2 characters without outer spaces, and an update refuses null for the name or mode (500 before). **Web change:** the form and filter use `on_hold`, the value the server takes; they sent `on-hold`, so On Hold could not be saved. The treatments table shows `on_hold` and `in_progress` as words.
- **Imaging studies.** `update_imaging_studies` only (`creatable=False`): a study is made by importing its files. It sets what the web form edits and `ImagingStudyUpdate` takes: `title` (cleared, the name from the files shows), `report_text` (plain text, replaced whole), notes, tags and the practitioner. What was read from the files stays out of reach, and the one unique constraint, `(patient_id, study_instance_uid)`, is on columns agents cannot set. The row is locked `FOR UPDATE` inside the token's patients, as the web update locks it, so a study being moved to another patient cannot be changed through the old one. With write access to both kinds, its links to visits, procedures and conditions can now be made. Another record names a study by its title, else its description, else its modality codes joined (`Category.name_list`), as the web API's link names do (the web page shows translated labels for the same codes, so an MR study is "MRI" there and "MR" to an agent); `Category.name_of` is the one place a name is built, for references, link entries and activity details. **REST change:** notes and report are trimmed before their length is checked, not after.
- **Patient profile.** `update_patients` (kind `patients`, scope `patient`, `creatable=False`, `standalone`): the patient is not a registry kind, so `list_records` does not take it and `KINDS` does not list it. It is read by `list_patients` and opened by `get_record` with category `patients` (`GET_KINDS`, `patients.get_patient`; the tool in `tools.py` dispatches on the category, because `records` cannot import `patients`), which gives the same profile, and the id and `updated_at` an update needs come from either. The `patient` scope can now be written but never deleted (see Scopes). It sets what the profile form offers: first and last name, birth date, gender (M, F, OTHER or U), relationship to the account owner (the form's list, which is the enum's), address, blood type, height (inches), weight (pounds) and the primary care physician (`physician`, a practitioner's id, which needs read access to the directory like any practitioner reference). Name and birth date cannot be cleared; names are saved as typed. Not ownership, sharing, privacy, the photo or `is_self_record`, and no create or delete tool: a patient is made and removed in the web app. Only patients the user owns can be reached. The ids are the `patient` kind's, the same ones `list_patients` gives. The write is one activity entry of type patient, naming the patient. The rules are the web profile's, the `patient-management` request schemas (`PatientCreateRequest` checks the stored profile, `PatientUpdateRequest` the sent values). **REST changes:** names and address are trimmed and a name of only spaces is refused (it was saved). Height and weight are in the stored units, inches and pounds (the web form converts kg and cm before it saves, and the request carries no unit), and the tool states only that each is a positive number: the update schema also stops at 108 inches and 992 pounds, and create has no upper bound (user decision: no numeric range in the tool, no REST change). A choice now returns the list's own spelling (`AB+`, not `ab+`). The older `PUT /patients/me`, which no web screen calls, has its own rules (names capitalised, 50 characters), so the two routes still differ.
- **Visits and reminders.** Agents can neither see nor set reminder settings (phase 8; a later phase adds them). A new visit has no reminders. On a visit whose reminders a person set, they stay on and follow the record: moving the day or time moves when they are sent, and the messages carry the visit's reason as it then reads, with the practitioner and location if "include details" is on. Clearing the start time of a visit with reminders in hours or minutes is refused, where the web form would silently drop those reminders.

### Record links (`app/mcp/link_pairs.py`, `app/mcp/link_writes.py`)

The web app keeps each kind of link between two records in its own table (24 of them, in `app/models/associations.py`). Agents see 23 of them and change 16 (an injury's four and a symptom's three are read-only, below): `LINKS` in `link_pairs.py`, one `LinkTable` for each pair of kinds, checked at import (the columns exist and point at the two kinds' tables, a pair appears once, `updated_at` cannot be null). Not offered yet, and recorded as to-do in the plan: visit with condition, which waits for the upstream decision on whether a visit's single `condition_id` or the link table stays. A record shows no links of that kind either.

An injury's links to medications, conditions, treatments and procedures are read-only (`LinkTable.read_only`): the web app cannot show or remove them yet, so agents can read them but not add, change or remove them, and they are left out of the pairs the tools list (user decision). Its link to a visit is a normal one. A symptom's links to conditions, treatments and medications are read-only for the same reason (user decision); its link to a visit is a normal one. Open them when the web app has screens for them.

- **A link is the pair of records.** Agents name it by the two opaque ids, in either order, and there is no link id. One link per pair, as the web app enforces: a create for a linked pair is refused ("already linked"), also when the same pair is twice in one call. The same message answers a database unique violation from a simultaneous call (`begin_nested`, then a second look for the pair). `lab_result_conditions` and `condition_medications` have no database unique rule, so an old duplicate row can exist and a simultaneous create can still add one, as in the web app; a read shows the oldest row, an update changes it, and a remove deletes every row of the pair (user decision).
- **Reading.** `get_record` (never `list_records`) adds `links`, a flat list of `{category, id, name, note, attributes, updated_at}`: the kind and id can be given straight to `get_record`, `attributes` has every attribute of that kind of link (null when unset), and `updated_at` is the version to send when changing the link. A link is shown only when the token can read both kinds and the other record belongs to the same patient. With no readable kind to link to, and for a kind that is never linked (vitals), the key is absent; otherwise it is a list, possibly empty. Each kind of link shows at most `MAX_LINKS_PER_CATEGORY` (25), oldest first, and `links_truncated: [{category, total}]` counts the rest among the links the token can see. The create and update tools' responses carry `links` too, as they return the record as `get_record` shows it.
- **Granted or absent.** `ToolSpec.available` (in place of `requires`, which names one scope) lists the three tools only for a token with write on both kinds of at least one pair that is not read-only; any other token gets the unknown-tool answer. As the kinds with write tools grow (today visits, lab results, medications, procedures, conditions, injuries and symptoms, so visit with lab result, visit with medication, lab result with medication, visit with procedure, lab result with procedure, lab result with condition, condition with medication, injury with visit and symptom with visit; visit with condition stays closed, see "Visit condition link"), more pairs open with no change here, because `IMPLEMENTED_LEVELS` caps what a token can hold.
- **Tools.** `create_links`, `update_links` and `remove_links` each take `links`, 1 to 100 (`MAX_BATCH`), all or nothing, for one patient: a call whose links span two patients is refused, because the one activity entry names records and belongs to one patient. Create takes `{from, to, note, attributes}`; update `{from, to, updated_at, changes: {note, attributes}}`; remove `{from, to, updated_at}`. Errors name the link by position counting from 1 (`links[2]: ...`), as the component tools do. `remove_links` is named "remove", not "delete": a link change is an update of both records and needs write, not the delete level (user decision); its annotation still says `destructiveHint`.
- **Link data.** `note` is a named field (500 characters, trimmed, null when empty: `validate_link_note`). Everything specific to a pair goes in `attributes`, each described as a record field is (`writables.Field`: choice, text, integer or date) and named after its column. `purpose` is for lab result with condition, procedure or treatment (`LAB_RESULT_LINK_PURPOSES`) and for visit with lab result (`ENCOUNTER_LAB_RESULT_PURPOSES`); choices are matched in lower case, as the web does, and other text is kept as typed, trimmed, with empty meaning null. A treatment's links carry the rest: with a visit `visit_label` and `visit_sequence`; with a lab result `expected_frequency`; with equipment `usage_frequency` and `specific_settings`; with a medication `specific_dosage`, `specific_frequency`, `specific_duration`, `timing_instructions`, `specific_start_date`, `specific_end_date`, `prescriber` and `pharmacy` (empty means the medication's own value). Those pairs meet the rules of the web API's own link schemas: the create schema for a new link, and for a change the update schema with its cross-field rules against the stored row (`check_merged_rules`), so dates already crossed do not block an unrelated change. `prescriber` and `pharmacy` are references (`LinkTable.refs`): sent as directory ids, checked as a record's own references are (a forged or unreadable one is the usual not-found), shown as `{id, name}`, and left out for a token that cannot read the directory. A medication can be linked whatever the treatment's mode (user decision), although the web app shows these links only in Treatment Plan mode; the mode is not changed. An update merges by key (a sent key replaces it, null clears it, unsent keys stay); a key the pair lacks is refused with the valid ones, never repeating the sent name.
- **Checks, in order:** the shape (unknown names, missing `from`/`to`, a note over 500 characters or not text); the records, which must exist for the token (an id that is forged, another token's, of a kind the token cannot read, or of a missing record all read "links[n]: <Kind> record could not be found or does not exist", and stay `NotFound`, so a batch still writes the security-log entry; only the position is added to the subject); then, which say nothing a readable record would hide, that the two kinds can be linked (the message names the kinds that can), that the link is not a read-only one, that the token has write on both, that both records belong to one patient and all the links to the same one, that the pair is not in the call twice, and the attributes. Records are locked with `FOR KEY SHARE` in a fixed order (`records.locked_record`), which two calls cannot deadlock on; the link rows of an update or remove are locked `FOR UPDATE`.
- **Stale writes.** Update and remove compare the link's own `updated_at` (the oldest row's), exactly as for a record, with the same "lost digits" refusal and the same zone rule. Neither record's `updated_at` changes, as in the web app, which only writes the link row (user decision).
- **Activity.** One `UPDATED` entry per call, on the first link's first record, described as "Linked Visit: <reason on day> with Lab Result: <name> and 2 more" (also "Updated link of", "Unlinked"). The metadata lists up to 25 pairs by kind and name (`between`) and the count. A removal also keeps each removed row's note and attributes (a prescriber and pharmacy by name) in `removed_1`, `removed_2` and so on, a deliberate exception to "names only", because nothing else holds them and the link can be made again. The activity log keeps each metadata value as text of at most 1000 characters, double quotes turned into single ones.

### Record kinds (`app/mcp/registry.py`)

A *kind* is what the tools call a category. There are 21: the 17 patient record types, `documents`, and the three directory kinds `practitioners`, `pharmacies` and `practices` (all under the `directory` scope). Patient details are served by `list_patients` (and `get_record`, category `patients`) and changed by `update_patients`, not by these tools.

- **Allowlists:** each kind names its output fields. A column that is not named is never returned, however the model changes. Names are checked against the real columns when the module loads, so a typo fails at startup. `tests/mcp/test_read_tools.py` also refuses any field that looks like a link, path, sync detail or credential (the deliberate exceptions are `insurance.member_id` and `documents.storage_backend`).
- **Left out on purpose:** reminder settings, import sources, imaging UIDs and sizes, every `*_id`, stored file paths, Paperless and Papra ids and sync details (a document does name its `storage_backend`), who uploaded a file and the legacy `practitioners.practice` text (replaced by `linked_practice`).
- **Values:** times stored in UTC without a zone (`recorded_date`, `updated_at`, `uploaded_at`) are written with `Z`. List fields that are empty in the database (`tags`, a symptom's and its occurrences' lists, imaging `modalities`, a practice's `locations`) come out as `[]`.
- **Long text** (an imaging report) is only in `get_record`, so a page stays small. **Inner rows** (a lab result's components, a symptom's occurrences, a family member's conditions) are also only in `get_record`. A row an agent can change (so far only the components, `Child.kind` set in the registry) is shown there with an `id` and `updated_at`; the others have none.
- **Links** (a medication's practitioner and pharmacy, a visit's condition, an imaging study's practitioner) are shown as `{"id", "name"}` only to a token that can read the target's scope; otherwise the key is absent, because null and present would reveal whether a link exists. A link is followed only when the target is in the same patient as the record. A global lookup name (an injury's type, a practitioner's specialty) is shown inline.
- **Record links** (the association tables that join two records, such as a visit and a lab result) are shown in `get_record` as a `links` list, and changed by the link tools: see "Record links" below.
- **Units:** values are stored in imperial units and the web UI converts them for display, so agents get the stored ones: weight in pounds, height in inches, temperature in degrees Fahrenheit, blood glucose in mg/dL; a blood donation's hemoglobin is in g/dL. The tool description says so.

### Scoping (`app/mcp/records.py`)

- The access rules are in the query: records of the token's patients that its user still owns, and only for a category the effective scopes can read. A record that is missing and one that is not allowed take the same path, so they give the same answer.
- **A denial looks like "nothing there".** `get_record` gives the same tool error for a nonexistent id, a forged id, another token's id, another user's record, a shared patient's record, a patient outside the token, and a category at none in the token or in the matrix: "<Category> record could not be found or does not exist." `list_records` for a category the token cannot read gives an empty page, byte-identical to a patient with no records (same keys, `total: 0`, `next_cursor: null`). The real reason goes only to the security log (`mcp_access_denied`, with `mcp_token_id`, `mcp_tool`, `mcp_record_kind` and `mcp_denial_reason`, never a patient). These fields have their own names because the file formatter writes only the fields it lists.
- **Which patient:** a token for one patient acts on it without being told. A token for several must name one (`patient_id`, from `list_patients`), and without `patient: read` it cannot name one, so its record tools fail closed to empty. A `patient_id` the token cannot use is the tool error "Patient could not be found or does not exist.", so a mistyped id does not read as a patient with no records. It is the same for a forged id, another token's id, a patient outside the token, a shared patient, a patient the user no longer owns and a token without `patient: read`, whatever the category's access, and it is logged as `mcp_access_denied`. Directory kinds ignore it.
- **Documents** are visible only through a parent: with `documents: read` and read on the category of the record the file is attached to. The parents and their entity-type names come from the export's `ATTACHMENT_SOURCES`, so the two cannot drift. Metadata only: name, type, size, description, category, `storage_backend`, upload time and `attached_to`. `storage_backend` is `local`, `paperless` or `papra`; no path or external id goes with it, and it does not say whose Paperless or Papra holds the file. Files not yet copied from the legacy lab-result file table (`LabResultFile`, copied to `entity_files` at each startup) are not listed.
- **Totals** count only what the token can see.

### Arguments (`app/mcp/record_args.py`)

- Every argument is checked before any query: type, length, and for filters and sorts the field, operator and value type. Errors name the argument and the rule and never repeat what the agent sent. They are tool results, so the agent can read them. Text holding a null character is refused, as is a time whose offset moves it outside the years 1 to 9999 in UTC.
- `limit` is 1 to 50 (default 20). `filters` is at most 5 of `{field, op, value}`, all of which must match; text takes `eq` (case-insensitive) or `contains` (`%` and `_` are literal), numbers, dates and times take `eq`, `gte` and `lte`, flags take `eq`. A visit's `visit_time` (a wall-clock time, `HH:MM` or `HH:MM:SS`, no zone) takes `eq`, `gte` and `lte`, and a visit without one never matches. `tags` takes `contains` alone, meaning the record has that whole tag: the value is normalized as tags are stored (so `Follow Up` finds `follow-up`), one that could not be a tag is refused, and the match is the REST tag filter's own (`tag_condition` in `app/crud/base_tags.py`). Other lists and links to other records cannot be filtered or sorted on. A date given for a date-and-time field covers the whole UTC day; a time zone is converted to UTC. Only fields that are in the list output can be filtered or sorted on, so a hidden field is never an oracle. `sort` is a field name, `-` for descending; text sorts ignore case, empty values sort last and ties break on the record's own id. Without `sort`, emergency contacts, family history and the directory kinds are by name and everything else is newest first; lab results use `completed_date`, falling back to `ordered_date` (a named `sort=completed_date` does not fall back).
- **Cursors** are opaque: the offset and a fingerprint of the request (kind, patient, filters, order), sealed with the token's key. A cursor from another request, another token or a forged one is refused.

### Opaque ids (`app/mcp/ids.py`)

- Database ids are sequential, so an agent that saw two of them could tell how many records were created in between. MCP never shows them.
- An id is `<prefix>_<base64url>` (`pat_…` for patients, `med_…` for medications, one prefix per kind; `app/mcp/registry.py` checks that each kind has exactly one). The second part is deterministic AES-SIV encryption of `category:` followed by the id in 8 bytes, under a key derived per token: HKDF from `SECRET_KEY`, with the `MCP_IDS_SALT` setting as salt.
- Ids are stable for one token, differ between tokens and reveal no order or count: all ids of a kind are the same length. A forged id, or one from another token, fails to decrypt.
- Only the exact string that was issued is accepted, for ids and cursors alike. A base64 decoder reads other spellings (extra characters, padding, spare trailing bits) as the same bytes, so the decoded bytes are encoded again and compared.
- If `SECRET_KEY` is ephemeral, ids change on restart and agents must list again.

### Audit (`app/mcp/audit.py`)

Every successful tool call writes a `viewed` activity entry in the same session as the tool's work; if the entry cannot be written the call fails, so no read goes unaudited. A successful write instead writes a `created` or `updated` entry, in the same transaction as the change (see "Writes"), with the record's id and patient and the tool's name.

- **Agent as actor:** `log_crud_activity` takes an `ActivityActor` (`app/api/activity_logging.py`) with the actor type, the token, the agent's own address and client, and the snapshot metadata. That metadata is copied as given, because the sensitive-field filter would redact `mcp_token_name` and `mcp_token_prefix`.

- **What an entry holds:** the kind, how many records a list returned, and for `get_record` the record's id. A call is tied to a patient (`patient_id`) only when it read from one the token reaches; the directory is never tied to a patient.
- **Documents:** the entries say only what was read, "Agent listed documents" and "Agent viewed document metadata", because the file itself is never served. A list is tied to its patient; viewing one document's metadata is not.
- **A denied call is not an activity entry.** It goes to the security log (`mcp_access_denied`), so probing cannot appear in a collaborator's feed.

- **Columns:** `actor_type = "mcp"` and `mcp_token_id`. Both are new on `activity_logs`; null means a person.
- **Snapshot:** the token's name, prefix and the client's name are also copied into the entry's metadata. Token rows are purged 90 days after they end, and the foreign key is then cleared (`SET NULL`), so the copy keeps the attribution for as long as the activity log keeps the entry.
- **Record contents:** a read entry holds no patient names or other record contents. A change is described as the same change made in the web app is, which names the record ("Created Visit: <reason> on <day>"), and that line shows in Recent activity and the Audit Log (user decision, phase 8). The metadata holds none.
- **Key names** live in `AgentMetadata` (`app/models/activity_log.py`), used by every writer and reader of these entries.
- **Client name:** self-reported, so it is cleaned (`clean_name`: no control characters, at most 100 characters) before it is copied into an entry, as it is for the token's own record. Administrators read it in the Audit Log.

**In the admin Audit Log** (`app/api/v1/admin/activity_log.py`, `frontend/src/pages/admin/AuditLog.jsx`):
- Entries carry `actor_type`, `agent_token_name` and `agent_client`, read from the snapshot by `ActivityLog` properties that answer only when `actor_type` is `mcp`. The token table is not joined, because its rows are purged. A person's entry cannot pose as an agent's by carrying the keys in its metadata.
- `actor_type=mcp` filters the list and the CSV export (any other value is `422`). The export has a final `Via` column.
- The **Device** column says "MCP client" for an agent's entry, whatever user agent it sent (even none, or a browser-like one), with the raw user agent on hover when there is one. The CSV export's `User Agent` column stays raw.
- The page shows "via MCP: token (client)" under the username, with no extra column, clamped to two lines with the full text on hover. The **Who acted** filter and the Security tab's link (`/admin/audit-log?user=<id>&actor=mcp`) belong to the feature and are hidden with the flag off; past attribution is shown whatever the flag says, because it is history.
- The page waits for the feature flags before its first load, so a filtered link never shows unfiltered entries first. Values in the address that are not understood are ignored.
- **Dashboards list what agents change, not what they read** (user decision, phase 7). A person's own views are never logged, so agent reads would be the only "viewed" rows, and one agent conversation would fill a short feed. `ActivityLog.excluding_agent_reads()` leaves them out of the admin list and of both user lists (`/patients/recent-activity/` and `/patients/me/recent-activity`); they stay in the Audit Log, filterable with **Who acted**. This also keeps a directory read from reaching every user's list, which always adds doctors and pharmacies. The lines below apply to entries that do show (agent changes, from phase 8). Both "Recent activity" lists (the admin's, and the user's own at `/patients/recent-activity/`) show the same line, through the shared `AgentLabel`. The user's list also holds other users' entries on a patient they share, so it gives the token and client names only on the viewer's own entries; for anyone else's it says only that an agent acted. A token's name is private to its owner and to administrators.

Changes to MCP access (by the user or an admin) are recorded with `record_account_change`, as other account changes are: an activity entry on the user, with the admin as actor when it was an admin, plus a security log entry.

### Client attribution

With protocol 2026-07-28 each request carries the client's info, and `last_client_name` is updated from it. For older protocol versions in stateless mode, `clientInfo` arrives only on `initialize`, which the SDK answers itself, so the name is not recorded for those clients.

## Notifications

| Event | Sent when |
| --- | --- |
| `mcp_token_created` | A token is created |
| `mcp_access_revoked_by_admin` | An admin disallows the user or revokes their tokens |
| `mcp_access_reset` | The kill switch (flag-off startup) or a restore revoked every token; no setting is reset |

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
  - For writes (phase 8 on): tool annotations so clients prompt the user, no bulk tools, a stricter rate limit for writes, and every write audited in its own transaction.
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
| `app/mcp/registry.py` | Each record kind: model, allowlisted fields, links, inner rows |
| `app/services/lab_component_status.py` | A lab component's status from its value and reference range (the backend copy of the web form's calculation) |
| `app/mcp/records.py` | `list_records` and `get_record`: scoped queries, filters, paging, output |
| `app/mcp/writes.py` | Create and update tools: checks, the write itself, the write limit |
| `app/mcp/writables.py` | What agents can create and update: the writable fields of each kind |
| `app/mcp/link_pairs.py` | The pairs of kinds that can be linked and their tables; how a record shows its `links` |
| `app/mcp/link_writes.py` | `create_links`, `update_links` and `remove_links` |
| `app/mcp/record_args.py` | Checking the record tools' arguments |
| `app/mcp/result.py` | `ToolResult`, `ToolError` and the uniform `NotFound` |
| `app/mcp/principal.py` | `McpPrincipal`: who a request acts for, with what access |
| `app/mcp/scopes.py` | Categories, levels, what is implemented, effective scopes |
| `app/mcp/ids.py` | Opaque record ids |
| `app/mcp/audit.py` | Activity entries for tool calls and agents' changes |
| `app/api/v1/admin/activity_log.py` | Admin Audit Log API: agent fields, the `actor_type` filter, the export's `Via` column |
| `frontend/src/pages/admin/AuditLog.jsx` | The Audit Log page: the **Who acted** filter, filters from the address |
| `frontend/src/components/shared/AgentLabel.tsx` | The "via MCP: token (client)" line, in the Audit Log and both Dashboard lists |
| `app/mcp/revocation.py` | Revoking tokens, without other application imports |
| `app/mcp/lifecycle.py` | Revoking every token: the kill switch (flag off at startup) and after a restore |
| `app/mcp/db.py` | Database sessions for the gateway and tools (swapped in tests), and the one-transaction write session |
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
| `frontend/src/components/settings/mcp/` | Settings → AI access (MCP): compact token rows (`McpTokenList`) and the Details dialog (`McpTokenDetails`) |
| `frontend/src/components/shared/DetailRow.tsx`, `InlineConfirm.tsx` | Labelled values and inline confirmations in dialogs, shared by the per-user and token dialogs |
| `frontend/src/services/api/mcpApi.ts` | The user API client |
