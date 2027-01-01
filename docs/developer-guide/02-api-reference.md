# MediKeep API Reference (v1.0)

**Last Updated:** February 7, 2026
**API Version:** 1.0
**Base URL:** `http://localhost:8000/api/v1`

---

## Table of Contents

1. [API Overview & Standards](#1-api-overview--standards)
2. [Authentication](#2-authentication)
3. [SSO Authentication](#3-sso-authentication)
4. [User Management](#4-user-management)
5. [Patient Management](#5-patient-management)
6. [Medical Records](#6-medical-records)
7. [Related Information](#7-related-information)
8. [Notifications](#8-notifications)
9. [Files & Attachments](#9-files--attachments)
10. [Sharing & Collaboration](#10-sharing--collaboration)
11. [Search & Tags](#11-search--tags)
12. [Reports & Export](#12-reports--export)
13. [Integrations](#13-integrations)
14. [System & Utilities](#14-system--utilities)
15. [Admin Dashboard](#15-admin-dashboard)

---

## 1. API Overview & Standards

### Base Information

- **Protocol**: HTTPS (recommended), HTTP (development only)
- **Authentication**: JWT Bearer Token
- **Content-Type**: `application/json`
- **Character Encoding**: UTF-8

### Pagination Standards

- **Default**: 20 items per page
- **Maximum**: 100 items per page
- **Query Parameters**:
  - `skip`: Number of items to skip (default: 0)
  - `limit`: Maximum items to return (default: 20, max: 100)

### Response Formats

#### Success Response

```json
{
  "status": "success",
  "data": {},
  "message": "Optional success message"
}
```

#### Error Response

```json
{
  "status": "error",
  "error": "User-friendly error message",
  "detail": "Technical details (development only)"
}
```

### HTTP Status Codes

- `200`: Successful GET/PUT/PATCH request
- `201`: Resource created successfully
- `204`: Successful DELETE (no content)
- `400`: Bad request (validation error)
- `401`: Unauthorized (invalid/missing token)
- `403`: Forbidden (insufficient permissions)
- `404`: Resource not found
- `409`: Conflict (duplicate resource)
- `422`: Unprocessable entity
- `429`: Too many requests (rate limit)
- `500`: Internal server error

### References Between Records

A field that names another record (`condition_id` on treatments and procedures,
`medication_id` on allergies, and the record named in a symptom link) must name a record of the
same patient. Anything else, including an id that does not exist, returns `404`. On the symptom
link routes the symptom is the one in the path; `symptom_id` in the body is ignored.

Writing symptom occurrences, symptom links, `POST /emergency-contacts/{id}/set-primary` and
`POST /medications/{id}/reminders/test` need `edit` access to the patient. With `view` access they
return `404`.

### Partial Updates

`PUT` saves only the fields in the request body. Rules that compare two fields are checked on the
saved record with the sent fields laid over it, so a request that sends one side of a rule is
checked against the saved other side. A rule is checked only when the request changes one of its
fields, so a record saved before a rule existed still accepts edits to other fields. A broken rule
returns `422` with the rule's message as the only entry in `detail`. Sending `null` clears a field,
and a comparison rule with an empty side passes. The encounter rule is the exception: an empty
`visit_time` means an all-day visit, so it still rejects hour or minute `reminder_offsets`.

| Record | Rule |
|---|---|
| Conditions | `end_date` not before `onset_date` |
| Encounters | an all-day visit (no `visit_time`) takes only whole-day `reminder_offsets` |
| Family members | `death_year` not before `birth_year`; a `death_year` needs `is_deceased` |
| Immunizations | `expiration_date` not before `date_administered` |
| Insurance | `expiration_date` after `effective_date` |
| Lab results | `completed_date` not before `ordered_date`; `ref_range_max` above `ref_range_min` |
| Medical equipment | `next_service_date` not before `last_service_date` |
| Medications | `effective_period_end` not before `effective_period_start` |
| Procedures | `date` in the future only for `scheduled`, `postponed` or `cancelled` |
| Symptoms | `resolved_date` not before `first_occurrence_date` |
| Symptom occurrences | `resolved_date` not before `occurrence_date` |
| Treatments | `end_date` not before `start_date`; `start_date` in the future only for `planned`, `on_hold` or `cancelled` |
| Treatment medications | `specific_end_date` not before `specific_start_date` |

### Rate Limiting

- Standard endpoints: 100 requests/minute
- Authentication endpoints: 10 requests/minute
- File upload endpoints: 50 requests/hour
- Search endpoints: 30 requests/minute
- System monitoring endpoints: 60 requests/minute per IP (`/system/log-level`)
- Frontend log endpoints: 600 requests/minute per IP (`/frontend-logs/log`, `/frontend-logs/error`)
- SSO sign-in: `SSO_RATE_LIMIT_ATTEMPTS` per `SSO_RATE_LIMIT_WINDOW_MINUTES` per IP,
  default 10 per 10 minutes (`/auth/sso/initiate`)
- Failed password checks: `LOGIN_MAX_FAILED_ATTEMPTS` per username from each IP
  and `LOGIN_MAX_FAILED_ATTEMPTS_PER_IP` per IP within `LOGIN_FAILED_WINDOW_MINUTES`,
  default 10 / 30 per 15 minutes (`/auth/login`, `/auth/sso/resolve-github-link`,
  `/auth/sso/resolve-conflict` with `action: "link"`).
  Only failures count. The 429 carries `error_code: login_rate_limited`
- Two-factor sign-in step: 5 attempts per ticket, and per user across tickets 10
  failed codes per 15 minutes and 30 per 24 hours (`/auth/two-factor/verify`,
  `error_code: mfa_rate_limited`)
- Two-factor settings: 10 failed password or code checks per user per 15 minutes
  (`/users/me/two-factor/*`, `error_code: two_factor_rate_limited`)
- An admin can clear a user's failed password and code counts with
  `DELETE /admin/user-management/users/{id}/sign-in-lockout` (section 15.9)
- Medical specialty creation: 20 requests/hour per **user** (`POST /medical-specialties/`)

Every rate-limited endpoint returns `429` with `Retry-After`, `X-RateLimit-Limit`,
`X-RateLimit-Remaining`, and `X-RateLimit-Reset`. Limits are enforced per process and
reset on restart, so they are abuse prevention rather than hard quotas.

---

## 2. Authentication

Base path: `/api/v1/auth`

### Sessions

Every login (password or SSO) returns the same body and sets the same HttpOnly cookie.
The JWT carries `sub`, `role`, `user_id`, `full_name`, `typ: "access"` and `sv`, the
user's session version.

- A token whose `typ` is present and not `"access"`, or that carries an `aud` claim,
  is rejected with 401 on every auth path (header, cookie, `?token=`). Tokens without
  `typ` are accepted
- A token is rejected with 401 when its `sv` (0 if absent) differs from the user's
  current `session_version`, or when the account is deactivated
- `session_version` is raised, ending every existing session, by: changing your
  password (the response sets a fresh cookie, so the current session continues), an
  admin password reset (an admin resetting their own keeps their session), and
  deactivating an account through `PUT /admin/models/user/{id}` or a bulk update.
  `session_version` is server-owned: a value sent to the admin model endpoints is
  ignored. It is also raised by turning two-factor off (by the user, by an admin with
  `DELETE /admin/user-management/users/{id}/two-factor`, or with `reset_user_mfa.py`)
  and by `POST /users/me/sessions/revoke-others`

### Check Registration Status

`GET /auth/registration-status`

- **Purpose**: Check whether self-service (password) registration is available
- **Authentication**: No
- **Success Response** (200):

```json
{
  "registration_enabled": true,
  "message": null
}
```

- Reports the **effective** answer: `false` when `ALLOW_USER_REGISTRATION` is off
  **or** `SSO_ONLY_MODE` is on, each with its own `message`. Under `SSO_ONLY_MODE`,
  `POST /auth/register` returns 403 regardless of the registration setting, so this
  endpoint must not advertise a route that refuses every caller
- Not the same field as `registration_enabled` in `GET /auth/sso/config`, which
  reports the raw setting because there it governs SSO account provisioning

### User Registration

`POST /auth/register`

- **Purpose**: Create a new user account
- **Authentication**: No
- **Request Body**:

```json
{
  "username": "johndoe",
  "email": "john@example.com",
  "password": "SecurePass123!",
  "first_name": "John",
  "last_name": "Doe"
}
```

- **Success Response** (201):

```json
{
  "id": 1,
  "username": "johndoe",
  "email": "john@example.com",
  "full_name": "John Doe",
  "role": "user",
  "created_at": "2025-10-04T10:30:00Z"
}
```

- **Error Responses**:
  - `400`: Validation failed (weak password, invalid email)
  - `401`: `ALLOW_USER_REGISTRATION=false`. Recorded as `registration_blocked`.
    (401 rather than 403 is long-standing behavior, not a typo — do not branch on
    403 alone to detect "registration unavailable")
  - `403`: `SSO_ONLY_MODE=true`. Checked first and applies regardless of the
    registration setting; recorded as `registration_blocked_sso_only`
  - `409`: Username or email already exists

### User Login

`POST /auth/login`

- **Purpose**: Authenticate and receive JWT token
- **Authentication**: No
- **Content-Type**: `application/x-www-form-urlencoded`
- **Request Body** (form data):

```
username=johndoe&password=SecurePass123!
```

- **Success Response** (200):

```json
{
  "access_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
  "token_type": "bearer",
  "session_timeout_minutes": 60,
  "must_change_password": false
}
```

- **Two-factor response** (200), when the user has two-factor on and
  `TWO_FACTOR_ENABLED` is not false. No token and no cookie; finish with
  `POST /auth/two-factor/verify`:

```json
{
  "mfa_required": true,
  "mfa_ticket": "opaque-random-string",
  "methods": ["totp", "backup_code"],
  "expires_in": 300,
  "remember_device_days": 30
}
```

- `remember_device_days` is `TWO_FACTOR_REMEMBER_DAYS`; 0 means the server does not
  offer to remember the browser
- A browser remembered for this user (see `remember_device` below) skips this step and
  gets the token straight away. The `login` activity entry then has method
  `trusted_device`, and the security log records `mfa_skipped_trusted_device`
- **Note**: The response does NOT include a user object. Use `GET /users/me` to retrieve user details after login. The `session_timeout_minutes` reflects the user's session timeout preference (or system default if not set).
- **Error Responses**:
  - `401`: Invalid credentials. Counts toward the failed-login limit
  - `403`: Password login disabled (`SSO_ONLY_MODE=true`). Returned before any
    credential check, so valid credentials are refused too. Recorded as
    `password_login_blocked_sso_only` in the security log
  - `429`: Too many failed attempts for this username or IP
    (`error_code: login_rate_limited`, `Retry-After` header). Checked before the
    password, so correct credentials are refused too until the window rolls off.
    Recorded as `login_rate_limited`

### Change Password

`POST /auth/change-password`

- **Purpose**: Update current user's password
- **Authentication**: Yes
- **Request Body**:

```json
{
  "currentPassword": "OldPass123!",
  "newPassword": "NewPass456!",
  "revokeMcpTokens": true
}
```

- `revokeMcpTokens` (optional, default `true`): also revoke the user's MCP tokens
- **Success Response** (200):

```json
{
  "message": "Password changed successfully"
}
```

- **Side effect**: ends every other session for the user. The response sets a fresh
  session cookie, so the caller stays signed in
- **Error Responses**:
  - `400`: Password validation failed (too weak, same as old)
  - `400` `current_password_incorrect` (was 401 before 2FA shipped; a 401 now always means no valid session)

### Two-Factor Sign-In

`POST /auth/two-factor/verify`

- **Purpose**: Finish a password sign-in that answered `mfa_required`
- **Authentication**: No (the `mfa_ticket` from `/auth/login`)
- **Request Body**:

```json
{
  "mfa_ticket": "opaque-random-string",
  "code": "123456",
  "method": "totp",
  "remember_device": false
}
```

- `remember_device` (optional, default false): after the code is accepted, also set
  the `medapp_trusted_device_<user id>` cookie (HttpOnly, same path and domain as the
  session cookie, lasting `TWO_FACTOR_REMEMBER_DAYS`) so this browser's next password
  sign-ins skip the code. Each user has their own cookie, so people sharing a browser
  do not replace each other's.
  Ignored when `TWO_FACTOR_REMEMBER_DAYS=0`. A failure to remember never fails the
  sign-in. The cookie is not a session: it is only read by `/auth/login`, and only
  for the user it was issued to
- `method` is `totp` (6-digit authenticator code; the previous and next 30-second
  codes are also accepted) or `backup_code` (`XXXX-XXXX`; case, spaces and hyphens
  are ignored)
- **Success Response** (200): the same body and cookie as `/auth/login`. After a
  backup code the body also has `backup_codes_remaining`
- The ticket is not a session token: it is rejected everywhere else. It lasts 5
  minutes, allows 5 attempts, and is gone after a successful sign-in or a restart
- A user has one ticket at a time: signing in with the password again replaces the
  earlier ticket
- Anything that ends the user's sessions (password change, sign out other sessions,
  two-factor turned off or reset) also ends the ticket
- Each authenticator code and backup code works once; a second use is refused with
  its own code (below) and counts as a failed attempt
- If the operator turned two-factor off (`TWO_FACTOR_ENABLED=false`) between the two
  steps, the sign-in completes
- **Error Responses**:
  - `401` `mfa_ticket_invalid`: unknown, expired, used up, replaced, ended with the
    user's sessions, or the user was deleted. Sign in with the password again
  - `401` `mfa_code_invalid`: wrong code
  - `401` `mfa_code_reused`: an authenticator code from a step already used; wait for
    the next one
  - `401` `mfa_backup_code_reused`: a backup code already used
  - Each of these three carries `data`: `{"attempts_remaining": n, "after_last":
    "wait" | "sign_in_again"}`. `attempts_remaining` is the lower of the ticket's tries
    and the rate limits'; `after_last` is `sign_in_again` when the ticket runs out
    first, else `wait` (the next failure after the last is a `429`)
  - `401` `mfa_secret_unavailable`: the stored secret cannot be decrypted (usually a
    changed `SECRET_KEY`); the ticket stays valid for a backup code
  - `401` `account_deactivated`
  - `403` `sso_only_password_login_disabled`
  - `429` `mfa_rate_limited`, with `Retry-After`; the ticket is not used up

---

## 3. SSO Authentication

Base path: `/api/v1/auth/sso`

**Supported Providers**: Google, GitHub, OIDC, Authentik, Authelia, Keycloak

### Get SSO Configuration

`GET /auth/sso/config`

- **Purpose**: Check SSO availability and configuration
- **Authentication**: No
- **Success Response** (200):

```json
{
  "enabled": true,
  "provider_type": "google",
  "registration_enabled": true,
  "sso_only": false,
  "auto_redirect": false
}
```

- `sso_only` — `SSO_ONLY_MODE`. `POST /auth/login` and `POST /auth/register` are
  refused server-side with `403`, before any credential check. The web UI reads this
  field and hides the password form, leaving the SSO button and a notice. `?local=1`
  does **not** bring the form back — it suppresses the auto-redirect and nothing else,
  and the server refuses those credentials regardless
- `auto_redirect` — `SSO_AUTO_REDIRECT`. The web UI sends an unauthenticated visitor
  arriving at `/login` straight to the provider through `POST /auth/sso/initiate`,
  with no button to click. A `?local=1` or any `reason=` on the login URL suppresses
  it, which is what stops a sign-out from bouncing back into a provider that still
  holds its session. The backend behaves identically whether the flag is set or not
  (beyond refusing to boot when it is set without `SSO_ENABLED`) — for the API this
  field is advertisement only
- `registration_enabled` — the raw `ALLOW_USER_REGISTRATION` setting, which **in
  this payload** governs whether SSO may provision new accounts. `SSO_ONLY_MODE`
  does not disable that, so this field is unaffected by it. The different question
  "can someone register with a password" is answered by
  `GET /auth/registration-status`, which does fold `SSO_ONLY_MODE` in and reports
  `false` under it
- This endpoint does not degrade to a fallback payload on error. Reporting
  `enabled: false, sso_only: false` would be indistinguishable from "SSO is
  genuinely off", which under `SSO_ONLY_MODE` strands the caller — no SSO button,
  and a password form the server refuses. A failure is a `500`, which a client can
  tell apart and retry

### Initiate SSO Login

`POST /auth/sso/initiate`

- **Purpose**: Start SSO authentication flow
- **Authentication**: No
- **Rate Limited**: yes — `SSO_RATE_LIMIT_ATTEMPTS` per client IP per
  `SSO_RATE_LIMIT_WINDOW_MINUTES` (defaults: 30 per 10 minutes)
- **Query Parameters**:
  - `return_url` (string, optional): where to send the user after authentication.
    Must be a **root-relative internal path** (`/patients/42`,
    `/lab-results?status=open`). Stored against the state token and echoed back by
    `/auth/sso/callback`. An empty value (`?return_url=`) is treated as absent, not
    as invalid, so a client may send the parameter unconditionally; the callback
    reports `null` for it
- **Error Response** (400): `return_url` is present, non-empty, and not a
  root-relative internal path.
  Absolute (`https://evil.example`), protocol-relative (`//evil.example`,
  `/\evil.example`), and non-root-relative (`../admin`) values are all refused, and
  no state entry is created. The value never reaches the state store, so any
  consumer of `return_url` inherits the guarantee. Recorded as
  `sso_return_url_rejected`. Checked after the rate limit
- **Error Response** (429): rate limit exceeded. Carries `Retry-After`,
  `X-RateLimit-Limit`, `X-RateLimit-Remaining`, `X-RateLimit-Reset`, and
  `X-Error-Code: sso_rate_limited` — branch on the status or `X-Error-Code`, not on
  the message text. A rate-limited request creates no server-side state entry.
- **Success Response** (200):

```json
{
  "authorization_url": "https://accounts.google.com/o/oauth2/v2/auth?...",
  "state": "random_state_token"
}
```

### SSO Callback

`POST /auth/sso/callback`

- **Purpose**: Complete SSO authentication
- **Authentication**: No
- **Request Body**:

```json
{
  "code": "authorization_code_from_provider",
  "state": "state_token_from_initiate"
}
```

- **Success Response** (200):

```json
{
  "access_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
  "token_type": "bearer",
  "session_timeout_minutes": 60,
  "user": {
    "id": 1,
    "username": "john.doe",
    "email": "john@example.com",
    "full_name": "John Doe",
    "role": "user",
    "auth_method": "google_sso"
  },
  "is_new_user": false,
  "must_change_password": false,
  "return_url": "/patients/42"
}
```

- **`return_url`**: the `return_url` that `/auth/sso/initiate` was given for this
  flow, carried through the server-side state entry, or `null` if none was supplied.
  Provided so a client can restore a deep link without relying on `sessionStorage`
  (which is unavailable in private browsing). No client consumes it yet.

- **`must_change_password`**: when `true`, the client must route the user to the
  forced password change flow — every other endpoint returns 403 until it completes.
  Accounts with `auth_method: "sso"` never see `true` here: their password is a
  discarded random token, so a forced change is unsatisfiable and the flag is cleared
  on login (audited as `sso_forced_password_change_cleared`). `hybrid` accounts, which
  have a real local password, do see `true`.
  The same field is returned by `/auth/sso/resolve-conflict` and
  `/auth/sso/resolve-github-link`.

- **Conflict Response** (200):

```json
{
  "conflict": true,
  "temp_token": "temporary_token_for_resolution",
  "existing_email": "john@example.com",
  "sso_provider": "google"
}
```

### Resolve Account Conflict

`POST /auth/sso/resolve-conflict`

- **Purpose**: Handle SSO email conflicts with existing accounts
- **Authentication**: No
- **Request Body**:

```json
{
  "temp_token": "temporary_token",
  "action": "link",
  "preference": "auto_link",
  "password": "existing account password",
  "code": "123456"
}
```

- **Actions**:
  - `link`: Link SSO to existing account. Needs `password` (the existing account's), and
    `code` (an authenticator or backup code) when that account has two-factor enrolled,
    even while `TWO_FACTOR_ENABLED=false`. The preference is saved only when the link succeeds
  - `create_separate`: Create new account with different email. Needs no password and
    changes nothing on the existing account
- **Preferences**:
  - `auto_link`: Link later logins without the prompt, when the provider marks the email verified
  - `create_separate`: Always create separate accounts
  - `always_ask`: Prompt user each time
- **Error Responses**:
  - `400` `invalid_credentials`: missing or wrong password. The token stays valid
  - `400` `sso_link_code_required`: the password was right and the account has two-factor
    enrolled; send it again with `code`
  - `400` `mfa_code_invalid`, `mfa_code_reused`, `mfa_backup_code_reused`
  - `400` `mfa_secret_unavailable`: the server cannot read the stored authenticator secret;
    a backup code still works. Not counted as a failed attempt
  - `400` `sso_conflict_token_invalid`, `sso_conflict_token_expired`
  - `401` `account_deactivated`: the password was right but the account is deactivated.
    Nothing is linked
  - `429` `login_rate_limited` (wrong passwords), `mfa_rate_limited` (wrong codes, counted
    with the two-factor sign-in step)
- Wrong passwords and codes are recorded as failed sign-ins, with the same lockout alert
  as the two-factor sign-in step. A link made with a backup code sends the owner the
  backup-code-used notification

The callback returns `400` `sso_link_needs_admin` instead of a conflict when the matched
account has no usable password (`auth_method: "sso"`) and the email is not verified: nobody
can prove ownership, so an administrator must set a password first. An account linked under
a previous `SSO_PROVIDER_TYPE` keeps that link until a new one is made, so switching the
provider back restores sign-in. A verified email moves that link, or any link to another
subject, to the new identity without a prompt. A deactivated account's link is never changed,
and the callback answers `401` `account_deactivated`.

### GitHub Manual Linking

`POST /auth/sso/resolve-github-link`

- **Purpose**: Link GitHub account by verifying password
- **Authentication**: No
- **Request Body**:

```json
{
  "temp_token": "temporary_token",
  "username": "johndoe",
  "password": "password",
  "code": "123456"
}
```

- **Success Response** (200): links the GitHub account and signs in, as `/auth/sso/callback`
- **Error Responses**:
  - `400` `invalid_credentials`, `sso_github_token_invalid`, `sso_github_token_expired`
  - `400` `sso_link_code_required`: the account has two-factor enrolled (even while
    `TWO_FACTOR_ENABLED=false`). A linked GitHub account signs in without the code, so
    creating the link needs one; send it again with `code`. Nothing is linked
  - `400` `mfa_code_invalid`, `mfa_code_reused`, `mfa_backup_code_reused`
  - `400` `mfa_secret_unavailable`, as for `/auth/sso/resolve-conflict`
  - `401` `account_deactivated`: the password was right but the account is deactivated.
    Nothing is linked
  - `429` `login_rate_limited`, `mfa_rate_limited`

### Test SSO Connection

`POST /auth/sso/test-connection`

- **Purpose**: Test SSO provider connectivity
- **Authentication**: Yes — admin role required. Each call makes the server perform an
  outbound token exchange against the configured IdP and can echo provider
  configuration detail, so it is not reachable anonymously.
- **Success Response** (200):

```json
{
  "success": true,
  "message": "Successfully connected to provider"
}
```

---

## 4. User Management

Base path: `/api/v1/users`

### Get Current User

`GET /users/me`

- **Purpose**: Retrieve authenticated user's profile
- **Authentication**: Yes
- **Success Response** (200):

```json
{
  "id": 1,
  "username": "johndoe",
  "email": "john@example.com",
  "first_name": "John",
  "last_name": "Doe",
  "full_name": "John Doe",
  "role": "user",
  "auth_method": "local",
  "created_at": "2025-01-01T00:00:00Z"
}
```

### Update Current User

`PUT /users/me`

- **Purpose**: Update user profile information
- **Authentication**: Yes
- **Request Body**:

```json
{
  "first_name": "John",
  "last_name": "Doe",
  "email": "newemail@example.com"
}
```

- **Success Response** (200): Updated user object

### Delete User Account

`DELETE /users/me`

- **Purpose**: Permanently delete user account and ALL associated data
- **Authentication**: Yes
- **Warning**: Deletes user, patient record, and all medical data (medications, lab results, etc.)
- **Note**: Also removes the attachments of those records (see [Deleting the Parent Record](#deleting-the-parent-record))
- **Success Response** (200):

```json
{
  "message": "Account and all associated data deleted successfully",
  "deleted_user_id": 1,
  "deleted_patient_id": 1,
  "deletion_summary": {
    "medications": 10,
    "lab_results": 5,
    "allergies": 2,
    "conditions": 3
  }
}
```

- **Error Responses**:
  - `400`: Cannot delete last admin user
  - `404`: User not found

### Two-Factor Settings

All need a session. Codes, secrets and tickets are never logged. Every change is
recorded in the activity log (`two_factor_enabled`, `two_factor_disabled`,
`backup_codes_regenerated`).

`GET /users/me/two-factor`

```json
{
  "totp_enabled": false,
  "backup_codes_remaining": 0,
  "enrollment_allowed": true,
  "blocked_reason": null
}
```

- `blocked_reason`: `disabled_by_operator` (`TWO_FACTOR_ENABLED=false`),
  `sso_only_mode`, `sso_account` (no local password), or
  `secret_key_not_configured` (the server generated its `SECRET_KEY`)

`POST /users/me/two-factor/totp/setup` `{"current_password": "..."}`

- Returns `{"secret", "otpauth_uri"}` for the authenticator app. Nothing changes at
  sign-in until confirmed; calling it again replaces the pending secret
- `400` `current_password_incorrect`; `403` `two_factor_enrollment_blocked`;
  `409` `two_factor_already_enabled`; `429` `two_factor_rate_limited`

`POST /users/me/two-factor/totp/confirm` `{"code": "123456"}`

- Turns two-factor on and returns `{"backup_codes": [10 codes]}`, shown only this once.
  The confirming code cannot be reused to sign in. Ends every other session; the
  response sets a fresh cookie
- `400` `mfa_code_invalid`; `403` `two_factor_enrollment_blocked`;
  `409` `two_factor_already_enabled` or `two_factor_setup_not_started`; `429`

`POST /users/me/two-factor/disable` `{"current_password": "...", "code": "..."}`

- `code` is an authenticator code or a backup code. Deletes the secret and backup
  codes and ends every other session; the response sets a fresh cookie. Allowed while
  `TWO_FACTOR_ENABLED=false`
- `400` `current_password_incorrect`, `mfa_code_invalid`, `mfa_code_reused` or
  `mfa_backup_code_reused`; `409` `two_factor_not_enabled`; `429`
- Every `400` refusal on these settings endpoints (including setup and confirm) carries
  `data`: `{"attempts_remaining": n, "after_last": "wait"}`, the tries left before the
  shared settings limit returns `429`

`POST /users/me/two-factor/backup-codes/regenerate` `{"current_password": "...", "code": "..."}`

- Returns `{"backup_codes": [...]}`; the old codes stop working. Errors as for disable

`GET /users/me/two-factor/trusted-devices`

- Browsers that currently skip the code step, most recently used first:
  `[{"id", "user_agent", "created_at", "last_used_at", "expires_at"}]`. `expires_at`
  is when trust actually ends: the stored expiry or `created_at` plus the current
  `TWO_FACTOR_REMEMBER_DAYS`, whichever is earlier
- A device stops being trusted when it expires, when `TWO_FACTOR_REMEMBER_DAYS` is
  shortened below its age or set to 0, and whenever the user's `session_version` is
  raised (password change, sign out other sessions, two-factor turned off or reset,
  deactivation). Turning two-factor off also deletes them

`DELETE /users/me/two-factor/trusted-devices/{id}`

- `204`; that browser asks for a code at its next sign-in. `404` when the device is
  not the caller's. Recorded as `trusted_device_removed` in the security log

`DELETE /users/me/two-factor/trusted-devices`

- `204`; every browser asks for a code at its next sign-in. Recorded as
  `trusted_devices_cleared` in the security log

### Sign Out Other Sessions

`POST /users/me/sessions/revoke-others`

- **Authentication**: Yes
- Ends every other session of the caller; the response sets a fresh cookie so this
  one continues. Recorded as `sessions_revoked`, and sends the `sessions_revoked`
  notification. Remembered browsers, this one included, ask for a code again
- Also revokes every MCP token of the caller

### Get User Preferences

`GET /users/me/preferences`

- **Purpose**: Retrieve user preferences/settings
- **Authentication**: Yes
- **Success Response** (200):

```json
{
  "user_id": 1,
  "theme": "light",
  "notifications_enabled": true,
  "language": "en"
}
```

- **Note**: `language` is `null` until the user explicitly picks one. Clients should
  fall back to browser detection in that case and may persist the detected code with a
  `PUT`; an explicit `"en"` is a real choice and overrides detection.
- **Note**: `paperless_connection_verified` and `papra_connection_verified` are read-only
  booleans. They become `true` when a connection test succeeds against the saved URL, or
  when the URL is saved after a successful test of that same URL, and reset to `false`
  when a save changes the URL to one that has not been tested. Clients use them to decide
  whether Paperless-ngx or Papra can be chosen as the default storage location. They are
  ignored if sent in a `PUT`.
- **Note**: `paperless_auth_method` is the Paperless-ngx authentication method in effect
  (`token` or `basic_auth`). It is the user's saved choice, or, if they never chose one,
  the first method that has saved credentials, else `token`. It is saved through
  `PUT /paperless/settings`, not this endpoint.

### Update User Preferences

`PUT /users/me/preferences`

- **Purpose**: Update user preferences
- **Authentication**: Yes
- **Request Body**:

```json
{
  "theme": "dark",
  "notifications_enabled": false,
  "blood_donation_intervals": {
    "whole_blood": 84,
    "plasma": 7
  },
  "hemoglobin_unit": "mmol_l"
}
```

- **Note**: `blood_donation_intervals` overrides the minimum days between donations
  per donation type (`whole_blood`, `plasma`, `platelets`, `double_red_cells`). Values
  must be integers from 1 to 365; unknown types or malformed values are rejected with
  `422`. An empty object resets all types to their defaults.
- **Note**: `hemoglobin_unit` (`g_dl`, `g_l` or `mmol_l`; `null` means `g_dl`) is the unit
  blood donation hemoglobin is entered and shown in. Values are always stored in g/dL.

---

## 5. Patient Management

Base path: `/api/v1/patients`

### Get My Patient Record

`GET /patients/me`

- **Purpose**: Retrieve current user's patient record
- **Authentication**: Yes
- **Success Response** (200):

```json
{
  "id": 1,
  "owner_user_id": 1,
  "first_name": "John",
  "last_name": "Doe",
  "birth_date": "1990-01-15",
  "gender": "male",
  "address": "123 Main St, City, State 12345",
  "phone_number": "+1234567890",
  "created_at": "2025-01-01T00:00:00Z"
}
```

- **Error Responses**:
  - `404`: Patient record not found

### Create My Patient Record

`POST /patients/me`

- **Purpose**: Create patient record for current user
- **Authentication**: Yes
- **Request Body**:

```json
{
  "first_name": "John",
  "last_name": "Doe",
  "birth_date": "1990-01-15",
  "gender": "male",
  "address": "123 Main St, City, State 12345",
  "blood_type": "O+",
  "height": 70,
  "weight": 165,
  "physician_id": 5
}
```

- **Note**: Height in inches, weight in pounds
- **Success Response** (201): Created patient object
- **Error Responses**:
  - `400`: Patient record already exists
  - `422`: A required field is missing or a value breaks the [profile rules](#profile-rules)

### Update My Patient Record

`PUT /patients/me`

- **Purpose**: Update current user's patient record
- **Authentication**: Yes
- **Request Body**: All fields optional. `null` or an empty string for `first_name`, `last_name` or
  `birth_date` is ignored. Values follow the [profile rules](#profile-rules).

```json
{
  "first_name": "Jonathan",
  "address": "456 New Address"
}
```

- **Success Response** (200): Updated patient object

### Delete My Patient Record

`DELETE /patients/me`

- **Purpose**: Delete patient record and ALL medical data
- **Authentication**: Yes
- **Warning**: Cascades to medications, lab results, allergies, conditions, procedures, treatments, encounters, vitals, immunizations
- **Note**: The patient's activity history is kept, with `patient_id` set to null
- **Success Response** (200):

```json
{
  "message": "Patient record and all associated medical records deleted successfully"
}
```

### Get Patient Medications

`GET /patients/{patient_id}/medications`

- **Purpose**: Get all medications for a specific patient
- **Authentication**: Yes (must have access to patient)
- **Path Parameters**:
  - `patient_id` (integer): Patient ID
- **Query Parameters**:
  - `skip` (integer, default: 0): Pagination offset
  - `limit` (integer, default: 100, max: 100): Items per page
  - `active_only` (boolean, default: false): Only active medications
- **Success Response** (200): Array of medication objects with practitioner and pharmacy details

### Create Patient Medication

`POST /patients/{patient_id}/medications`

- **Purpose**: Create new medication for a patient
- **Authentication**: Yes (owner, or an `edit`/`full` share; a `view` share gets `403`)
- **Request Body**: See Medications section below; `patient_id` is taken from the path
- **Note**: Writes an activity-log entry, like `POST /medications/`

### Get Patient Conditions

`GET /patients/{patient_id}/conditions`

- **Purpose**: Get all medical conditions for a patient
- **Authentication**: Yes

### Get Patient Allergies

`GET /patients/{patient_id}/allergies`

- **Purpose**: Get all allergies for a patient
- **Authentication**: Yes

### Get Patient Immunizations

`GET /patients/{patient_id}/immunizations`

- **Purpose**: Get all immunizations for a patient
- **Authentication**: Yes

### Get Patient Procedures

`GET /patients/{patient_id}/procedures`

- **Purpose**: Get all procedures for a patient
- **Authentication**: Yes

### Get Patient Treatments

`GET /patients/{patient_id}/treatments`

- **Purpose**: Get all treatments for a patient
- **Authentication**: Yes

### Get Patient Lab Results

`GET /patients/{patient_id}/lab-results`

- **Purpose**: Get all lab results for a patient
- **Authentication**: Yes

### Get Patient Encounters

`GET /patients/{patient_id}/encounters`

- **Purpose**: Get all encounters (visits) for a patient
- **Authentication**: Yes

### Get Recent Activity

`GET /patients/me/recent-activity`

- **Purpose**: Get recent medical-related activities
- **Authentication**: Yes
- **Query Parameters**:
  - `limit` (integer, default: 10, max: 100): Number of activities
- **Success Response** (200):

```json
[
  {
    "id": 1,
    "model_name": "Medication",
    "action": "created",
    "description": "Created Medication: Aspirin 100mg",
    "timestamp": "2025-10-04T10:30:00Z"
  }
]
```

Entries an agent only read (`actor_type` `mcp`, action `viewed`) are left out of this list, of `GET /patients/recent-activity/` and of `GET /admin/dashboard/recent-activity`; they are in the Audit Log. An entry an agent made (AI access, MCP) also carries `actor_type` (`mcp`; null for a person's entry), `agent_token_name` and `agent_client`. `GET /patients/recent-activity/`, which the Dashboard uses and which also takes `patient_id`, gives the token and client names only on the caller's own entries. It also lists other users' entries on a patient the caller can see, and those carry `actor_type` alone, because a token's name is private to its owner.

### Get Dashboard Statistics

`GET /patients/me/dashboard-stats`

- **Purpose**: Get comprehensive medical record statistics
- **Authentication**: Yes
- **Query Parameters**:
  - `patient_id` (integer, optional): Specific patient for Phase 1 patient switching
- **Success Response** (200):

```json
{
  "patient_id": 1,
  "total_records": 45,
  "active_medications": 3,
  "total_lab_results": 10,
  "total_procedures": 5,
  "total_treatments": 2,
  "total_conditions": 4,
  "total_allergies": 3,
  "total_immunizations": 8,
  "total_encounters": 12,
  "total_vitals": 20
}
```

### Upload Patient Photo

`POST /patients/{patient_id}/photo`

- **Purpose**: Upload patient profile photo
- **Authentication**: Yes (must have write access)
- **Content-Type**: `multipart/form-data`
- **Request Body**:
  - `file`: Image file (JPEG, PNG, GIF, BMP)
- **File Restrictions**:
  - Max size: 15MB
  - Accepted types: image/jpeg, image/png, image/gif, image/bmp
- **Success Response** (201):

```json
{
  "id": 1,
  "patient_id": 1,
  "filename": "patient_1_photo.jpg",
  "file_size": 245678,
  "uploaded_at": "2025-10-04T10:30:00Z"
}
```

### Get Patient Photo

`GET /patients/{patient_id}/photo`

- **Purpose**: Get patient photo file
- **Authentication**: Yes
- **Success Response** (200): Image file (image/jpeg)
- **Headers**:
  - `Cache-Control: max-age=3600`

### Get Patient Photo Info

`GET /patients/{patient_id}/photo/info`

- **Purpose**: Get photo metadata without downloading file
- **Authentication**: Yes
- **Success Response** (200): Photo metadata object

### Delete Patient Photo

`DELETE /patients/{patient_id}/photo`

- **Purpose**: Delete patient photo
- **Authentication**: Yes (must be owner)
- **Success Response** (204): No content

### 5.1 Multi-Patient Management (V1)

Base path: `/api/v1/patient-management`

**Purpose**: Netflix-style patient switching for managing multiple patient records

#### Profile Rules

Apply to create and update, on both `/patient-management/` and `/patients/me`. Text is trimmed.

| Field | Rule |
|-------|------|
| `first_name`, `last_name` | 1 to 100 characters, stored as typed |
| `birth_date` | Not in the future, not more than 150 years ago |
| `gender` | `M`, `F`, `MALE`, `FEMALE`, `OTHER`, `U` or `UNKNOWN` |
| `address` | 5 to 500 characters |
| `blood_type` | `A+`, `A-`, `B+`, `B-`, `AB+`, `AB-`, `O+` or `O-` |
| `height` | 11.8 to 108 inches |
| `weight` | 1 to 992.1 pounds |
| `physician_id` | Positive integer referring to an existing practitioner |
| `relationship_to_self` | Up to 30 characters |

A value that breaks a rule is refused with 422. An empty optional field is stored as `null`.

#### Create Patient

`POST /patient-management/`

- **Purpose**: Create a new patient record (for managing family members, dependents, etc.)
- **Request Body**:

```json
{
  "first_name": "Jane",
  "last_name": "Doe",
  "birth_date": "2010-05-20",
  "gender": "female",
  "blood_type": "A+",
  "height": 60,
  "weight": 85,
  "address": "123 Main St",
  "physician_id": 3,
  "is_self_record": false
}
```

- **Success Response** (201): Created patient object
- **Error Responses**: 400 if `physician_id` refers to a practitioner that does not exist; 422 if
  `physician_id` is not a positive integer

#### List All Patients

`GET /patient-management/`

- **Purpose**: Get all accessible patients (owned + shared with user)
- **Query Parameters**:
  - `skip`: Pagination offset
  - `limit`: Max items
  - `include_shared`: Include patients shared with user (default: true)
- **Success Response** (200):

```json
{
  "patients": [...],
  "total": 5,
  "owned_count": 3,
  "shared_count": 2
}
```

#### Get Patient by ID

`GET /patient-management/{patient_id}`

- **Purpose**: Get specific patient details
- **Success Response** (200): Patient object

#### Update Patient

`PUT /patient-management/{patient_id}`

- **Purpose**: Update patient information
- **Request Body**: Same as create (all fields optional)
- **Partial update semantics**: An omitted field is left unchanged. An explicit `null` clears the field, which
  is how a nullable field such as `physician_id`, `address`, `blood_type`, `gender`, `height`, `weight`, or
  `relationship_to_self` is unset. `null` for `first_name`, `last_name`, or `birth_date` is ignored, since
  those columns are NOT NULL.
- **Success Response** (200): Updated patient object
- **Error Responses**: 400 if `physician_id` refers to a practitioner that does not exist; 422 if a value
  breaks the [profile rules](#profile-rules) (to unassign a physician use `null`, not `0`)

#### Delete Patient

`DELETE /patient-management/{patient_id}`

- **Purpose**: Delete a patient record
- **Note**: Cannot delete if it's the last remaining patient
- **Note**: Also removes the attachments of the patient's records (see [Deleting the Parent Record](#deleting-the-parent-record))
- **Success Response** (200): `{"message": "Patient deleted successfully"}`

#### List Owned Patients

`GET /patient-management/owned/list`

- **Purpose**: Get only patients owned by current user
- **Success Response** (200): Array of owned patient objects

#### Get Self Record

`GET /patient-management/self-record`

- **Purpose**: Get the user's own patient record (is_self_record=true)
- **Success Response** (200): Patient object or null

#### Switch Active Patient

`POST /patient-management/switch`

- **Purpose**: Switch the currently active patient context
- **Request Body**:

```json
{
  "patient_id": 3
}
```

- **Success Response** (200): New active patient object
- **Use Case**: Switch between managing different family members

#### Get Current Active Patient

`GET /patient-management/active/current`

- **Purpose**: Get the currently active patient
- **Success Response** (200): Active patient object or null

#### Get Patient Statistics

`GET /patient-management/stats`

- **Purpose**: Get statistics about accessible patients
- **Success Response** (200):

```json
{
  "total_patients": 5,
  "owned_patients": 3,
  "shared_patients": 2,
  "self_record_exists": true
}
```

---

## 6. Medical Records

### 6.1 Medications

Base path: `/api/v1/medications`

#### Create Medication

`POST /medications/`

- **Authentication**: Yes
- **Request Body**:

```json
{
  "patient_id": 1,
  "medication_name": "Aspirin",
  "dosage": "100mg",
  "frequency": "Once daily",
  "route": "oral",
  "indication": "Pain relief",
  "effective_period_start": "2025-01-01",
  "effective_period_end": "2025-12-31",
  "status": "active",
  "practitioner_id": 5,
  "pharmacy_id": 3,
  "reminder_enabled": true,
  "reminder_times": ["08:00", "20:00"]
}
```

- **Route values**: `oral`, `injection`, `topical`, `intravenous`, `intramuscular`, `subcutaneous`, `inhalation`, `nasal`, `rectal`, `sublingual`, `aural`
- **Status values**: `active`, `stopped`, `on-hold`, `completed`, `cancelled`
- **Reminder fields**: `reminder_enabled` defaults to `false`. `reminder_times` are facility-local `"HH:MM"` strings (max 12, no duplicates, sorted on save). Reminders fire only while the medication is `active` and the current date falls within `effective_period_start`/`effective_period_end` (inclusive on both ends). Delivery uses the patient owner's enabled notification channels for the `medication_reminder_due` event.
- **Success Response** (201): Medication object with relations

#### List Medications

`GET /medications/`

- **Authentication**: Yes
- **Query Parameters**:
  - `skip` (integer, default: 0)
  - `limit` (integer, default: 100, max: 100)
  - `name` (string, optional): Filter by medication name
  - `tags` (array, optional): Filter by tags
  - `tag_match_all` (boolean, default: false): Match ALL tags vs ANY tag
- **Success Response** (200): Array of medications with practitioner, pharmacy, condition details

#### Get Medication

`GET /medications/{medication_id}`

- **Authentication**: Yes
- **Success Response** (200): Single medication with relations

#### Update Medication

`PUT /medications/{medication_id}`

- **Authentication**: Yes
- **Request Body**: Same as create, all fields optional

#### Delete Medication

`DELETE /medications/{medication_id}`

- **Authentication**: Yes
- **Success Response** (204): No content

#### Get Patient Medications (Active Only)

`GET /medications/patient/{patient_id}?active_only=true`

- **Query Parameters**:
  - `active_only` (boolean): Filter only active medications

#### Send Test Reminder

`POST /medications/{medication_id}/reminders/test`

- **Authentication**: Yes
- **Purpose**: Fire a one-shot test reminder for this medication to verify the patient owner's notification channel setup. Test events are flagged `is_test` and carry no scheduled time, so they are excluded from the scheduler's idempotency dedup.
- **Authorization**: Needs edit access to the medication's patient. The notification is delivered to the **patient owner's** enabled channels, not the caller's.
- **Success Response** (204): No content
- **Error Responses**:
  - `400` — Reminders are not enabled for this medication
  - `404` — Medication not found, or the caller does not have edit access to its patient
  - `422` — No notification channel is enabled for the `medication_reminder_due` event type for the patient owner

#### Get Medication Treatments

`GET /medications/{medication_id}/treatments`

- **Purpose**: Get all treatments that use a specific medication (medication profile / treatment history)
- **Authentication**: Yes
- **Success Response** (200):

```json
[
  {
    "id": 1,
    "treatment_id": 5,
    "medication_id": 12,
    "specific_dosage": "20mg",
    "specific_frequency": null,
    "specific_duration": null,
    "timing_instructions": null,
    "relevance_note": "Primary medication",
    "specific_prescriber_id": null,
    "specific_pharmacy_id": null,
    "specific_start_date": "2026-01-09",
    "specific_end_date": null,
    "treatment": {
      "id": 5,
      "treatment_name": "Cardiac Rehabilitation",
      "treatment_type": "Rehabilitation",
      "status": "active",
      "mode": "advanced",
      "start_date": "2026-01-01",
      "end_date": null,
      "condition": { "id": 2, "condition_name": "Hypertension" }
    }
  }
]
```

- Includes treatment details with condition, plus any treatment-specific overrides for this medication

#### Medication Lab Result Links

Lab results linked to a medication (the same links as
`/lab-results/{lab_result_id}/medications`, seen from the medication).

`GET /medications/{id}/lab-results`

- **Purpose**: List the lab results linked to a medication
- **Authentication**: Yes (view access to the patient)
- **Success Response** (200): Array of link objects. Links to another patient's
  lab result are never returned.

```json
[
  {
    "id": 11,
    "lab_result_id": 3,
    "medication_id": 8,
    "relevance_note": "Liver function monitoring",
    "created_at": "2026-02-01T10:00:00Z",
    "updated_at": "2026-02-01T10:00:00Z",
    "lab_result": {
      "id": 3,
      "test_name": "Liver Panel",
      "test_category": "chemistry",
      "status": "completed",
      "labs_result": "normal",
      "completed_date": "2026-02-01"
    }
  }
]
```

`POST /medications/{id}/lab-results`

- **Purpose**: Link one existing lab result to the medication
- **Authentication**: Yes (edit access to the patient)
- **Request Body**: `{"lab_result_id": 3, "relevance_note": "optional, max 500 characters"}`
- **Success Response** (200): The link object above
- **Errors**: `400` if the lab result belongs to another patient or is already linked,
  `404` if the medication or lab result does not exist

`PUT /medications/{id}/lab-results/{relationship_id}`

- **Purpose**: Update the note of a link
- **Request Body**: `{"relevance_note": "text or null"}`
- **Success Response** (200): The updated link object
- **Errors**: `400` if the link belongs to another medication, `404` if it does not exist

`DELETE /medications/{id}/lab-results/{relationship_id}`

- **Purpose**: Remove the link (neither record is deleted)
- **Success Response** (200): `{"message": "Medication lab result link deleted successfully"}`

Medication lab result links have no purpose: a request that sends one is refused with `400`.

### 6.2 Allergies

Base path: `/api/v1/allergies`

#### Create Allergy

`POST /allergies/`

- **Request Body**:

```json
{
  "patient_id": 1,
  "allergen": "Penicillin",
  "severity": "severe",
  "reaction": "Anaphylaxis",
  "diagnosed_date": "2020-05-15",
  "notes": "Confirmed by allergist"
}
```

- **Severity values**: `none`, `mild`, `moderate`, `severe`, `life-threatening`
- `reaction` is optional. Omitted or `null` on create, or `null` on update, is stored as an empty string.

#### List Allergies

`GET /allergies/`

- **Query Parameters**:
  - `severity` (string, optional): Filter by severity
  - `allergen` (string, optional): Search allergen name
  - `tags` (array, optional): Filter by tags

#### Get Active Allergies

`GET /allergies/patient/{patient_id}/active`

- **Purpose**: Get only active allergies for a patient

#### Get Critical Allergies

`GET /allergies/patient/{patient_id}/critical`

- **Purpose**: Get severe and life-threatening allergies

#### Check Allergen Conflict

`GET /allergies/patient/{patient_id}/check/{allergen}`

- **Purpose**: Check if patient has allergy to specific allergen
- **Success Response** (200):

```json
{
  "patient_id": 1,
  "allergen": "Penicillin",
  "has_allergy": true
}
```

### 6.3 Conditions

Base path: `/api/v1/conditions`

#### Create Condition

`POST /conditions/`

- **Request Body**:

```json
{
  "patient_id": 1,
  "condition_name": "Hypertension",
  "status": "active",
  "diagnosed_date": "2023-03-10",
  "practitioner_id": 5,
  "severity": "moderate",
  "notes": "Controlled with medication"
}
```

- **Status values**: `active`, `resolved`, `chronic`
- **Severity values**: `none`, `mild`, `moderate`, `severe`, `life-threatening`

#### List Conditions

`GET /conditions/`

- **Query Parameters**:
  - `status` (string, optional): Filter by status
  - `tags` (array, optional): Filter by tags
  - `tag_match_all` (boolean, default: false): Match all tags (AND) vs any tag (OR)

#### Get Conditions for Dropdown

`GET /conditions/dropdown`

- **Purpose**: Get conditions formatted for dropdown selection in forms
- **Authentication**: Yes
- **Query Parameters**:
  - `active_only` (boolean, default: false): Only return active conditions
- **Success Response** (200):

```json
[
  {
    "id": 1,
    "condition_name": "Hypertension",
    "status": "active"
  }
]
```

#### Get Condition by ID

`GET /conditions/{condition_id}`

- **Purpose**: Get condition with related information (patient, practitioner, treatments)
- **Authentication**: Yes
- **Success Response** (200): Condition object with relations

#### Update Condition

`PUT /conditions/{condition_id}`

- **Request Body**: Same as create (all fields optional)
- **Success Response** (200): Updated condition object

#### Delete Condition

`DELETE /conditions/{condition_id}`

- **Success Response** (200): `{"message": "Condition deleted successfully"}`

#### Get Active Conditions

`GET /conditions/patient/{patient_id}/active`

- **Purpose**: Get all active conditions for a patient
- **Authentication**: Yes
- **Success Response** (200): Array of active condition objects

#### Get Patient Conditions

`GET /conditions/patients/{patient_id}/conditions/`

- **Purpose**: Get all conditions for a specific patient
- **Authentication**: Yes
- **Query Parameters**: `skip`, `limit`
- **Success Response** (200): Array of condition objects

#### Condition-Medication Linking

##### Get Condition Medications

`GET /conditions/{condition_id}/medications`

- **Purpose**: List the medications linked to a condition, with the medication details
  (used by the condition's Medications card). Links to another patient's medication are
  never returned.
- **Authentication**: Yes
- **Success Response** (200):

```json
[
  {
    "id": 1,
    "condition_id": 1,
    "medication_id": 5,
    "relevance_note": "Primary treatment",
    "created_at": "2025-10-01T00:00:00Z",
    "updated_at": "2025-10-01T00:00:00Z",
    "medication": {
      "id": 5,
      "medication_name": "Lisinopril",
      "dosage": "10mg",
      "status": "active",
      "effective_period_start": "2026-01-15"
    }
  }
]
```

##### Link Medication to Condition

`POST /conditions/{condition_id}/medications`

- **Purpose**: Create a relationship between a condition and medication
- **Authentication**: Yes
- **Request Body**:

```json
{
  "medication_id": 5,
  "relevance_note": "Primary treatment for this condition"
}
```

- **Success Response** (201): Created relationship object
- **Error Responses**:
  - `400`: Relationship already exists or medication belongs to different patient
  - `404`: Condition or medication not found

##### Bulk Link Medications to Condition

`POST /conditions/{condition_id}/medications/bulk`

- **Purpose**: Create multiple condition-medication relationships at once
- **Authentication**: Yes
- **Request Body**:

```json
{
  "medication_ids": [5, 8, 12],
  "relevance_note": "Treatments for managing this condition"
}
```

- **Success Response** (200): Array of created relationship objects

```json
[
  {
    "id": 1,
    "condition_id": 1,
    "medication_id": 5,
    "relevance_note": "Treatments for managing this condition",
    "created_at": "2026-02-03T00:00:00Z",
    "updated_at": "2026-02-03T00:00:00Z"
  },
  {
    "id": 2,
    "condition_id": 1,
    "medication_id": 8,
    "relevance_note": "Treatments for managing this condition",
    "created_at": "2026-02-03T00:00:00Z",
    "updated_at": "2026-02-03T00:00:00Z"
  }
  // Note: medication_id 12 was already linked, so it was silently skipped
]
```

- **Notes**:
  - Medications that are already linked to the condition are silently skipped
  - All medications must belong to the same patient as the condition
  - `relevance_note` is optional and applies to all created relationships
- **Error Responses**:
  - `400`: Medication belongs to different patient
  - `404`: Condition or medication not found
  - `422`: Validation error (empty array, duplicate IDs, invalid IDs)

##### Update Condition-Medication Link

`PUT /conditions/{condition_id}/medications/{relationship_id}`

- **Purpose**: Update the relevance note for a condition-medication relationship
- **Authentication**: Yes
- **Request Body**:

```json
{
  "relevance_note": "Updated note about the relationship"
}
```

- **Success Response** (200): Updated relationship object

##### Remove Medication Link from Condition

`DELETE /conditions/{condition_id}/medications/{relationship_id}`

- **Purpose**: Remove the link between a condition and medication
- **Authentication**: Yes
- **Success Response** (200): `{"message": "Condition medication relationship deleted successfully"}`

##### Get Medication Conditions

`GET /conditions/medication/{medication_id}/conditions`

- **Purpose**: Get all conditions linked to a specific medication (reverse lookup).
  Links to another patient's condition are never returned.
- **Authentication**: Yes
- **Success Response** (200):

```json
[
  {
    "id": 1,
    "condition_id": 3,
    "medication_id": 5,
    "relevance_note": "Treatment for this condition",
    "created_at": "2025-10-01T00:00:00Z",
    "updated_at": "2025-10-01T00:00:00Z",
    "condition": {
      "id": 3,
      "diagnosis": "Hypertension",
      "status": "active",
      "severity": "moderate"
    }
  }
]
```

##### Condition Lab Result Links

Lab results linked to a condition (the same links as
`/lab-results/{lab_result_id}/conditions`, seen from the condition).

`GET /conditions/{id}/lab-results`

- **Purpose**: List the lab results linked to a condition
- **Authentication**: Yes (view access to the patient)
- **Success Response** (200): Array of link objects. Links to another patient's
  lab result are never returned.

```json
[
  {
    "id": 11,
    "lab_result_id": 3,
    "condition_id": 8,
    "purpose": "monitoring",
    "relevance_note": "Liver function monitoring",
    "created_at": "2026-02-01T10:00:00Z",
    "updated_at": "2026-02-01T10:00:00Z",
    "lab_result": {
      "id": 3,
      "test_name": "Liver Panel",
      "test_category": "chemistry",
      "status": "completed",
      "labs_result": "normal",
      "completed_date": "2026-02-01"
    }
  }
]
```

`POST /conditions/{id}/lab-results`

- **Purpose**: Link one existing lab result to the condition
- **Authentication**: Yes (edit access to the patient)
- **Request Body**: `{"lab_result_id": 3, "purpose": "monitoring", "relevance_note": "optional, max 500 characters"}`
  (`purpose` and `relevance_note` are optional)
- **Success Response** (200): The link object above
- **Errors**: `422` for an unknown purpose, `400` if the lab result belongs to another patient or is already linked,
  `404` if the condition or lab result does not exist

`PUT /conditions/{id}/lab-results/{relationship_id}`

- **Purpose**: Update the purpose and note of a link
- **Request Body**: `{"purpose": "outcome or null", "relevance_note": "text or null"}`. A field that is
  left out is not changed; `null` clears it.
- **Success Response** (200): The updated link object
- **Errors**: `400` if the link belongs to another condition, `404` if it does not exist

`DELETE /conditions/{id}/lab-results/{relationship_id}`

- **Purpose**: Remove the link (neither record is deleted)
- **Success Response** (200): `{"message": "Condition lab result link deleted successfully"}`

The `purpose` says why the lab result is linked: one of `baseline`, `monitoring`,
`outcome`, `safety` or `other` (case-insensitive, stored in lower case; the same values as
a treatment's lab result links). It is optional, and any other value is rejected with
`422`.


### 6.4 Immunizations

Base path: `/api/v1/immunizations`

#### Create Immunization

`POST /immunizations/`

- **Request Body**:

```json
{
  "patient_id": 1,
  "vaccine_name": "COVID-19 Vaccine",
  "vaccine_type": "mRNA",
  "dose_number": 1,
  "administration_date": "2025-01-15",
  "practitioner_id": 5,
  "lot_number": "LOT12345",
  "expiration_date": "2026-01-15",
  "site": "Left arm",
  "route": "Intramuscular",
  "notes": "No adverse reactions",
  "standardized_vaccine_who_code": "XM1NL1"
}
```

- **Optional fields**:
  - `standardized_vaccine_who_code` (string): WHO PCMT code of the standardized vaccine the user picked from the autocomplete. The backend resolves this to `standardized_vaccine_id`. Unknown codes are silently ignored (the record saves with NULL FK). Without a code, `vaccine_name` is matched by full name, then alias, then short name; a name shared by several library entries links nothing.

#### Update Immunization

`PUT /immunizations/{immunization_id}`

- **Purpose**: Update an existing immunization record. Accepts the same fields as Create (all optional on update).
- **Optional fields**:
  - `standardized_vaccine_who_code` (string or null): WHO PCMT code of the standardized vaccine the user picked from the autocomplete. The backend resolves this to `standardized_vaccine_id`. Unknown codes are silently ignored (the record saves with NULL FK). Pass explicit `null` to clear an existing link. Resending the stored `vaccine_name` without this field keeps the existing link even when that name no longer resolves (for example, a name shared by several library entries).

#### List Immunizations

`GET /immunizations/`

#### Get Upcoming Immunizations

`GET /immunizations/patient/{patient_id}/upcoming`

- **Purpose**: Get immunizations scheduled for the future

#### Get Immunization History

`GET /immunizations/patient/{patient_id}/history`

- **Purpose**: Returns immunizations enriched with disease components, suitable for the History view in the UI. Combined vaccines (e.g., DTaP) are expanded via the StandardizedVaccine library so a single record can be surfaced under each disease it covers.
- **Authentication**: Yes
- **Query Parameters**:
  - `start_date` (string, optional, ISO date): include records with `date_administered >= start_date`
  - `end_date` (string, optional, ISO date): include records with `date_administered <= end_date`
- **Success Response** (200):

```json
{
  "items": [
    {
      "id": 12,
      "patient_id": 42,
      "vaccine_name": "DTaP",
      "vaccine_trade_name": "Daptacel",
      "date_administered": "2024-03-15",
      "dose_number": 4,
      "lot_number": "ABC123",
      "ndc_number": null,
      "manufacturer": null,
      "site": null,
      "route": null,
      "expiration_date": null,
      "location": null,
      "notes": null,
      "practitioner_id": null,
      "tags": [],
      "standardized_vaccine_id": 10,
      "components": ["Diphtheria", "Tetanus", "Pertussis"],
      "is_combined": true,
      "is_library_matched": true
    }
  ],
  "diseases_index": {
    "Diphtheria": [12],
    "Tetanus": [12],
    "Pertussis": [12]
  },
  "unmatched_count": 0
}
```

- **Response fields specific to this endpoint**:
  - `components`: array of disease component names this immunization covers (empty for unmatched records)
  - `is_combined`: true if the linked vaccine is a combination vaccine
  - `is_library_matched`: true if the record was matched to a library entry, either via the `standardized_vaccine_id` FK or a case-insensitive name match (full name, then `common_names`, then `short_name`). A name shared by several entries at its highest matching tier (for example "Influenza") is matched only when those entries cover the same diseases; it is grouped by disease but not linked, so `is_combined` is false and no FK is backfilled
  - `diseases_index`: mapping of disease name → list of immunization IDs covering that disease (only populated for matched records)
  - `unmatched_count`: number of records that could not be resolved to a library entry
- **Status codes**:
  - `200` — success (including empty result)
  - `403` — patient access denied
  - `404` — patient not found

### 6.5 Vitals

Base path: `/api/v1/vitals`

#### Create Vitals Record

`POST /vitals/`

- **Authentication**: Yes
- **Request Body**:

```json
{
  "patient_id": 1,
  "recorded_date": "2025-10-04T10:30:00Z",
  "systolic_bp": 120,
  "diastolic_bp": 80,
  "heart_rate": 72,
  "temperature": 98.6,
  "weight": 165,
  "height": 70,
  "oxygen_saturation": 98,
  "respiratory_rate": 16,
  "blood_glucose": 95,
  "glucose_context": "fasting",
  "pain_scale": 0,
  "notes": "Routine checkup",
  "location": "Doctor's office",
  "device_used": "Digital thermometer",
  "practitioner_id": 5
}
```

- **Note**: Temperature stored in Fahrenheit, weight in pounds, height in inches
- **Note**: `bmi` is derived by the server from `weight` and `height` on every create and update; a sent `bmi` is accepted but ignored. It is null when either is missing or the result is outside 10-100.
- **Note**: Every vitals reading returned includes a read-only `bmi_height` (inches), the height to use for that reading's BMI: its own `height`, else the most recent height recorded up to the end of its day (heights outside 12-108 inches are skipped), else the patient profile height, else null. For a reading taken before the patient turned 18 only its own `height` or one recorded the same day is used, and heights recorded before 18 are not used for later readings. It is worked out on each request and never stored, so it can be an estimate when `height` is null.
- **Validation**:
  - Systolic BP: 60-250 mmHg
  - Diastolic BP: 30-150 mmHg
  - Heart Rate: 30-250 bpm
  - Temperature: 80-115°F
  - Pain Scale: 0-10

#### List Vitals

`GET /vitals/`

- **Authentication**: Yes
- **Query Parameters**:
  - `skip` (integer, default: 0): Pagination offset
  - `limit` (integer, default: 10000, max: 10000): Items per page
  - `vital_type` (string, optional): Filter by vital type (blood_pressure, heart_rate, temperature, weight, oxygen_saturation, blood_glucose)
  - `glucose_context` (string, optional): Filter by glucose context (fasting, before_meal, after_meal, random)
  - `start_date` (string, optional): Start date for date range filter (ISO format)
  - `end_date` (string, optional): End date for date range filter (ISO format)
  - `days` (integer, optional): Get readings from last N days
- **Success Response** (200): Array of vitals records

#### Get Vitals by ID

`GET /vitals/{vitals_id}`

- **Purpose**: Get vitals reading with related information
- **Authentication**: Yes
- **Success Response** (200): Vitals object with patient and practitioner details

#### Update Vitals

`PUT /vitals/{vitals_id}`

- **Authentication**: Yes
- **Request Body**: Same as create (all fields optional)
- **Success Response** (200): Updated vitals object
- **Error Response** (409): The reading comes from a blood donation (its `blood_donation_id` is set). Change it by updating the donation

#### Delete Vitals

`DELETE /vitals/{vitals_id}`

- **Authentication**: Yes
- **Success Response** (200): `{"message": "Vitals deleted successfully"}`
- **Error Response** (409): The reading comes from a blood donation. It is deleted with the donation, or when the donation's blood pressure and temperature are cleared

**Readings from blood donations**: saving a blood donation (`POST /blood-donations/`, `PUT /blood-donations/{donation_id}`) with a
systolic, diastolic or temperature value keeps a Vitals reading in step with it, dated to the donation
at 12:00 UTC. Responses carry its `blood_donation_id`, which is `null` for readings entered by hand and
is never accepted on create or update. A measurement that a reading entered by hand already records for
the same patient on the same UTC day, with the same value, is left out of the donation's reading. Blood
pressure is one measurement: systolic and diastolic must both match, and an empty value matches only an
empty one, so a hand-entered 130/80 does not leave out a donation's 130 with no diastolic. A donation
value outside the Vitals limits counts as empty before the comparison, while stored readings are compared
as they are. This is checked when a measurement is first added to the reading: one the reading already holds keeps
following the donation, even if a reading entered by hand now has the same value.
Blood donation responses carry the reading's id as `vitals_reading_id`, `null` when the donation has none.

#### Get Vitals Statistics

`GET /vitals/stats`

- **Purpose**: Get vitals statistics for the current user
- **Authentication**: Yes
- **Query Parameters**:
  - `patient_id` (integer, optional): Patient ID for patient switching; requires view access
- **Status codes**:
  - `403` — no view access to `patient_id`
  - `404` — `patient_id` does not exist, or the caller has no patient when it is omitted
- **Success Response** (200):

```json
{
  "total_readings": 50,
  "latest_reading_date": "2025-10-04T10:30:00Z",
  "blood_pressure_avg": {
    "systolic": 120,
    "diastolic": 80
  },
  "heart_rate_avg": 72,
  "weight_trend": "stable"
}
```

#### Get Patient Vitals (Paginated)

`GET /vitals/patient/{patient_id}/paginated`

- **Purpose**: Get paginated vitals readings with total count
- **Authentication**: Yes
- **Query Parameters**:
  - `skip` (integer, default: 0): Pagination offset
  - `limit` (integer, default: 10, max: 100): Items per page
  - `vital_type` (string, optional): Filter by vital type
  - `glucose_context` (string, optional): Filter by glucose context (fasting, before_meal, after_meal, random)
- **Success Response** (200):

```json
{
  "items": [...],
  "total": 100,
  "skip": 0,
  "limit": 10
}
```

#### Get Patient Vitals

`GET /vitals/patient/{patient_id}`

- **Purpose**: Get all vitals for a specific patient
- **Authentication**: Yes
- **Query Parameters**:
  - `skip` (integer, default: 0): Pagination offset
  - `limit` (integer, default: 10000, max: 10000): Items per page
  - `vital_type` (string, optional): Filter by vital type
  - `glucose_context` (string, optional): Filter by glucose context (fasting, before_meal, after_meal, random)
  - `days` (integer, optional): Get readings from last N days
- **Success Response** (200): Array of vitals records

#### Get Latest Vitals

`GET /vitals/patient/{patient_id}/latest`

- **Purpose**: Get most recent vital signs for a patient
- **Authentication**: Yes
- **Success Response** (200): Single vitals object
- **Error Response** (404): No vitals readings found

#### Get Patient Vitals Statistics

`GET /vitals/patient/{patient_id}/stats`

- **Purpose**: Get vitals statistics for a specific patient
- **Authentication**: Yes
- **Success Response** (200): Statistics object with averages and trends

#### Get Vitals by Date Range

`GET /vitals/patient/{patient_id}/date-range`

- **Purpose**: Get vitals readings within a specific date range
- **Authentication**: Yes
- **Query Parameters**:
  - `start_date` (datetime, required): Start date for the range
  - `end_date` (datetime, required): End date for the range
  - `skip` (integer, default: 0): Pagination offset
  - `limit` (integer, default: 10000, max: 10000): Items per page
  - `vital_type` (string, optional): Filter by vital type
  - `glucose_context` (string, optional): Filter by glucose context (fasting, before_meal, after_meal, random)
- **Success Response** (200): Array of vitals records

#### Create Patient Vitals

`POST /vitals/patient/{patient_id}/vitals/`

- **Purpose**: Create a new vitals reading for a specific patient
- **Authentication**: Yes (owner, or an `edit`/`full` share; a `view` share gets `403`)
- **Request Body**: Same as main create endpoint
- **Note**: Patient ID in URL must match patient_id in request body
- **Success Response** (200): Created vitals object

#### Preview Vitals Import

`POST /vitals/patient/{patient_id}/import/preview`

- **Purpose**: Parse a device CSV export and report which readings are new or duplicates, without saving
- **Authentication**: Yes (owner, or an `edit`/`full` share; a `view` share gets `403`)
- **Request Body** (multipart form): `device_key` (string), `file` (CSV)
- **Success Response** (200): `device_name`, `total_readings`, `preview_rows`, `duplicate_count`, `new_count`, `skipped_rows`, `errors`, `warnings`, `date_range_start`, `date_range_end`

#### Execute Vitals Import

`POST /vitals/patient/{patient_id}/import/execute`

- **Purpose**: Create vitals from a device CSV export
- **Authentication**: Yes (owner, or an `edit`/`full` share; a `view` share gets `403`)
- **Request Body** (multipart form): `device_key` (string), `skip_duplicates` (boolean, default `true`), `file` (CSV)
- **Success Response** (200): `{"imported_count", "skipped_duplicates", "errors", "total_processed"}`

#### Delete Imported Vitals for a Day

`DELETE /vitals/patient/{patient_id}/import/{import_source}/date/{date}`

- **Purpose**: Delete every vitals reading from one import source on one day (`date` is `YYYY-MM-DD`)
- **Authentication**: Yes (owner, or an `edit`/`full` share; a `view` share gets `403`)
- **Success Response** (200): `{"deleted_count": <int>}`

### 6.6 Lab Results

Base path: `/api/v1/lab-results`

#### Create Lab Result

`POST /lab-results/`

- **Authentication**: Yes
- **Request Body**:

```json
{
  "patient_id": 1,
  "test_name": "Complete Blood Count",
  "test_code": "CBC",
  "test_category": "hematology",
  "test_type": "routine",
  "facility": "LabCorp",
  "ordered_date": "2025-10-01",
  "completed_date": "2025-10-02",
  "practitioner_id": 5,
  "status": "completed",
  "labs_result": "normal",
  "notes": "Routine checkup",
  "tags": ["annual", "routine"]
}
```

- **Status values**: `ordered`, `in-progress`, `completed`, `cancelled`
- **Labs result values**: `normal`, `abnormal`, `critical`, `high`, `low`, `borderline`, `inconclusive`
- **Test category values**: `blood work`, `imaging`, `pathology`, `microbiology`, `chemistry`, `hematology`, `hepatology`, `immunology`, `genetics`, `cardiology`, `pulmonology`, `hearing`, `stomatology`, `other`
- **Test type values**: `routine`, `urgent`, `stat`, `emergency`, `follow-up`, `screening`
- **Success Response** (201): Lab result object

#### List Lab Results

`GET /lab-results/`

- **Authentication**: Yes
- **Query Parameters**:
  - `skip` (integer, default: 0): Pagination offset
  - `limit` (integer, default: 100, max: 1000): Items per page
  - `tags` (array, optional): Filter by tags
  - `tag_match_all` (boolean, default: false): Match all tags (AND) vs any tag (OR)
- **Success Response** (200): Array of lab results with practitioner and patient details

#### Get Lab Result by ID

`GET /lab-results/{lab_result_id}`

- **Purpose**: Get lab result with related data (patient, practitioner, files)
- **Authentication**: Yes
- **Success Response** (200): Lab result with relations

#### Update Lab Result

`PUT /lab-results/{lab_result_id}`

- **Authentication**: Yes
- **Request Body**: Same as create (all fields optional)
- **Success Response** (200): Updated lab result

#### Delete Lab Result

`DELETE /lab-results/{lab_result_id}`

- **Purpose**: Delete lab result and associated files
- **Authentication**: Yes
- **Success Response** (200):

```json
{
  "message": "Lab result and associated files deleted successfully",
  "files_deleted": 2,
  "files_preserved": 1
}
```

#### Get Patient Lab Results

`GET /lab-results/patient/{patient_id}`

- **Purpose**: Get all lab results for a specific patient
- **Authentication**: Yes
- **Query Parameters**: `skip`, `limit`, `tags`, `tag_match_all`
- **Success Response** (200): Array of lab results

#### Get Patient Lab Results by Code

`GET /lab-results/patient/{patient_id}/code/{code}`

- **Purpose**: Get lab results for a patient filtered by test code
- **Authentication**: Yes
- **Success Response** (200): Array of lab results

#### Get Practitioner Lab Results

`GET /lab-results/practitioner/{practitioner_id}`

- **Purpose**: Get lab results ordered by a specific practitioner (filtered to accessible patients)
- **Authentication**: Yes
- **Query Parameters**: `skip`, `limit`
- **Success Response** (200): Array of lab results

#### Search Lab Results by Code

`GET /lab-results/search/code/{code}`

- **Purpose**: Search lab results by exact test code
- **Authentication**: Yes
- **Query Parameters**: `skip`, `limit`
- **Success Response** (200): Array of matching lab results

#### Search Lab Results by Code Pattern

`GET /lab-results/search/code-pattern/{code_pattern}`

- **Purpose**: Search lab results by partial test code match
- **Authentication**: Yes
- **Query Parameters**: `skip`, `limit`
- **Success Response** (200): Array of matching lab results

#### Lab Result File Management

Current builds use the shared Entity Files subsystem for lab result attachments. See [Section 9 — Files & Attachments](#9-files--attachments) for the full reference; the lab-result-specific paths are listed here for convenience.

Base path: `/api/v1/entity-files`

##### List Lab Result Files

`GET /entity-files/lab-result/{lab_result_id}/files`

- **Purpose**: Get all files attached to a lab result
- **Authentication**: Yes
- **Success Response** (200): Array of entity file objects

##### Upload Lab Result File

`POST /entity-files/lab-result/{lab_result_id}/files`

- **Purpose**: Upload a file to a lab result
- **Authentication**: Yes
- **Content-Type**: `multipart/form-data`
- **Request Body**:
  - `file` (required): File to upload
  - `description` (optional): File description
  - `category` (optional): Category label
  - `storage_backend` (optional): Storage backend (`local`, `paperless`, `papra`)
- **Max Size**: 1GB
- **Allowed Extensions**: PDF, images, documents, medical imaging (DICOM, NIfTI), video, audio, archives
- **Permission**: `edit` on the owning patient
- **Success Response** (200): Created entity file object

##### View Lab Result File (Inline)

`GET /entity-files/files/{file_id}/view`

##### Download Lab Result File

`GET /entity-files/files/{file_id}/download`

##### Delete Lab Result File

`DELETE /entity-files/files/{file_id}`

- **Purpose**: Delete a specific file from a lab result
- **Authentication**: Yes
- **Remote storage**: For Paperless/Papra files the remote document is deleted too, except linked documents (unlinked only), documents still referenced by another record, and records marked `missing`. A record with no remote document ID (an upload still processing, or whose task failed) has nothing to remove remotely, so only the database record is deleted.
- **Success Response** (200): File operation result

> **Legacy endpoints**: Earlier builds exposed `GET|POST /lab-results/{lab_result_id}/files`, `DELETE /lab-results/{lab_result_id}/files/{file_id}`, and a `/lab-result-files/...` router. These still respond for backward compatibility but new integrations should prefer the `entity-files` endpoints above. All of them — including the `/lab-result-files/...` router — enforce the same patient-scoped access control (`view` to read, `edit` to write); list and search results are scoped to files for every patient the caller is authorized to access, including patients shared with them. Their deletes (`DELETE /lab-results/{lab_result_id}/files/{file_id}`, `DELETE /lab-result-files/{file_id}`, `DELETE /lab-result-files/lab-result/{lab_result_id}/files` and the `delete` operation of `POST /lab-result-files/batch-operation`) move the stored file to trash. If the file cannot be moved, the record is kept: the single deletes return a 500, and the batch operation and `DELETE /lab-result-files/lab-result/{lab_result_id}/files` list the file under `errors`.

> **Removed**: `POST /lab-result-files/`, `PUT /lab-result-files/{file_id}`, `POST /entity-files/{entity_type}/{entity_id}/files/pending` and `PUT /entity-files/files/{file_id}/status` accepted a client-supplied file path and were removed (GHSA-876g-4mgh-cqhf). Upload through `POST /entity-files/{entity_type}/{entity_id}/files` or `POST /lab-result-files/upload/{lab_result_id}`; the server always chooses where the file is stored. Downloads, views, deletes and exports only touch files inside `UPLOAD_DIR` or `TRASH_DIR`, and the admin model editor rejects a `file_path` outside them.

#### Lab Result Statistics

##### Get Patient Lab Result Count

`GET /lab-results/stats/patient/{patient_id}/count`

- **Purpose**: Get count of lab results for a patient
- **Authentication**: Yes
- **Success Response** (200):

```json
{
  "patient_id": 1,
  "lab_result_count": 25
}
```

##### Get Practitioner Lab Result Count

`GET /lab-results/stats/practitioner/{practitioner_id}/count`

- **Purpose**: Get count of lab results ordered by a practitioner
- **Authentication**: Yes
- **Success Response** (200):

```json
{
  "practitioner_id": 5,
  "lab_result_count": 150
}
```

##### Get Code Usage Count

`GET /lab-results/stats/code/{code}/count`

- **Purpose**: Get count of how many times a specific test code has been used
- **Authentication**: Yes
- **Success Response** (200):

```json
{
  "code": "CBC",
  "usage_count": 50
}
```

#### Lab Result - Condition Relationships

##### Get Lab Result Conditions

`GET /lab-results/{lab_result_id}/conditions`

- **Purpose**: Get all conditions linked to a lab result
- **Authentication**: Yes
- **Success Response** (200):

```json
[
  {
    "id": 1,
    "lab_result_id": 1,
    "condition_id": 3,
    "purpose": "monitoring",
    "relevance_note": "Monitoring for diabetes",
    "created_at": "2025-10-01T00:00:00Z",
    "condition": {
      "id": 3,
      "diagnosis": "Type 2 Diabetes",
      "status": "active",
      "severity": "moderate"
    }
  }
]
```

##### Link Condition to Lab Result

`POST /lab-results/{lab_result_id}/conditions`

- **Purpose**: Create a relationship between a lab result and condition
- **Authentication**: Yes
- **Request Body**:

```json
{
  "condition_id": 3,
  "purpose": "monitoring",
  "relevance_note": "Monitoring glucose levels for diabetes management"
}
```

- **Success Response** (201): Created relationship object

##### Update Lab Result-Condition Link

`PUT /lab-results/{lab_result_id}/conditions/{relationship_id}`

- **Request Body**:

```json
{
  "purpose": "outcome",
  "relevance_note": "Updated relevance note"
}
```

- **Success Response** (200): Updated relationship object
- **Errors**: `422` for an unknown purpose (see Condition Lab Result Links)

##### Remove Condition Link from Lab Result

`DELETE /lab-results/{lab_result_id}/conditions/{relationship_id}`

- **Success Response** (200): `{"message": "Lab result condition relationship deleted successfully"}`

#### Lab Result - Medication Relationships

##### Get Lab Result Medications

`GET /lab-results/{lab_result_id}/medications`

- **Purpose**: Get all medications linked to a lab result
- **Authentication**: Yes
- **Success Response** (200):

```json
[
  {
    "id": 1,
    "lab_result_id": 1,
    "medication_id": 5,
    "relevance_note": "Ordered to monitor kidney function",
    "created_at": "2025-10-01T00:00:00Z",
    "medication": {
      "id": 5,
      "medication_name": "Metformin",
      "dosage": "500mg",
      "status": "active"
    }
  }
]
```

##### Link Medication to Lab Result

`POST /lab-results/{lab_result_id}/medications`

- **Purpose**: Create a relationship between a lab result and medication
- **Authentication**: Yes
- **Request Body**:

```json
{
  "medication_id": 5,
  "relevance_note": "Ordered to monitor kidney function"
}
```

- **Success Response** (201): Created relationship object

##### Update Lab Result-Medication Link

`PUT /lab-results/{lab_result_id}/medications/{relationship_id}`

- **Request Body**:

```json
{
  "relevance_note": "Updated relevance note"
}
```

- **Success Response** (200): Updated relationship object

##### Remove Medication Link from Lab Result

`DELETE /lab-results/{lab_result_id}/medications/{relationship_id}`

- **Success Response** (200): `{"message": "Lab result medication relationship deleted successfully"}`

#### Lab Result - Procedure Relationships

##### Get Lab Result Procedures

`GET /lab-results/{lab_result_id}/procedures`

- **Purpose**: Get all procedures linked to a lab result
- **Authentication**: Yes
- **Success Response** (200):

```json
[
  {
    "id": 1,
    "lab_result_id": 1,
    "procedure_id": 8,
    "purpose": "baseline",
    "relevance_note": "Pre-operative labs for this procedure",
    "created_at": "2025-10-01T00:00:00Z",
    "procedure": {
      "id": 8,
      "procedure_name": "Colonoscopy",
      "procedure_type": "diagnostic",
      "status": "completed",
      "date": "2025-09-15"
    }
  }
]
```

##### Link Procedure to Lab Result

`POST /lab-results/{lab_result_id}/procedures`

- **Purpose**: Create a relationship between a lab result and procedure
- **Authentication**: Yes
- **Request Body**:

```json
{
  "procedure_id": 8,
  "purpose": "baseline",
  "relevance_note": "Pre-operative labs for this procedure"
}
```

- **Success Response** (201): Created relationship object

##### Update Lab Result-Procedure Link

`PUT /lab-results/{lab_result_id}/procedures/{relationship_id}`

- **Request Body**:

```json
{
  "purpose": "outcome",
  "relevance_note": "Updated relevance note"
}
```

- **Success Response** (200): Updated relationship object
- **Errors**: `422` for an unknown purpose (see Condition Lab Result Links)

##### Remove Procedure Link from Lab Result

`DELETE /lab-results/{lab_result_id}/procedures/{relationship_id}`

- **Success Response** (200): `{"message": "Lab result procedure relationship deleted successfully"}`

#### Lab Result - Treatment Relationships

Note: this reuses the same `treatment_lab_results` junction table as the existing Treatment-side `/treatments/{treatment_id}/lab-results` endpoints — these are lab-result-side endpoints for creating/managing the same relationship.

##### Get Lab Result Treatments

`GET /lab-results/{lab_result_id}/treatments`

- **Purpose**: Get all treatments linked to a lab result
- **Authentication**: Yes
- **Success Response** (200):

```json
[
  {
    "id": 1,
    "treatment_id": 12,
    "lab_result_id": 1,
    "purpose": "baseline",
    "expected_frequency": "Monthly",
    "relevance_note": "Baseline labs before starting therapy",
    "created_at": "2025-10-01T00:00:00Z",
    "treatment": {
      "id": 12,
      "treatment_name": "Insulin Therapy",
      "treatment_type": "medication management",
      "status": "active"
    }
  }
]
```

##### Link Treatment to Lab Result

`POST /lab-results/{lab_result_id}/treatments`

- **Purpose**: Create a relationship between a lab result and treatment
- **Authentication**: Yes
- **Request Body**:

```json
{
  "treatment_id": 12,
  "purpose": "baseline",
  "expected_frequency": "Monthly",
  "relevance_note": "Baseline labs before starting therapy"
}
```

- **Valid `purpose` values**: `baseline`, `monitoring`, `outcome`, `safety`, `other`
- **Success Response** (201): Created relationship object

##### Update Lab Result-Treatment Link

`PUT /lab-results/{lab_result_id}/treatments/{relationship_id}`

- **Request Body**:

```json
{
  "purpose": "monitoring",
  "expected_frequency": "Every 3 months",
  "relevance_note": "Updated relevance note"
}
```

- **Success Response** (200): Updated relationship object

##### Remove Treatment Link from Lab Result

`DELETE /lab-results/{lab_result_id}/treatments/{relationship_id}`

- **Success Response** (200): `{"message": "Lab result treatment relationship deleted successfully"}`

#### PDF OCR Extraction

`POST /lab-results/{lab_result_id}/ocr-parse`

- **Purpose**: Extract text from lab PDF using hybrid OCR approach
- **Authentication**: Yes
- **Content-Type**: `multipart/form-data`
- **Request Body**: PDF file
- **Max Size**: 15MB
- **Success Response** (200):

```json
{
  "status": "success",
  "extracted_text": "Extracted text content...",
  "metadata": {
    "method": "labcorp_parser",
    "confidence": 0.98,
    "page_count": 1,
    "char_count": 5000,
    "filename": "lab_report.pdf",
    "lab_name": "LabCorp",
    "test_count": 15,
    "test_date": "2025-10-01",
    "fallback_triggered": false,
    "native_test_count": null
  },
  "error": null
}
```

- **`method`**: `native`, `ocr`, `failed`, or `<lab>_parser` / `<lab>_parser_ocr` when a lab-specific parser matched
- **`fallback_triggered`**: `true` when the OCR fallback replaced a native parse; `native_test_count` is then the native parse's test count
- **Error Response** (400): upload validation failures (not a PDF, too large, invalid PDF header) carry a specific message. When no text could be extracted (unreadable PDF, OCR found nothing, or OCR unavailable) the response has `error_code` `pdf_extraction_failed` and a generic message; details are logged server-side only. The attempt is still recorded in the activity log
- **Note**: Returns raw text for client-side parsing. Does NOT save to database.

### Lab Test Components

Base path: `/api/v1/lab-test-components`

#### List Components For Lab Result

`GET /lab-test-components/lab-result/{lab_result_id}/components`

- **Purpose**: List all test components for a lab result
- **Authentication**: Yes
- **Query Parameters**:
  - `skip` (integer, default: 0): Pagination offset
  - `limit` (integer, default: 100, max: 1000): Items per page
  - `category` (string, optional): Filter by category
  - `status` (string, optional): Filter by status
- **Success Response** (200): Array of component objects

#### Create Test Component For Lab Result

`POST /lab-test-components/lab-result/{lab_result_id}/components`

- **Purpose**: Add a single test component to a lab result
- **Authentication**: Yes
- **Request Body**:

```json
{
  "lab_result_id": 1,
  "test_name": "White Blood Cell Count",
  "abbreviation": "WBC",
  "canonical_test_name": "White Blood Cell Count",
  "value": 7.5,
  "unit": "x10*9/L",
  "ref_range_text": "4.5 - 11.0",
  "status": "normal",
  "category": "hematology",
  "result_type": "quantitative",
  "display_order": 1,
  "notes": "Optional notes"
}
```

- **Result type values**: `quantitative`, `qualitative`
- **Status values**: `normal`, `abnormal`, `critical`, `high`, `low`, `borderline`, `inconclusive`
- **Note**: For quantitative components, `value` and `unit` are required. For qualitative components, use `qualitative_value` instead.
- **Success Response** (201): Created component object

#### Bulk Create Test Components

`POST /lab-test-components/lab-result/{lab_result_id}/components/bulk`

- **Purpose**: Create multiple test components for a lab result in one request
- **Authentication**: Yes
- **Request Body**: `{"lab_result_id": <id>, "components": [<component>, ...]}`
- **Success Response** (201): `{"created_count": N, "components": [...], "errors": [...]}`

#### Get Test Component

`GET /lab-test-components/components/{component_id}`

- **Authentication**: Yes
- **Success Response** (200): Component object with associated lab result summary

#### Update Test Component

`PUT /lab-test-components/components/{component_id}`

- **Purpose**: Update an existing test component (canonical mapping, ranges, status, etc.)
- **Authentication**: Yes
- **Request Body**: Same shape as create (all fields optional)
- **Success Response** (200): Updated component object

#### Delete Test Component

`DELETE /lab-test-components/components/{component_id}`

- **Authentication**: Yes
- **Success Response** (204): No content

#### Lab Result Component Statistics

`GET /lab-test-components/lab-result/{lab_result_id}/statistics`

- **Purpose**: Summary counts (normal/abnormal/critical, categories, etc.)
- **Authentication**: Yes
- **Success Response** (200): Statistics object

### 6.7 Encounters

Base path: `/api/v1/encounters`

#### Create Encounter

`POST /encounters/`

- **Request Body**:

```json
{
  "patient_id": 1,
  "encounter_type": "Office Visit",
  "encounter_date": "2025-10-04",
  "practitioner_id": 5,
  "chief_complaint": "Annual checkup",
  "diagnosis": "Healthy",
  "treatment_plan": "Continue current medications",
  "notes": "Patient doing well"
}
```

- **Dates**: `date` may be in the future, so upcoming visits can be entered ahead of time; there is no upper limit. Create and update both accept future dates.
- **Conditions**: a visit has no `condition_id`; link conditions with `/encounters/{encounter_id}/conditions`. A create or update that sends a `condition_id` other than `null` returns 422, and a `null` one is ignored. Responses carry no `condition_id`.
- **Start time**: `visit_time` is an optional facility-local `"HH:MM"` (seconds are dropped; `""` or `null` means an all-day visit). Responses return `"HH:MM:SS"`.
- **Reminder fields**: `reminder_enabled` (default `false`), `reminder_offsets` (minutes before the visit start; 0 to 43200, at most 10, no duplicates, sorted on save) and `reminder_include_details` (default `false`; adds practitioner and location to the notification, which otherwise carries only the reason, date and time). Whole-day offsets (multiples of 1440, including 0 for the day of the visit) fire at 09:00 facility time on that day, or at the start time when a visit starts before 09:00; other offsets count back from the start time. An all-day visit accepts only whole-day offsets. On update the check uses the saved values for whichever of `visit_time` and `reminder_offsets` the request leaves out, and returns 422 on a mismatch. Delivery uses the patient owner's enabled channels for the `visit_reminder_due` event.

#### Send Test Visit Reminder

`POST /encounters/{encounter_id}/reminders/test`

- **Authentication**: Yes
- **Purpose**: Send a one-shot test reminder for this visit to the patient owner's channels. Test events are flagged `is_test` and excluded from the scheduler's dedup.
- **Authorization**: Needs edit access to the visit's patient.
- **Success Response** (204): No content
- **Error Responses**:
  - `400` — Reminders are not enabled for this visit
  - `404` — Visit not found or not accessible to the caller
  - `422` — No notification channel is enabled for the `visit_reminder_due` event type for the patient owner

`GET /encounters/patient/{patient_id}/recent?days=30`

- **Purpose**: Encounters dated within the last `days` days, up to today in the server timezone (`TZ`). Future-dated (upcoming) encounters are excluded.

#### Encounter-Lab Result Relationships

Bidirectional many-to-many linking between encounters and lab results. Accessible from both the encounter side and the lab result side.

##### From Encounter Side

Base path: `/api/v1/encounters/{encounter_id}/lab-results`

`GET /encounters/{encounter_id}/lab-results`

- **Purpose**: List all lab results linked to an encounter
- **Authentication**: Yes
- **Success Response** (200): Array of relationship objects with lab result details

`POST /encounters/{encounter_id}/lab-results`

- **Purpose**: Link a lab result to an encounter
- **Authentication**: Yes
- **Request Body**:

```json
{
  "lab_result_id": 5,
  "purpose": "ordered_during",
  "relevance_note": "CBC ordered during routine checkup"
}
```

- **Purpose values**: `ordered_during`, `results_reviewed`, `follow_up_for`, `reference`, `other`
- **Success Response** (201): Created relationship object

`POST /encounters/{encounter_id}/lab-results/bulk`

- **Purpose**: Bulk link multiple lab results to an encounter
- **Authentication**: Yes
- **Request Body**: Array of relationship objects

`PUT /encounters/{encounter_id}/lab-results/{relationship_id}`

- **Purpose**: Update a relationship (purpose, relevance_note)
- **Request Body**:

```json
{
  "purpose": "results_reviewed",
  "relevance_note": "Updated note"
}
```

- **Success Response** (200): Updated relationship object

`DELETE /encounters/{encounter_id}/lab-results/{relationship_id}`

- **Purpose**: Remove a lab result link from an encounter
- **Success Response** (200): `{"message": "Encounter lab result relationship deleted successfully"}`

##### From Lab Result Side

Base path: `/api/v1/lab-results/{lab_result_id}/encounters`

`GET /lab-results/{lab_result_id}/encounters`

- **Purpose**: List all encounters linked to a lab result
- **Authentication**: Yes
- **Success Response** (200): Array of relationship objects with encounter details

`POST /lab-results/{lab_result_id}/encounters`

- **Purpose**: Link an encounter to a lab result
- **Authentication**: Yes
- **Request Body**:

```json
{
  "lab_result_id": 3,
  "purpose": "results_reviewed",
  "relevance_note": "Results discussed during follow-up"
}
```

- **Success Response** (201): Created relationship object

`POST /lab-results/{lab_result_id}/encounters/bulk`

- **Purpose**: Bulk link multiple encounters to a lab result
- **Request Body**: Array of relationship objects

`PUT /lab-results/{lab_result_id}/encounters/{relationship_id}`

- **Purpose**: Update a relationship (purpose, relevance_note)
- **Success Response** (200): Updated relationship object

`DELETE /lab-results/{lab_result_id}/encounters/{relationship_id}`

- **Purpose**: Remove an encounter link from a lab result
- **Success Response** (200): `{"message": "Lab result encounter relationship deleted successfully"}`

### 6.8 Procedures

Base path: `/api/v1/procedures`

#### Create Procedure

`POST /procedures/`

- **Request Body**:

```json
{
  "patient_id": 1,
  "procedure_name": "Blood Draw",
  "procedure_date": "2025-10-04",
  "practitioner_id": 5,
  "status": "completed",
  "outcome": "successful",
  "notes": "Routine lab work"
}
```

#### Procedure Lab Result Links

Lab results linked to a procedure (the same links as
`/lab-results/{lab_result_id}/procedures`, seen from the procedure).

`GET /procedures/{id}/lab-results`

- **Purpose**: List the lab results linked to a procedure
- **Authentication**: Yes (view access to the patient)
- **Success Response** (200): Array of link objects. Links to another patient's
  lab result are never returned.

```json
[
  {
    "id": 11,
    "lab_result_id": 3,
    "procedure_id": 8,
    "purpose": "monitoring",
    "relevance_note": "Liver function monitoring",
    "created_at": "2026-02-01T10:00:00Z",
    "updated_at": "2026-02-01T10:00:00Z",
    "lab_result": {
      "id": 3,
      "test_name": "Liver Panel",
      "test_category": "chemistry",
      "status": "completed",
      "labs_result": "normal",
      "completed_date": "2026-02-01"
    }
  }
]
```

`POST /procedures/{id}/lab-results`

- **Purpose**: Link one existing lab result to the procedure
- **Authentication**: Yes (edit access to the patient)
- **Request Body**: `{"lab_result_id": 3, "purpose": "monitoring", "relevance_note": "optional, max 500 characters"}`
  (`purpose` and `relevance_note` are optional)
- **Success Response** (200): The link object above
- **Errors**: `422` for an unknown purpose, `400` if the lab result belongs to another patient or is already linked,
  `404` if the procedure or lab result does not exist

`PUT /procedures/{id}/lab-results/{relationship_id}`

- **Purpose**: Update the purpose and note of a link
- **Request Body**: `{"purpose": "outcome or null", "relevance_note": "text or null"}`. A field that is
  left out is not changed; `null` clears it.
- **Success Response** (200): The updated link object
- **Errors**: `400` if the link belongs to another procedure, `404` if it does not exist

`DELETE /procedures/{id}/lab-results/{relationship_id}`

- **Purpose**: Remove the link (neither record is deleted)
- **Success Response** (200): `{"message": "Procedure lab result link deleted successfully"}`

The `purpose` says why the lab result is linked: one of `baseline`, `monitoring`,
`outcome`, `safety` or `other` (case-insensitive, stored in lower case; the same values as
a treatment's lab result links). It is optional, and any other value is rejected with
`422`.


### 6.9 Treatments

Base path: `/api/v1/treatments`

Treatments support two modes:

- **Simple** (`"simple"`): Basic treatment tracking with schedule and dosage fields on the treatment itself.
- **Advanced** (`"advanced"`): Medication-centric treatment plans where dosage, schedule, prescriber, and pharmacy can be overridden per linked medication.

#### Create Treatment

`POST /treatments/`

- **Request Body**:

```json
{
  "patient_id": 1,
  "treatment_name": "Physical Therapy",
  "condition_id": 2,
  "start_date": "2025-10-01",
  "end_date": "2025-12-31",
  "practitioner_id": 5,
  "frequency": "3 times per week",
  "status": "active",
  "mode": "simple",
  "notes": "For lower back pain"
}
```

- **Mode values**: `simple` (default), `advanced`

#### List Treatments

`GET /treatments/`

- **Authentication**: Yes
- **Query Parameters**:
  - `skip` (integer, default: 0): Pagination offset
  - `limit` (integer, default: 100, max: 100): Items per page
  - `condition_id` (integer, optional): Filter by condition
  - `status` (string, optional): Filter by status
  - `tags` (array, optional): Filter by tags
  - `tag_match_all` (boolean, default: false): Match ALL tags vs ANY tag
- **Success Response** (200): Array of treatment objects

#### Get Treatment by ID

`GET /treatments/{treatment_id}`

- **Authentication**: Yes
- **Success Response** (200): Treatment object with patient, practitioner, and condition relations

#### Update Treatment

`PUT /treatments/{treatment_id}`

- **Authentication**: Yes
- **Request Body**: Same as create (all fields optional)
- **Errors**: `409` when `mode` changes an `advanced` treatment to `simple` while
  medications are linked to it; unlink them first. A treatment already saved as
  `simple` is not refused.

#### Delete Treatment

`DELETE /treatments/{treatment_id}`

- **Authentication**: Yes
- **Success Response** (200): `{"message": "Treatment deleted successfully"}`

#### Get Active Treatments for Patient

`GET /treatments/patient/{patient_id}/active`

- **Purpose**: Get only active treatments for a specific patient
- **Success Response** (200): Array of treatment objects

#### Treatment-Medication Relationships

These endpoints manage the many-to-many relationship between treatments and medications. In **advanced mode**, each linked medication can have treatment-specific overrides for dosage, frequency, dates, prescriber, and pharmacy.

##### Get Treatment Medications (with Effective Values)

`GET /treatments/{treatment_id}/medications`

- **Purpose**: Get all medications linked to a treatment, with computed effective values
- **Success Response** (200):

```json
[
  {
    "id": 1,
    "treatment_id": 5,
    "medication_id": 12,
    "specific_dosage": "20mg",
    "specific_frequency": null,
    "specific_duration": "6 weeks",
    "timing_instructions": "Take with food",
    "relevance_note": "Primary medication for this plan",
    "specific_prescriber_id": 3,
    "specific_pharmacy_id": null,
    "specific_start_date": "2026-01-09",
    "specific_end_date": null,
    "specific_prescriber": {
      "id": 3,
      "name": "Dr. Smith",
      "specialty": "Cardiology"
    },
    "specific_pharmacy": null,
    "medication": {
      "id": 12,
      "medication_name": "Lisinopril",
      "dosage": "10mg",
      "frequency": "Once daily",
      "route": "Oral",
      "status": "active",
      "effective_period_start": "2025-06-01",
      "effective_period_end": "2025-09-25",
      "practitioner": {
        "id": 2,
        "name": "Dr. Jones",
        "specialty": "Internal Medicine"
      },
      "pharmacy": { "id": 1, "name": "CVS", "brand": null }
    },
    "effective_dosage": "20mg",
    "effective_frequency": "Once daily",
    "effective_start_date": "2026-01-09",
    "effective_end_date": null,
    "effective_prescriber": {
      "id": 3,
      "name": "Dr. Smith",
      "specialty": "Cardiology"
    },
    "effective_pharmacy": { "id": 1, "name": "CVS", "brand": null },
    "created_at": "2026-02-07T10:00:00Z",
    "updated_at": "2026-02-07T10:00:00Z"
  }
]
```

**Effective value logic**:

- `effective_*` fields use the treatment-specific override (`specific_*`) if set, otherwise fall back to the base medication's value.
- **Smart end date**: If `specific_start_date` is set but `specific_end_date` is not, and the medication's `effective_period_end` is before the overridden start date, `effective_end_date` is set to `null` (treated as "Ongoing") to avoid displaying a stale end date.

##### Link Medication to Treatment

`POST /treatments/{treatment_id}/medications`

- **Request Body**:

```json
{
  "medication_id": 12,
  "specific_dosage": "20mg",
  "specific_frequency": "Twice daily",
  "specific_duration": "6 weeks",
  "timing_instructions": "Take with food",
  "relevance_note": "Primary medication for this plan",
  "specific_prescriber_id": 3,
  "specific_pharmacy_id": 1,
  "specific_start_date": "2026-01-09",
  "specific_end_date": "2026-03-01"
}
```

- All fields except `medication_id` are optional
- **Validation**: `specific_end_date` must be on or after `specific_start_date` if both are provided
- **Success Response** (200): Created relationship object

##### Bulk Link Medications

`POST /treatments/{treatment_id}/medications/bulk`

- **Purpose**: Link multiple medications to a treatment at once
- **Request Body**:

```json
{
  "medication_ids": [12, 15, 18],
  "relevance_note": "Medications for treatment plan"
}
```

- Skips medications that are already linked (no error)
- **Success Response** (200): Array of created relationship objects

##### Update Medication Link

`PUT /treatments/{treatment_id}/medications/{relationship_id}`

- **Request Body**: Same fields as create (all optional, except `medication_id` which is not updatable)
- **Success Response** (200): Updated relationship object

##### Remove Medication from Treatment

`DELETE /treatments/{treatment_id}/medications/{relationship_id}`

- **Success Response** (200): `{"status": "success", "message": "Medication link removed"}`

#### Treatment-Encounter, Lab Result, and Equipment Relationships

Treatments also support relationships with encounters, lab results, and equipment using the same CRUD pattern:

| Relationship | Base Path                     | Purpose                             |
| ------------ | ----------------------------- | ----------------------------------- |
| Encounters   | `/{treatment_id}/encounters`  | Link visits/encounters to treatment |
| Lab Results  | `/{treatment_id}/lab-results` | Link lab results to treatment       |
| Equipment    | `/{treatment_id}/equipment`   | Link medical equipment to treatment |

Each supports: `GET` (list), `POST` (link), `POST /bulk` (bulk link), `PUT /{id}` (update), `DELETE /{id}` (remove).

### 6.10 Symptoms

Base path: `/api/v1/symptoms`

#### Create Symptom

`POST /symptoms/`

- **Purpose**: Create a new symptom definition (reusable symptom type)
- **Request Body**:

```json
{
  "patient_id": 1,
  "symptom_name": "Headache",
  "body_part": "Head",
  "status": "active",
  "notes": "Recurring tension headaches"
}
```

#### List Symptoms

`GET /symptoms/`

- **Query Parameters**:
  - `skip`: Pagination offset (default: 0)
  - `limit`: Max items (default: 100, max: 100)
  - `status`: Filter by status (`active`, `inactive`, `resolved`)
  - `search`: Search by symptom name
- **Success Response** (200): Array of symptom objects

#### Get Symptom by ID

`GET /symptoms/{symptom_id}`

- **Success Response** (200): Symptom object with details

#### Update Symptom

`PUT /symptoms/{symptom_id}`

- **Request Body**: Same as create (all fields optional)

#### Delete Symptom

`DELETE /symptoms/{symptom_id}`

- **Note**: Deletes symptom and all occurrences via cascade
- **Success Response** (200): `{"message": "Symptom deleted successfully"}`

#### Get Symptom Statistics

`GET /symptoms/stats`

- **Query Parameters**:
  - `patient_id`: Optional patient ID for patient switching; requires view access
- **Status codes**:
  - `403` — no view access to `patient_id`
  - `404` — `patient_id` does not exist, or the caller has no patient when it is omitted
- **Success Response** (200):

```json
{
  "total_symptoms": 5,
  "active_symptoms": 3,
  "resolved_symptoms": 2,
  "total_occurrences": 47,
  "recent_occurrences": 12
}
```

#### Get Symptom Timeline

`GET /symptoms/timeline`

- **Query Parameters**:
  - `patient_id`: Optional patient ID
  - `start_date`: Start date (YYYY-MM-DD)
  - `end_date`: End date (YYYY-MM-DD)
- **Purpose**: Get timeline data formatted for visualization
- **Success Response** (200): Array of timeline data points, one per episode, newest first:

```json
[
  {
    "occurrence_id": 12,
    "date": "2026-03-01",
    "symptom_name": "Migraine",
    "symptom_id": 3,
    "symptom_status": "active",
    "severity": "severe",
    "pain_scale": 8,
    "duration": "2 hours",
    "location": "Left temple",
    "time_of_day": null,
    "occurrence_time": "14:30:00",
    "impact_level": "moderate",
    "triggers": ["Stress"],
    "relief_methods": ["Rest"],
    "associated_symptoms": ["Nausea"],
    "notes": null,
    "resolved_date": "2026-03-02",
    "resolved_time": "09:05:00",
    "resolution_notes": null,
    "created_at": "2026-03-01T15:02:11",
    "updated_at": "2026-03-02T09:10:45"
  }
]
```

  Each point carries every column of the occurrence (`id` and `occurrence_date` are
  returned as `occurrence_id` and `date`) plus the parent symptom's name and status.
  Unset fields are `null`; list fields may be `null` or empty.
  `time_of_day` is a legacy field; use `occurrence_time`.

#### Log Symptom Occurrence

`POST /symptoms/{symptom_id}/occurrences`

- **Purpose**: Log a new episode/occurrence of an existing symptom
- **Request Body**:

```json
{
  "occurred_at": "2025-10-15T14:30:00Z",
  "severity": "moderate",
  "duration_minutes": 120,
  "notes": "Started after lunch, took ibuprofen"
}
```

#### List Symptom Occurrences

`GET /symptoms/{symptom_id}/occurrences`

- **Query Parameters**: `skip`, `limit`
- **Success Response** (200): Array of occurrence objects

#### Get Specific Occurrence

`GET /symptoms/{symptom_id}/occurrences/{occurrence_id}`

#### Update Occurrence

`PUT /symptoms/{symptom_id}/occurrences/{occurrence_id}`

#### Delete Occurrence

`DELETE /symptoms/{symptom_id}/occurrences/{occurrence_id}`

#### Link Symptom to Condition

`POST /symptoms/{symptom_id}/link-condition`

- **Purpose**: Associate symptom with a diagnosed condition
- **Request Body**:

```json
{
  "condition_id": 3,
  "symptom_id": 1,
  "relevance_note": "Primary symptom of this condition"
}
```

#### Get Linked Conditions

`GET /symptoms/{symptom_id}/conditions`

- **Success Response** (200): Array of condition relationships, each with a `condition`
  object (`id`, `diagnosis`, `status`, `severity`)

#### Change a Condition Link

`PUT /symptoms/{symptom_id}/conditions/{condition_id}`

- **Request Body**: `{"relevance_note": "..."}` (up to 500 characters; `null` clears it)

#### Unlink Symptom from Condition

`DELETE /symptoms/{symptom_id}/unlink-condition/{condition_id}`

#### Link Symptom to Medication

`POST /symptoms/{symptom_id}/link-medication`

- **Purpose**: Associate symptom with medication (side effect or treatment)
- **Request Body** (`relationship_type` is `related_to` (default), `side_effect` or
  `helped_by`):

```json
{
  "medication_id": 5,
  "symptom_id": 1,
  "relationship_type": "side_effect",
  "relevance_note": "Occurs 2 hours after taking medication"
}
```

#### Get Linked Medications

`GET /symptoms/{symptom_id}/medications`

- **Success Response** (200): Array of medication relationships, each with a `medication`
  object (`id`, `medication_name`, `dosage`, `status`)

#### Change a Medication Link

`PUT /symptoms/{symptom_id}/medications/{medication_id}`

- **Request Body**: `relationship_type`, `relevance_note`, or both. A field left out is
  unchanged. A link always has a type, so `null` or a blank `relationship_type` is refused.

#### Unlink Symptom from Medication

`DELETE /symptoms/{symptom_id}/unlink-medication/{medication_id}`

#### Link Symptom to Treatment

`POST /symptoms/{symptom_id}/link-treatment`

- **Request Body**:

```json
{
  "treatment_id": 2,
  "symptom_id": 1,
  "relevance_note": "Treatment helps reduce symptom severity"
}
```

#### Get Linked Treatments

`GET /symptoms/{symptom_id}/treatments`

- **Success Response** (200): Array of treatment relationships, each with a `treatment`
  object (`id`, `treatment_name`, `status`)

#### Change a Treatment Link

`PUT /symptoms/{symptom_id}/treatments/{treatment_id}`

- **Request Body**: `{"relevance_note": "..."}`

#### Unlink Symptom from Treatment

`DELETE /symptoms/{symptom_id}/unlink-treatment/{treatment_id}`

### 6.11 Injuries

Base path: `/api/v1/injuries`

**Purpose**: Track physical injuries like sprains, fractures, burns, etc. with links to related medications, conditions, treatments, and procedures.

#### Injury Types

Base path: `/api/v1/injury-types`

##### List All Injury Types

`GET /injury-types/`

- **Purpose**: Get all injury types for dropdown selection
- **Authentication**: Yes
- **Success Response** (200): Array of injury type objects

```json
[
  {
    "id": 1,
    "name": "Sprain",
    "description": "Ligament injury",
    "is_system": true,
    "created_at": "2025-01-01T00:00:00Z",
    "updated_at": "2025-01-01T00:00:00Z"
  }
]
```

##### Get Injury Types Dropdown

`GET /injury-types/dropdown`

- **Purpose**: Get injury types formatted for dropdown (minimal response)
- **Authentication**: Yes
- **Success Response** (200): Array of dropdown options

##### Create Injury Type

`POST /injury-types/`

- **Purpose**: Create a user-defined injury type
- **Authentication**: Yes
- **Request Body**:

```json
{
  "name": "Custom Injury Type",
  "description": "Description of the injury type"
}
```

- **Note**: System types can only be created via database migration
- **Error Responses**:
  - `400`: Name already exists

##### Get Injury Type

`GET /injury-types/{injury_type_id}`

- **Purpose**: Get a specific injury type by ID
- **Success Response** (200): Injury type object

##### Delete Injury Type

`DELETE /injury-types/{injury_type_id}`

- **Purpose**: Delete a user-created injury type
- **Note**: Cannot delete system types or types referenced by injuries
- **Error Responses**:
  - `400`: Cannot delete system type or type in use
  - `404`: Injury type not found

#### Injuries CRUD

##### Create Injury

`POST /injuries/`

- **Purpose**: Create a new injury record
- **Authentication**: Yes
- **Request Body**:

```json
{
  "patient_id": 1,
  "injury_name": "Left Ankle Sprain",
  "injury_type_id": 1,
  "body_part": "Ankle",
  "laterality": "left",
  "date_of_injury": "2025-10-01",
  "mechanism": "Twisted while running",
  "severity": "moderate",
  "status": "active",
  "treatment_received": "Ice, compression, elevation",
  "recovery_notes": "Improving with physical therapy",
  "practitioner_id": 5,
  "notes": "Patient advised to avoid running for 2 weeks",
  "tags": ["sports", "acute"]
}
```

- **Laterality values**: `left`, `right`, `bilateral`, `not_applicable`
- **Severity values**: `none`, `mild`, `moderate`, `severe`, `life-threatening`
- **Status values**: `active`, `healing`, `resolved`, `chronic`
- **Success Response** (201): Injury with relations

##### List Injuries

`GET /injuries/`

- **Authentication**: Yes
- **Query Parameters**:
  - `skip` (integer, default: 0): Pagination offset
  - `limit` (integer, default: 100, max: 100): Items per page
  - `status` (string, optional): Filter by status
  - `injury_type_id` (integer, optional): Filter by injury type
  - `tags` (array, optional): Filter by tags
  - `tag_match_all` (boolean, default: false): Match ALL tags vs ANY
- **Success Response** (200): Array of injuries with relations

##### Get Injury

`GET /injuries/{injury_id}`

- **Purpose**: Get injury by ID with related information
- **Success Response** (200): Injury with relations

##### Update Injury

`PUT /injuries/{injury_id}`

- **Request Body**: Same fields as create (all optional)
- **Success Response** (200): Updated injury with relations

##### Delete Injury

`DELETE /injuries/{injury_id}`

- **Success Response** (200): `{"message": "Injury deleted successfully"}`

##### Get Active Injuries

`GET /injuries/patient/{patient_id}/active`

- **Purpose**: Get all active injuries for a patient
- **Success Response** (200): Array of active injuries with relations

#### Injury Relationships

Each link is addressed by the linked record's id. Its note is changed with
`PUT /injuries/{injury_id}/{kind}/{id}` and `{"relevance_note": "..."}` (up to 500
characters; `null` clears it), where `kind` is `medications`, `conditions`, `treatments`
or `procedures`. List routes never return another patient's records.

##### Injury-Medication Links

**Get Linked Medications**
`GET /injuries/{injury_id}/medications`

- **Purpose**: Get all medications linked to an injury
- **Success Response** (200):

```json
[
  {
    "id": 1,
    "injury_id": 1,
    "medication_id": 5,
    "relevance_note": "Pain management",
    "created_at": "2025-10-01T00:00:00Z",
    "medication": {
      "id": 5,
      "medication_name": "Ibuprofen",
      "dosage": "400mg",
      "status": "active"
    }
  }
]
```

**Link Medication to Injury**
`POST /injuries/{injury_id}/medications`

- **Request Body**:

```json
{
  "medication_id": 5,
  "relevance_note": "Pain management"
}
```

- **Error Responses**:
  - `400`: Already linked or different patient
  - `404`: Medication not found

**Unlink Medication from Injury**
`DELETE /injuries/{injury_id}/medications/{medication_id}`

- **Success Response** (200): `{"message": "Medication unlinked from injury"}`

##### Injury-Condition Links

**Get Linked Conditions**
`GET /injuries/{injury_id}/conditions`

**Link Condition to Injury**
`POST /injuries/{injury_id}/conditions`

- **Request Body**:

```json
{
  "condition_id": 3,
  "relevance_note": "Underlying condition"
}
```

**Unlink Condition from Injury**
`DELETE /injuries/{injury_id}/conditions/{condition_id}`

##### Injury-Treatment Links

**Get Linked Treatments**
`GET /injuries/{injury_id}/treatments`

**Link Treatment to Injury**
`POST /injuries/{injury_id}/treatments`

- **Request Body**:

```json
{
  "treatment_id": 2,
  "relevance_note": "Physical therapy for recovery"
}
```

**Unlink Treatment from Injury**
`DELETE /injuries/{injury_id}/treatments/{treatment_id}`

##### Injury-Procedure Links

**Get Linked Procedures**
`GET /injuries/{injury_id}/procedures`

**Link Procedure to Injury**
`POST /injuries/{injury_id}/procedures`

- **Request Body**:

```json
{
  "procedure_id": 4,
  "relevance_note": "Surgery to repair damage"
}
```

**Unlink Procedure from Injury**
`DELETE /injuries/{injury_id}/procedures/{procedure_id}`

#### Links Listed From the Other Record

An injury or symptom owns its links, so they are created, changed and removed on the
routes above. The other record can list them:

| Route | Lists |
|---|---|
| `GET /conditions/{id}/injuries`, `GET /conditions/{id}/symptoms` | a condition's |
| `GET /medications/{id}/injuries`, `GET /medications/{id}/symptoms` | a medication's |
| `GET /procedures/{id}/injuries` | a procedure's |
| `GET /treatments/{id}/injuries`, `GET /treatments/{id}/symptoms` | a treatment's |

- **Authentication**: Yes; needs view access to the record in the address
- **Success Response** (200): Array of `{id, injury_id | symptom_id, relevance_note,
  created_at, updated_at, injury | symptom}`. `injury` holds `id`, `injury_name`,
  `status`, `date_of_injury`; `symptom` holds `id`, `symptom_name`, `status`,
  `first_occurrence_date`. A medication's symptom rows also have `relationship_type`.

---

### 6.12 Standardized Tests (LOINC)

Base path: `/api/v1/standardized-tests`

**Purpose**: Search and autocomplete for standardized lab tests using LOINC codes

#### Search Tests

`GET /standardized-tests/search`

- **Purpose**: Search for standardized tests
- **Query Parameters**:
  - `query`: Search term (test name, LOINC code, etc.)
  - `category`: Filter by category
  - `skip`: Pagination offset
  - `limit`: Max items
- **Success Response** (200):

```json
{
  "tests": [
    {
      "id": 1,
      "loinc_code": "2345-7",
      "test_name": "Glucose [Mass/volume] in Serum or Plasma",
      "short_name": "Glucose",
      "default_unit": "mg/dL",
      "category": "Chemistry",
      "common_names": ["Blood sugar", "Blood glucose"],
      "is_common": true
    }
  ],
  "total": 1
}
```

#### Autocomplete

`GET /standardized-tests/autocomplete`

- **Purpose**: Get autocomplete suggestions for test names
- **Query Parameters**:
  - `q`: Query string (min 2 characters)
  - `limit`: Max suggestions (default: 10)
- **Success Response** (200):

```json
[
  {
    "value": "Glucose [Mass/volume] in Serum or Plasma",
    "label": "Glucose - Blood sugar test",
    "loinc_code": "2345-7",
    "default_unit": "mg/dL",
    "category": "Chemistry"
  }
]
```

#### Get Common Tests

`GET /standardized-tests/common`

- **Purpose**: Get frequently ordered tests
- **Success Response** (200): Array of common test objects

#### Get Tests by Category

`GET /standardized-tests/by-category/{category}`

- **Purpose**: Get all tests in a specific category
- **Success Response** (200): Array of test objects

#### Get Test by LOINC Code

`GET /standardized-tests/by-loinc/{loinc_code}`

- **Purpose**: Get test details by LOINC code
- **Success Response** (200): Test object

#### Get Test by Name

`GET /standardized-tests/by-name/{test_name}`

- **Purpose**: Get test details by exact name match
- **Success Response** (200): Test object

#### Get Test Count

`GET /standardized-tests/count`

- **Purpose**: Get total number of standardized tests in database
- **Success Response** (200):

```json
{
  "total_tests": 45672,
  "common_tests": 150,
  "categories": 12
}
```

#### Batch Match Tests

`POST /standardized-tests/batch-match`

- **Purpose**: Match multiple test names to LOINC codes
- **Request Body**:

```json
{
  "test_names": ["Glucose", "Hemoglobin", "Cholesterol"]
}
```

- **Success Response** (200):

```json
{
  "matches": [
    {
      "input": "Glucose",
      "matched": true,
      "loinc_code": "2345-7",
      "test_name": "Glucose [Mass/volume] in Serum or Plasma"
    }
  ],
  "total_requested": 3,
  "total_matched": 2
}
```

---

### 6.13 Standardized Vaccines (WHO PCMT + curated)

Base path: `/api/v1/standardized-vaccines`

**Purpose**: Search and autocomplete for standardized vaccines, backed by WHO PreQualVaccineType codes plus curated additions for common Western vaccines (Tdap booster, Shingles/RZV, MMRV, Twinrix, etc.). Powers the vaccine selector on the Immunization form. Free-text `vaccine_name` on immunization records is still accepted for entries not in this catalog.

#### Search Vaccines

`GET /standardized-vaccines/search`

- **Purpose**: Full-text + fuzzy search across vaccine_name, short_name, WHO code, and common brand names
- **Query Parameters**:
  - `query`: Search term
  - `category`: Filter by category (`Viral`, `Bacterial`, `Combined`, `Toxoid`, `Parasitic`, `Other`)
  - `limit`: Max items (default 200, max 1000)
- **Success Response** (200):

```json
{
  "vaccines": [
    {
      "id": 42,
      "who_code": "MeaslesMumpsandRubella",
      "vaccine_name": "Measles, Mumps and Rubella",
      "short_name": "MMR",
      "category": "Combined",
      "common_names": ["MMR", "M-M-R II", "Priorix"],
      "is_combined": true,
      "components": ["Measles", "Mumps", "Rubella"],
      "default_manufacturer": null,
      "is_common": true
    }
  ],
  "total": 1
}
```

#### Autocomplete

`GET /standardized-vaccines/autocomplete`

- **Purpose**: Autocomplete suggestions formatted for the frontend dropdown
- **Query Parameters**:
  - `query`: Autocomplete query
  - `category`: Optional category filter
  - `limit`: Max suggestions (default 50, max 200)
- **Success Response** (200):

```json
[
  {
    "value": "Measles, Mumps and Rubella (MMR)",
    "label": "Measles, Mumps and Rubella",
    "who_code": "MeaslesMumpsandRubella",
    "short_name": "MMR",
    "category": "Combined",
    "is_combined": true,
    "components": ["Measles", "Mumps", "Rubella"]
  }
]
```

#### Get Common Vaccines

`GET /standardized-vaccines/common`

- **Purpose**: Frequently administered vaccines, ordered by `display_order`
- **Success Response** (200): Array of vaccine objects

#### Get Vaccines by Category

`GET /standardized-vaccines/by-category/{category}`

- **Purpose**: All vaccines in a category
- **Success Response** (200): Array of vaccine objects

#### Get Vaccine by WHO Code

`GET /standardized-vaccines/by-who-code/{who_code}`

- **Purpose**: Look up by WHO PCMT PreQualVaccineType code
- **Success Response** (200): Vaccine object

#### Get Vaccine by Name

`GET /standardized-vaccines/by-name/{vaccine_name}`

- **Purpose**: Case-insensitive exact-name lookup
- **Success Response** (200): Vaccine object

#### Get Vaccine Count

`GET /standardized-vaccines/count`

- **Purpose**: Total count of standardized vaccines in the catalog
- **Success Response** (200):

```json
{
  "category": null,
  "count": 66
}
```

### 6.14 Blood Donations

Base path: `/api/v1/blood-donations`

**Purpose**: Log blood donations with optional pre-donation screening values and
check when the patient may donate again.

**Donation types**: `whole_blood`, `plasma`, `platelets`, `double_red_cells`

##### Create Blood Donation

`POST /blood-donations/`

- **Purpose**: Create a new blood donation record
- **Authentication**: Yes
- **Request Body**:

```json
{
  "patient_id": 1,
  "donation_date": "2026-09-01",
  "donation_type": "whole_blood",
  "location": "DRK Blutspendedienst",
  "systolic_bp": 125,
  "diastolic_bp": 80,
  "temperature": 98.4,
  "hemoglobin": 14.5,
  "notes": "Felt fine",
  "tags": ["drk"]
}
```

- **Required fields**: `patient_id`, `donation_date`, `donation_type`
- **Validation**:
  - `donation_date` must not be in the future
  - `donation_type` is normalized (trimmed, lowercased) and must be one of the types above
  - `systolic_bp`: 60-250 mmHg, `diastolic_bp`: 30-150 mmHg, systolic must be greater than diastolic
  - `temperature`: 80-115 (stored in Fahrenheit; clients convert for metric users)
  - `hemoglobin`: 3-25 g/dL
  - `location`: max 200 characters, `notes`: max 5000 characters
- **Success Response** (200): Blood donation object

```json
{
  "id": 7,
  "patient_id": 1,
  "donation_date": "2026-09-01",
  "donation_type": "whole_blood",
  "location": "DRK Blutspendedienst",
  "systolic_bp": 125,
  "diastolic_bp": 80,
  "temperature": 98.4,
  "hemoglobin": 14.5,
  "notes": "Felt fine",
  "tags": ["drk"],
  "created_at": "2026-09-01T10:00:00Z",
  "updated_at": "2026-09-01T10:00:00Z"
}
```

- **Error Responses**:
  - `422`: Validation error

##### List Blood Donations

`GET /blood-donations/`

- **Purpose**: List blood donations for the current or an accessible patient, newest first
- **Authentication**: Yes
- **Query Parameters**:
  - `patient_id` (integer, optional): Accessible patient (defaults to the user's own patient)
  - `skip` (integer, default: 0): Pagination offset
  - `limit` (integer, default: 10000, max: 10000): Items per page
  - `donation_type` (string, optional): Filter by donation type
  - `tags` (array, optional): Filter by tags
  - `tag_match_all` (boolean, default: false): Match ALL tags vs ANY
- **Success Response** (200): Array of blood donation objects

##### Get Blood Donation Eligibility

`GET /blood-donations/eligibility`

- **Purpose**: Next eligible donation date, based on all donations and the
  requesting user's minimum intervals
- **Authentication**: Yes
- **Query Parameters**:
  - `patient_id` (integer, optional): Accessible patient (defaults to the user's own patient)
- **Success Response** (200):

```json
{
  "limiting_donation_date": "2026-09-01",
  "limiting_donation_type": "whole_blood",
  "interval_days": 56,
  "next_eligible_date": "2026-10-27",
  "days_remaining": 12,
  "is_eligible": false
}
```

- **Note**: The next eligible date is the latest of donation date + interval over all
  donations; `limiting_donation_*` is the donation that sets it. Without any donation, `is_eligible` is `true`, `days_remaining` is `0`
  and the date fields are `null`. Intervals come from the requesting user's
  preferences (`blood_donation_intervals`), also when viewing a shared patient.
  Default intervals in days: `whole_blood` 56, `plasma` 14, `platelets` 14,
  `double_red_cells` 112.

##### Get Blood Donation

`GET /blood-donations/{donation_id}`

- **Authentication**: Yes
- **Success Response** (200): Blood donation object
- **Error Responses**:
  - `404`: Blood donation not found

##### Update Blood Donation

`PUT /blood-donations/{donation_id}`

- **Purpose**: Partially update a blood donation (all fields optional)
- **Authentication**: Yes
- **Request Body**: Any subset of the create fields except `patient_id`
- **Note**: The blood pressure order check uses the merged values, so sending only
  `systolic_bp` is validated against the stored `diastolic_bp`.
- **Success Response** (200): Updated blood donation object
- **Error Responses**:
  - `404`: Blood donation not found
  - `422`: Validation error

##### Delete Blood Donation

`DELETE /blood-donations/{donation_id}`

- **Authentication**: Yes
- **Success Response** (200): `{"message": "BloodDonation deleted successfully"}`
- **Error Responses**:
  - `404`: Blood donation not found

---

### 6.15 Imaging Studies

Base path: `/api/v1/imaging-studies`

**Purpose**: Stored DICOM studies (X-ray, CT, MRI, ultrasound) with their series and
images. Studies are created by the import endpoints below; the others read, edit,
move and delete them. Header-derived fields (`study_date`, `modalities`, `body_part`,
`study_description`, `accession_number`, `institution_name`, `referring_physician`)
are read-only.

**Access**: reads need view access to the study's patient (owner or any share);
updates and deletes need edit access. A study the user cannot access returns `404`.

##### Import DICOM Files

`POST /imaging-studies/import?filename={name}`

- **Purpose**: Start importing one `.dcm` file or a `.zip` of a CD/DVD export. The file
  is sent as the raw request body (not multipart), streamed to disk and imported by a
  background job; poll the job for progress and the summary.
- **Authentication**: Yes (edit access to the target patient)
- **Query Parameters**:
  - `filename` (required): the original file name, ending `.zip`, `.dcm` or `.dicom`.
    Used for display only; stored files are named by their DICOM UIDs.
  - `patient_id` (optional): the patient to import into; defaults to the active patient
- **Request Body**: the file bytes, at most `IMAGING_MAX_UPLOAD_SIZE` (default 2GB)
- **Rate Limit**: 10 queued imports per user per hour; rejected requests do not count
- **Behavior**:
  - Any ZIP entry with the DICOM marker is imported whatever its name; `DICOMDIR`,
    bundled viewers, scripts, `autorun.inf` and other files are skipped
  - Only images are stored (files with rows and columns); reports and other DICOM
    objects are skipped
  - Images merge into an existing study of the patient with the same Study Instance
    UID, and images already stored (same SOP Instance UID) are skipped, so re-imports
    are safe. Header fields of an existing study are only filled in where empty
  - A study whose header names a different patient or birth date is still imported,
    with `patient_mismatch: true`; move it with the move endpoint if needed
  - Imports run one at a time. A failed import stores nothing. The job fails if the
    user lost edit access while it waited in the queue
- **Success Response** (202): an import job (see below)
- **Error Responses**:
  - `400`: Wrong file extension, empty upload, not a DICOM file or ZIP, or a ZIP that
    fails the archive checks (too many files, unpacks too large)
  - `403`: No edit access to the patient
  - `413`: Upload larger than `IMAGING_MAX_UPLOAD_SIZE`
  - `429` `imaging_import_rate_limited`, with `Retry-After`

##### Import An Attachment

`POST /imaging-studies/from-attachment/{file_id}`

- **Purpose**: Start importing a `.dcm` or `.zip` file already stored as an attachment
  (`entity_files`) into an imaging study of the attachment's record's patient. Local
  files are copied; Paperless and Papra files are downloaded first. The attachment is
  left in place; delete it with `DELETE /entity-files/files/{file_id}` if no longer
  wanted.
- **Authentication**: Yes (edit access to the patient of the record the file is attached to)
- **Behavior**:
  - Imports exactly as `POST /imaging-studies/import` does, and shares its rate limit
  - When the attachment belongs to a procedure, visit, condition or lab result, each imported study
    is linked to that record once the import finishes; an existing link is kept as is.
    A link that fails is logged and the import still completes. Nothing is linked if the
    record no longer belongs to the import's patient
  - Attachments on other record types are imported without a link
  - Each imported study that has no source yet records the attachment as its
    `source_file_id`, which marks the attachment as imported in the candidate list
- **Query Parameters**: `run_id` (optional) - a run from `POST /imaging-studies/attachment-runs`.
  When the run is the user's and still covers this file, the file leaves the run and the
  import does not count against the rate limit; a file whose import is refused stays in
  the run. An unknown, expired or used run counts as usual
- **Success Response** (202): an import job, polled with `GET /imaging-studies/import/{job_id}`
- **Error Responses**:
  - `400`: The file name does not end `.zip`, `.dcm` or `.dicom`, the file is empty, or
    its content fails the same checks as an upload
  - `403`: No edit access to the patient
  - `404`: No such attachment, its record is gone, or the local file is missing
  - `409`: The file is in a Paperless or Papra the user's own connection cannot reach
  - `413`: File larger than `IMAGING_MAX_UPLOAD_SIZE`
  - `429` `imaging_import_rate_limited`, with `Retry-After`

##### Find Attachments To Import

`GET /imaging-studies/attachment-candidates`

- **Purpose**: The patient's attachments that look like DICOM files or imaging archives,
  newest upload first. Files named `.dcm`, `.dicom` or `.zip` qualify; a local `.zip` is
  opened and left out unless it names a `.dcm`/`.dicom` file or a `DICOMDIR`, or one of
  its first 20 files starts with the DICOM marker, or it holds more files than that. Paperless and Papra files are listed by
  name alone, and a local file missing from disk is still listed
- **Authentication**: Yes (edit access to the patient)
- **Query Parameters**: `patient_id` (optional) - defaults to the user's active patient
- **Success Response** (200):

```json
[
  {
    "file_id": 42,
    "file_name": "knee-mri.zip",
    "file_size": 104857600,
    "uploaded_at": "2026-12-01T09:30:00",
    "entity_type": "procedure",
    "record_type": "procedures",
    "record_id": 7,
    "record_name": "Knee MRI",
    "record_date": "2026-11-28",
    "imported": false
  }
]
```

- `record_type` is the export scope of the record's type, such as `procedures` or `encounters`
- `record_name` and `record_date` are the record's own name and date, or `""` and `null`
- `imported` is true when a study was already imported from the file
- **Error Responses**: `403` without edit access

##### Start An Attachment Run

`POST /imaging-studies/attachment-runs`

- **Purpose**: Import several attachments while counting once against the import rate
  limit. Pass the returned `run_id` to `POST /imaging-studies/from-attachment/{file_id}`
  for each file; each can be imported once under the run. Runs are kept in server memory
  for 6 hours and are lost on restart
- **Authentication**: Yes. Access is checked when each file is imported
- **Request Body**: `{"file_ids": [42, 43]}` - 1 to 50 distinct positive IDs
- **Success Response** (201): `{"run_id": "9b2e..."}`
- **Error Responses**:
  - `422`: An empty, repeated, non-positive or over-long list
  - `429` `imaging_import_rate_limited`, with `Retry-After`

##### Get Import Job

`GET /imaging-studies/import/{job_id}`

- **Purpose**: Progress and result of an import. Jobs are visible only to the user who
  started them, are kept in server memory for an hour after finishing, and are lost on
  restart.
- **Authentication**: Yes
- **Success Response** (200):

```json
{
  "job_id": "3f2c9a6e0b7d4c1e9a8f5b2d6c4e1a07",
  "status": "completed",
  "patient_id": 1,
  "total_files": 415,
  "processed_files": 415,
  "summary": {
    "studies": [
      {
        "study_id": 3,
        "created": true,
        "series_added": 2,
        "instances_added": 412,
        "patient_mismatch": false
      }
    ],
    "instances_added": 412,
    "duplicates_skipped": 0,
    "skipped": [{ "name": "DICOMDIR", "reason": "ignored" }],
    "skipped_count": 3,
    "failed_count": 0
  },
  "error": null
}
```

- `status` is `queued`, `running`, `completed` or `failed`; `error` is a user-facing
  message when failed
- `skipped` lists at most 100 files; `skipped_count` counts all of them. `reason` is
  one of `ignored`, `encrypted`, `unreadable`, `not_dicom`, `not_an_image`,
  `invalid_uid`, `unsupported` (a file whose File Meta names the deflated transfer
  syntax, with or without the Part 10 header, or a file without the header that still
  reads as DICOM with a valid `SOPInstanceUID`; neither is read). A file without the
  header that matches neither, such as a deflated dataset with no File Meta, is
  `not_dicom`
- `failed_count` counts the skips that may have held images, that is every reason
  except `ignored` and `not_dicom`
- A job fails at once if a backup restore is running, and a restore is refused
  with `409` while an import runs
- **Error Responses**:
  - `404`: Unknown or expired job, or another user's job

##### List Imaging Studies

`GET /imaging-studies/`

- **Purpose**: Studies for the current or an accessible patient, newest study date
  first; undated studies last
- **Authentication**: Yes
- **Query Parameters**:
  - `patient_id` (optional): an accessible patient; defaults to the active patient
  - `skip` (default 0), `limit` (default 10000, max 10000)
  - `tags`, `tag_match_all`: tag filter, as on other record types
- **Success Response** (200): array of imaging study objects
- **Error Responses**:
  - `403`: No access to `patient_id`

##### Get Imaging Study

`GET /imaging-studies/{study_id}`

- **Authentication**: Yes
- **Success Response** (200):

```json
{
  "id": 3,
  "patient_id": 1,
  "study_instance_uid": "1.2.840.113619.2.55.3.604688119",
  "study_date": "2026-05-01",
  "modalities": ["CT"],
  "body_part": "CHEST",
  "study_description": "CT CHEST W/O CONTRAST",
  "accession_number": "A12345",
  "institution_name": "General Hospital",
  "referring_physician": "SMITH^JANE",
  "title": null,
  "notes": null,
  "report_text": null,
  "practitioner_id": null,
  "series_count": 2,
  "instance_count": 412,
  "total_size": 216530944,
  "tags": [],
  "created_at": "2026-11-22T12:00:00Z",
  "updated_at": "2026-11-22T12:00:00Z"
}
```

- **Error Responses**:
  - `404`: Study not found or not accessible

##### List Series and Images

`GET /imaging-studies/{study_id}/series`

- **Purpose**: Series in series-number order, each with its images in instance-number
  order, for the viewer. File paths are never returned.
- **Authentication**: Yes
- **Success Response** (200):

```json
[
  {
    "id": 5,
    "series_instance_uid": "1.2.840.113619.2.55.3.604688119.2",
    "modality": "CT",
    "series_number": 2,
    "series_description": "AXIAL 1.25mm",
    "instance_count": 1,
    "instances": [
      {
        "id": 88,
        "sop_instance_uid": "1.2.840.113619.2.55.3.604688119.2.1",
        "instance_number": 1,
        "rows": 512,
        "cols": 512,
        "number_of_frames": null
      }
    ]
  }
]
```

##### Get Image File

`GET /imaging-studies/{study_id}/instances/{instance_id}/file`

- **Purpose**: Raw DICOM bytes of one image, for the viewer's `wadouri` loader. The
  first image read of a study by a user is access-logged once per 15 minutes.
- **Authentication**: Yes (Authorization header)
- **Success Response** (200): `application/dicom` body, `Cache-Control: private, no-store`
- **Error Responses**:
  - `404`: Study not accessible, image not in this study, or file missing from storage

##### Get Image Tags

`GET /imaging-studies/{study_id}/instances/{instance_id}/tags`

- **Purpose**: The image file's header tags (file meta first, pixel data left out), for
  the viewer's tag panel. Binary values (VR OB, OD, OF, OL, OV, OW, UN, or an
  implicit-VR dictionary choice such as `OB or OW`) give only `binary_length`; sequences give their item datasets in `items`. Values over 1024
  characters are cut and end in an ellipsis; values over 1024 bytes are read only
  that far. At most 5000 tags and 50 items per
  sequence are returned; `truncated` is true when any were left out. Reads are
  access-logged like file reads, separately from them.
- **Authentication**: Yes
- **Success Response** (200), `Cache-Control: private, no-store`:

```json
{
  "tags": [
    {
      "tag": "0008,0060",
      "keyword": "Modality",
      "name": "Modality",
      "vr": "CS",
      "value": "CT",
      "binary_length": null,
      "items": null
    }
  ],
  "truncated": false
}
```

`keyword` and `name` are empty for private and unknown tags.

- **Error Responses**:
  - `400`: The stored file cannot be parsed
  - `404`: Study not accessible, image not in this study, or file missing from storage

##### Update Imaging Study

`PUT /imaging-studies/{study_id}`

- **Purpose**: Update the user-editable fields. Fields not listed below are ignored.
- **Authentication**: Yes (edit access)
- **Request Body** (all optional):

```json
{
  "title": "Chest CT before surgery",
  "notes": "Follow-up in 6 months",
  "report_text": "Radiologist's report pasted here",
  "practitioner_id": 3,
  "tags": ["chest"]
}
```

- **Validation**:
  - `title`: max 255 characters; blank clears it, so `study_description` shows again
  - `notes`: max 5000 characters, `report_text`: max 50000 characters
  - Visits, procedures and conditions are linked through the link routes below
- **Success Response** (200): Imaging study object
- **Error Responses**:
  - `404`: Study not found or no edit access
  - `422`: Validation error

##### Delete Imaging Study

`DELETE /imaging-studies/{study_id}`

- **Purpose**: Delete the study, its series and images, and move its folder to trash
  as one entry (restorable by an admin until trash retention expires)
- **Authentication**: Yes (edit access)
- **Success Response** (200): `{"message": "ImagingStudy deleted successfully"}`
- **Error Responses**:
  - `404`: Study not found or no edit access
  - `409`: An import or a backup restore is running

##### Move Imaging Study

`POST /imaging-studies/{study_id}/move`

- **Purpose**: Move a study, with its files, to another patient, typically after an
  import flagged `patient_mismatch` because a family shared one CD. The study's visit,
  procedure, condition and lab result links are removed, since they belong to the old patient.
- **Authentication**: Yes (edit access to both patients)
- **Request Body**: `{"target_patient_id": 2}`
- **Success Response** (200): Imaging study object
- **Error Responses**:
  - `400`: The study already belongs to the target patient
  - `403`: No edit access to the target patient
  - `404`: Study not found or no edit access to it
  - `409`: The target patient already has this study, or an import or a backup
    restore is running

#### Imaging Study Links

A study links to any number of visits, procedures, conditions and lab results of its own patient, and
each link can carry a relevance note. Every link can be listed, made, edited and removed
from either side; both sides see the same link rows.

| Linked record | Study side | Record side |
|---|---|---|
| Procedure | `/imaging-studies/{id}/procedures` | `/procedures/{id}/imaging-studies` |
| Condition | `/imaging-studies/{id}/conditions` | `/conditions/{id}/imaging-studies` |
| Lab result | `/imaging-studies/{id}/lab-results` | `/lab-results/{id}/imaging-studies` |
| Visit | `/imaging-studies/{id}/encounters` | `/encounters/{id}/imaging-studies` |

Visit links are encounter links (the same routes and response shape as a visit's
procedure or condition links, with `entity_*` naming the study). Procedure, condition and
lab result links use the routes below; `{type}` is `procedures`, `conditions` or
`lab-results`. Unlike a lab result's other links, its imaging study links have no purpose.

`GET /imaging-studies/{id}/{type}` and `GET /{type}/{id}/imaging-studies`

- **Authentication**: Yes (view access to the patient)
- **Success Response** (200): Array of link objects, from the study side in link order
  and from the record side newest study first:

```json
[
  {
    "id": 11,
    "imaging_study_id": 3,
    "entity_id": 8,
    "relevance_note": "Pre-operative scan",
    "created_at": "2026-12-04T12:00:00Z",
    "updated_at": "2026-12-04T12:00:00Z",
    "entity_name": "Knee arthroscopy",
    "entity_date": "2026-05-02",
    "entity_status": "completed",
    "imaging_study_name": "MR KNEE",
    "imaging_study_date": "2026-05-01"
  }
]
```

`entity_*` describes the procedure or condition; `imaging_study_name` is the study's
title, else its description, else its modality codes.

`POST /imaging-studies/{id}/{type}` and `POST /{type}/{id}/imaging-studies`

- **Purpose**: Make one link
- **Authentication**: Yes (edit access to the record in the path, view access to the other)
- **Request Body**: study side `{"entity_id": 8, "relevance_note": "optional"}`, record side
  `{"imaging_study_id": 3, "relevance_note": "optional"}`; the note is at most 500 characters
- **Success Response** (200): The link object above
- **Errors**: `400` if the records belong to different patients or are already linked,
  `404` if either does not exist or is not accessible, `422` for an invalid body

`POST /imaging-studies/{id}/{type}/bulk` and `POST /{type}/{id}/imaging-studies/bulk`

- **Purpose**: Link several records at once, skipping pairs already linked
- **Request Body**: study side `{"entity_ids": [8, 9], "relevance_note": null}`, record side
  `{"imaging_study_ids": [3, 4], "relevance_note": null}`
- **Success Response** (200): The links made

`PUT /imaging-studies/{id}/{type}/{relationship_id}` and `PUT /{type}/{id}/imaging-studies/{relationship_id}`

- **Purpose**: Update the note: `{"relevance_note": "text or null"}`
- **Success Response** (200): The updated link object
- **Errors**: `400` if the link belongs to another record, `404` if it does not exist

`DELETE /imaging-studies/{id}/{type}/{relationship_id}` and `DELETE /{type}/{id}/imaging-studies/{relationship_id}`

- **Purpose**: Remove the link (neither record is deleted)
- **Success Response** (200): `{"message": "Imaging study procedure link deleted successfully"}`

---

## 7. Related Information

### 7.1 Insurance

Base path: `/api/v1/insurances`

#### Create Insurance Record

`POST /insurances/`

- **Request Body**:

```json
{
  "patient_id": 1,
  "provider_name": "Blue Cross Blue Shield",
  "policy_number": "ABC123456",
  "group_number": "GRP789",
  "insurance_type": "primary",
  "effective_date": "2025-01-01",
  "expiration_date": "2025-12-31",
  "notes": "PPO plan"
}
```

- **Optional fields**:
  - `practitioner_id` (integer): Links the record to a `Practitioner` as the
    Primary Care Physician (medical insurance), resolved via the
    practitioner autocomplete/inline-create picker on the frontend. Legacy
    records may instead carry a free-text PCP name inside
    `coverage_details.primary_care_physician`, preserved as a fallback and
    not auto-migrated.
  - `tags` (array of strings, max 15): User-defined tags, same
    normalization/validation as other medical entities (lowercased,
    spaces replaced with `-`, deduplicated, 50 chars max each).
  - `coverage_details` (object): Type-specific details, such as the keys the
    web form sends. Some keys are checked against `insurance_type`; an empty
    value (`null`, `""` or `0`) is not checked. Where a number is required, a
    boolean (even `false`), `NaN`, an infinity or a number too large to
    convert is refused:
    - `medical`: `copay_primary_care`, `copay_specialist`,
      `copay_emergency_room` and `copay_urgent_care` must be numbers (a
      number or a numeric string).
    - `dental`: `preventive_coverage`, `basic_coverage` and `major_coverage`
      must be percentages from 0 to 100.
    - `prescription`: `bin_number` must be 10 characters or less.

    Other keys and other insurance types are stored as sent. A failed check
    is a `422`.

- **Note**: `PUT /insurances/{id}` applies the same `coverage_details` checks
  as create, using the merged values. They run only when the update changes
  `coverage_details` or `insurance_type`, so sending only a new
  `insurance_type` checks the stored `coverage_details` against it, and a
  stored row that already breaks a check can still take other edits.

### 7.2 Emergency Contacts

Base path: `/api/v1/emergency-contacts`

#### Create Emergency Contact

`POST /emergency-contacts/`

- **Request Body**:

```json
{
  "patient_id": 1,
  "name": "Jane Doe",
  "relationship": "Spouse",
  "phone_number": "+1234567890",
  "email": "jane@example.com",
  "address": "123 Main St",
  "is_primary": true
}
```

### 7.3 Family Members

Base path: `/api/v1/family-members`

#### Create Family Member

`POST /family-members/`

- **Authentication**: Yes
- **Request Body**:

```json
{
  "patient_id": 1,
  "name": "John Doe Sr.",
  "relationship": "Father",
  "birth_date": "1960-05-20",
  "is_deceased": false,
  "medical_history": "Diabetes, Hypertension"
}
```

- **Success Response** (201): Family member object

#### List Family Members

`GET /family-members/`

- **Authentication**: Yes
- **Query Parameters**:
  - `skip` (integer, default: 0): Pagination offset
  - `limit` (integer, default: 100, max: 100): Items per page
  - `relationship` (string, optional): Filter by relationship type
- **Success Response** (200): Array of family member objects with conditions

#### Get Family Members for Dropdown

`GET /family-members/dropdown`

- **Purpose**: Get family members formatted for dropdown selection in forms
- **Authentication**: Yes
- **Success Response** (200):

```json
[
  {
    "id": 1,
    "name": "John Doe Sr.",
    "relationship": "Father"
  }
]
```

#### Get Family Member by ID

`GET /family-members/{family_member_id}`

- **Purpose**: Get family member with conditions
- **Authentication**: Yes
- **Success Response** (200): Family member object with conditions

#### Update Family Member

`PUT /family-members/{family_member_id}`

- **Authentication**: Yes
- **Request Body**: Same as create (all fields optional)
- **Success Response** (200): Updated family member object

#### Delete Family Member

`DELETE /family-members/{family_member_id}`

- **Authentication**: Yes
- **Success Response** (200): `{"message": "Family Member deleted successfully"}`

#### Search Family Members

`GET /family-members/search/`

- **Purpose**: Search family members by name
- **Authentication**: Yes
- **Query Parameters**:
  - `name` (string, required, min 2 chars): Name search term
- **Success Response** (200): Array of matching family member objects

#### Family Condition Management

##### Get Family Member Conditions

`GET /family-members/{family_member_id}/conditions`

- **Purpose**: Get all medical conditions for a specific family member
- **Authentication**: Yes
- **Success Response** (200):

```json
[
  {
    "id": 1,
    "family_member_id": 1,
    "condition_name": "Diabetes Type 2",
    "diagnosis_age": 55,
    "notes": "Controlled with medication",
    "created_at": "2025-10-01T00:00:00Z"
  }
]
```

##### Create Family Condition

`POST /family-members/{family_member_id}/conditions`

- **Purpose**: Add a medical condition to a family member's history
- **Authentication**: Yes
- **Request Body**:

```json
{
  "condition_name": "Hypertension",
  "diagnosis_age": 45,
  "notes": "Started medication at 50"
}
```

- **Success Response** (201): Created condition object

##### Update Family Condition

`PUT /family-members/{family_member_id}/conditions/{condition_id}`

- **Authentication**: Yes
- **Request Body**: Same fields as create (all optional)
- **Success Response** (200): Updated condition object

##### Delete Family Condition

`DELETE /family-members/{family_member_id}/conditions/{condition_id}`

- **Authentication**: Yes
- **Success Response** (200): `{"message": "Family Condition deleted successfully"}`

### 7.4 Pharmacies

Base path: `/api/v1/pharmacies`

#### Create Pharmacy

`POST /pharmacies/`

- **Request Body**:

```json
{
  "name": "CVS Pharmacy - Main Street",
  "brand": "CVS",
  "street_address": "456 Oak St",
  "city": "Anytown",
  "state": "NC",
  "zip_code": "27514",
  "country": "United States",
  "store_number": "12345",
  "phone_number": "+1234567890",
  "fax_number": "+1234567891",
  "email": "pharmacy@example.com",
  "website": "https://www.cvs.com",
  "hours": "Mon-Fri 9AM-9PM",
  "drive_through": true,
  "twenty_four_hour": false,
  "specialty_services": "Vaccinations, Compounding, Medication Therapy Management"
}
```

- **Notes**: `zip_code` accepts international postal codes (US ZIP, Canadian, UK, etc.)

#### List Pharmacies

`GET /pharmacies/`

- **Query Parameters**:
  - `skip` (integer, optional, default: 0): Number of records to skip (for pagination)
  - `limit` (integer, optional, default: 100): Maximum number of records to return

### 7.5 Practitioners

Base path: `/api/v1/practitioners`

#### Create Practitioner

`POST /practitioners/`

- **Request Body**:

```json
{
  "name": "Dr. Sarah Smith",
  "specialty_id": 3,
  "practice_id": 1,
  "phone_number": "+1234567890",
  "email": "dr.smith@clinic.com",
  "website": "https://drsmith.com",
  "rating": 4.5
}
```

- **Notes**: `specialty_id` is required and must reference an existing `medical_specialties` row (see Medical Specialties section below for how to list or create them). `practice_id` links the practitioner to a Practice entity (optional). The legacy `practice` string field is still accepted for backward compatibility.

#### List Practitioners

`GET /practitioners/`

- **Query Parameters**:
  - `skip` (integer, optional, default: 0): Number of records to skip
  - `limit` (integer, optional, default: 100, max: 100): Maximum records to return
  - `specialty_id` (integer, optional): Filter by specialty FK
  - `practice_id` (integer, optional): Filter by practice
- **Response**: Each practitioner includes `specialty` (the resolved name from the FK), `specialty_name` (alias of `specialty`), `practice_name`, and timestamps.

#### Get Practitioner

`GET /practitioners/{practitioner_id}`

- **Response**: Full practitioner details with `specialty`/`specialty_name` (resolved from the FK) and `practice_name`.

#### Update Practitioner

`PUT /practitioners/{practitioner_id}`

- **Request Body**: Same fields as create, all optional. `specialty_id` can be changed to point at a different `MedicalSpecialty`.

#### Delete Practitioner

`DELETE /practitioners/{practitioner_id}`

- **Error Responses**: 409 while any record (patient, medication, condition, visit, ...) still links to the practitioner. Links from insurance, medical equipment and treatment prescribers are cleared instead.

#### Search Practitioners by Name

`GET /practitioners/search/by-name`

- **Query Parameters**:
  - `name` (string, required, min: 2): Search term

### 7.6 Medical Specialties

Base path: `/api/v1/medical-specialties`

**Purpose**: Lookup table of medical specialties referenced by the `practitioners.specialty_id` FK. Any authenticated user can list or quick-create specialties; full admin CRUD (update, deactivate, delete) is available via `/api/v1/admin/models/medical_specialty/`.

#### List Active Specialties

`GET /medical-specialties/`

- **Auth**: Any authenticated user.
- **Response** (200): Array of active specialty summaries for populating dropdowns.

```json
[
  { "id": 3, "name": "Cardiology", "description": "Heart & cardiovascular system", "is_active": true },
  { "id": 5, "name": "Dermatology", "description": "Skin, hair & nails", "is_active": true }
]
```

#### Create or Get Specialty

`POST /medical-specialties/`

- **Auth**: Any authenticated user. Rate-limited to 20 creates per hour per user.
- **Request Body**:

```json
{
  "name": "Pulmonology",
  "description": "Lung & respiratory care"
}
```

- **Response**:
  - `201 Created` — new specialty inserted; body is the new row.
  - `200 OK` — case-insensitive match on `name` already existed; body is the existing row.
  - `429 Too Many Requests` — per-user rate limit exceeded; `Retry-After` header set.

### 7.7 Practices

Base path: `/api/v1/practices`

**Purpose**: Manage medical practices or clinics that practitioners belong to.

#### Create Practice

`POST /practices/`

- **Authentication**: Yes
- **Request Body**:

```json
{
  "name": "City General Hospital",
  "phone_number": "+1234567890",
  "fax_number": "+1234567891",
  "website": "https://www.citygeneral.com",
  "patient_portal_url": "https://portal.citygeneral.com",
  "notes": "Main campus location",
  "locations": [
    {
      "label": "Main Office",
      "address": "123 Medical Dr",
      "city": "Chapel Hill",
      "state": "NC",
      "zip": "27514",
      "phone": "+1234567890"
    }
  ]
}
```

- **Success Response** (200): Created practice object with `id`, `created_at`, `updated_at`
- **Notes**: Practice name must be unique (case-insensitive). Name must be 2-150 characters.

#### List Practices

`GET /practices/`

- **Authentication**: Yes
- **Query Parameters**:
  - `skip` (integer, optional, default: 0): Number of records to skip
  - `limit` (integer, optional, default: 100, max: 100): Maximum records to return
  - `search` (string, optional, min: 1): Search by practice name

#### Get Practice Summaries

`GET /practices/summary`

- **Authentication**: Yes
- **Purpose**: Lightweight list for dropdowns and selectors
- **Success Response** (200):

```json
[
  { "id": 1, "name": "City General Hospital" },
  { "id": 2, "name": "Downtown Medical Group" }
]
```

#### Search Practices by Name

`GET /practices/search/by-name`

- **Authentication**: Yes
- **Query Parameters**:
  - `name` (string, required, min: 1): Search term

#### Get Practice

`GET /practices/{practice_id}`

- **Authentication**: Yes
- **Response**: Practice details with `practitioner_count` indicating how many practitioners are linked.

```json
{
  "id": 1,
  "name": "City General Hospital",
  "phone_number": "+1234567890",
  "fax_number": "+1234567891",
  "website": "https://www.citygeneral.com",
  "patient_portal_url": "https://portal.citygeneral.com",
  "notes": "Main campus location",
  "locations": [...],
  "created_at": "2026-02-14T12:00:00Z",
  "updated_at": "2026-02-14T12:00:00Z",
  "practitioner_count": 5
}
```

#### Update Practice

`PUT /practices/{practice_id}`

- **Authentication**: Yes
- **Request Body**: Same fields as create, all optional.

#### Delete Practice

`DELETE /practices/{practice_id}`

- **Authentication**: Yes
- **Error Responses**: 409 while any practitioner belongs to the practice.

---

## 8. Notifications

Base path: `/api/v1/notifications`

**Purpose**: Manage notification channels, preferences, and view notification history.

### 8.1 Event Types

#### Get Available Event Types

`GET /notifications/event-types`

- **Purpose**: Get list of available notification event types
- **Authentication**: Yes
- **Success Response** (200):

```json
{
  "event_types": [
    {
      "value": "medication_reminder_due",
      "label": "Medication Reminder",
      "description": "Reminders for taking medications",
      "category": "reminders",
      "is_implemented": true
    },
    {
      "value": "lab_result_available",
      "label": "Lab Result Available",
      "description": "Notification when lab results are ready",
      "category": "results",
      "is_implemented": true
    }
  ]
}
```

### 8.2 Channel Management

#### List Channels

`GET /notifications/channels`

- **Purpose**: List all notification channels for current user
- **Authentication**: Yes
- **Success Response** (200):

```json
[
  {
    "id": 1,
    "name": "My Email",
    "channel_type": "email",
    "is_enabled": true,
    "is_verified": true,
    "last_test_at": "2025-10-01T10:00:00Z",
    "last_test_status": "success",
    "last_used_at": "2025-10-04T08:00:00Z",
    "total_notifications_sent": 25,
    "config_valid": true,
    "config_error": null,
    "created_at": "2025-09-01T00:00:00Z",
    "updated_at": "2025-10-01T00:00:00Z"
  }
]
```

#### Create Channel

`POST /notifications/channels`

- **Purpose**: Create a new notification channel
- **Authentication**: Yes
- **Request Body**:

```json
{
  "name": "Home Gotify",
  "channel_type": "gotify",
  "config": {
    "server_url": "https://gotify.example.com",
    "app_token": "AbCdEf1234567890",
    "priority": 5
  },
  "is_enabled": true
}
```

- **Channel types**: `discord`, `email`, `gotify`, `ntfy`, `webhook`
- **Destination rules**: the Gotify and ntfy `server_url`, the webhook `url` and the email `smtp_host` must not resolve to a link-local or cloud-metadata address. Private and loopback addresses are accepted only while `ALLOW_PRIVATE_INTEGRATION_URLS` is true, and plain `http://` is accepted only for private addresses. The same rules are checked again before every send and test, and the send connects only to the addresses that check approved, so a hostname cannot be re-pointed in between.
- **Success Response** (201): Created channel object
- **Error Response** (422): Config does not match the channel type or breaks a destination rule

#### Get Channel Details

`GET /notifications/channels/{channel_id}`

- **Purpose**: Get channel with masked configuration
- **Authentication**: Yes
- **Success Response** (200):

```json
{
  "id": 1,
  "name": "Home Gotify",
  "channel_type": "gotify",
  "is_enabled": true,
  "is_verified": true,
  "last_test_at": "2025-10-01T10:00:00Z",
  "last_test_status": "success",
  "config_masked": {
    "server_url": "https://gotify.example.com",
    "app_token": "AbCd...7890",
    "priority": 5
  }
}
```

#### Update Channel

`PUT /notifications/channels/{channel_id}`

- **Purpose**: Update notification channel
- **Authentication**: Yes
- **Request Body**:

```json
{
  "name": "Updated Name",
  "config": {
    "priority": 8
  },
  "is_enabled": false
}
```

- **Config**: merged over the stored config, so only changed fields need to be sent. A field sent back exactly as `config_masked` shows it keeps its stored value. The merged config must pass the same checks as on create.
- **Success Response** (200): Updated channel object
- **Error Response** (400): Merged config is invalid or breaks a destination rule

#### Delete Channel

`DELETE /notifications/channels/{channel_id}`

- **Purpose**: Delete a notification channel
- **Authentication**: Yes
- **Success Response** (204): No content

#### Test Channel

`POST /notifications/channels/{channel_id}/test`

- **Purpose**: Send a test notification to verify channel configuration
- **Authentication**: Yes
- **Rate limit**: 10 tests per user per 10 minutes; further requests return 429 with `Retry-After`
- **Request Body** (optional):

```json
{
  "message": "Custom test message"
}
```

- **Success Response** (200):

```json
{
  "success": true,
  "message": "Test notification sent successfully",
  "channel_name": "Home Gotify",
  "sent_at": "2025-10-04T10:30:00Z"
}
```

- **Failure Response** (200):

```json
{
  "success": false,
  "message": "Failed to send test notification",
  "channel_name": "Home Gotify",
  "sent_at": null
}
```

### 8.3 Preference Management

#### List Preferences

`GET /notifications/preferences`

- **Purpose**: List all notification preferences for current user
- **Authentication**: Yes
- **Success Response** (200):

```json
[
  {
    "id": 1,
    "channel_id": 1,
    "channel_name": "My Email",
    "event_type": "medication_reminder_due",
    "is_enabled": true,
    "remind_before_minutes": 30,
    "created_at": "2025-09-01T00:00:00Z",
    "updated_at": "2025-10-01T00:00:00Z"
  }
]
```

#### Get Preference Matrix

`GET /notifications/preferences/matrix`

- **Purpose**: Get full preference matrix (events x channels)
- **Authentication**: Yes
- **Success Response** (200):

```json
{
  "channels": [
    {"id": 1, "name": "My Email", "channel_type": "email", ...},
    {"id": 2, "name": "My Telegram", "channel_type": "telegram", ...}
  ],
  "events": ["medication_reminder_due", "lab_result_available", "appointment_reminder"],
  "preferences": {
    "medication_reminder_due": {"1": true, "2": false},
    "lab_result_available": {"1": true, "2": true},
    "appointment_reminder": {"1": false, "2": true}
  }
}
```

#### Set Preference

`POST /notifications/preferences`

- **Purpose**: Set or update a notification preference
- **Authentication**: Yes
- **Request Body**:

```json
{
  "channel_id": 1,
  "event_type": "medication_reminder_due",
  "is_enabled": true,
  "remind_before_minutes": 30
}
```

- **Success Response** (200): Updated preference object

### 8.4 Notification History

#### Get History

`GET /notifications/history`

- **Purpose**: Get notification history for current user
- **Authentication**: Yes
- **Query Parameters**:
  - `page` (integer, default: 1): Page number
  - `page_size` (integer, default: 20, max: 100): Items per page
  - `status_filter` (string, optional): Filter by status
  - `event_type` (string, optional): Filter by event type
- **Success Response** (200):

```json
{
  "items": [
    {
      "id": 1,
      "event_type": "medication_reminder_due",
      "title": "Medication Reminder",
      "message_preview": "Time to take your Aspirin...",
      "channel_name": "My Email",
      "channel_type": "email",
      "status": "sent",
      "attempt_count": 1,
      "error_message": null,
      "created_at": "2025-10-04T08:00:00Z",
      "sent_at": "2025-10-04T08:00:05Z"
    }
  ],
  "total": 50,
  "page": 1,
  "page_size": 20
}
```

---

## 9. Files & Attachments

Base path: `/api/v1/entity-files`

The shared Entity Files subsystem handles attachments across most medical entity types. Files can be stored locally or linked to external document backends (Paperless-ngx, Papra).

Supported `{entity_type}` path values: `lab-result`, `medication`, `condition`, `allergy`, `immunization`, `procedure`, `treatment`, `encounter` (or its alias `visit`), `symptom`, `injury`, `insurance` and `medical-equipment`. Any other value returns `400 Bad Request`.

### Access Control

All file endpoints are **patient-scoped**. The server resolves the patient that owns the parent entity (or, for `/files/{file_id}` paths, the entity the file is attached to) and verifies the caller's access to that patient before returning or mutating anything:

- **Read** operations (list, metadata, view, download, batch counts) require **`view`** access to the owning patient.
- **Write** operations (upload, update metadata, delete, link Paperless/Papra document) require **`edit`** access.

A caller with no access to the patient — or with only `view` access attempting a write — receives `403 Forbidden`. Access covers records the user owns and records shared with them at the required level (see [Section 10 — Sharing & Collaboration](#10-sharing--collaboration)). List/search endpoints only return files whose owning patient the caller can access.

### Files In Another Member's Paperless Or Papra

On a shared patient, a Paperless or Papra file is reached through the caller's own connection. A file is **stored elsewhere** for the caller when another user uploaded or linked it and the caller's connection cannot reach it:

- Paperless: the uploader's saved Paperless URL differs from the caller's (compared with scheme and host case, a default port and a trailing slash ignored; the path is case-sensitive). A saved URL counts even while that user's integration is turned off.
- Papra: the uploader's saved Papra URL differs from the caller's, or the file's organisation is not the caller's saved organisation.

A file the caller uploaded, a local file, and a file with no recorded uploader are never stored elsewhere. For a file stored elsewhere:

- Entity file objects returned by list, get metadata and update metadata have `stored_elsewhere: true`. The value is worked out for the caller, so two users can see different values for one file.
- View and download answer `409` with error code `integration_stored_elsewhere`, without contacting Paperless or Papra.
- Delete removes the file from MediKeep only and answers `Document unlinked successfully`; the document stays in the other member's instance.
- The Papra sync check (`POST /entity-files/sync/papra`) and the Paperless sync check, including its pass over uploads that never got a document, skip it, so it is never marked missing. The Papra sync check reads each file in its own organisation, falling back to the caller's.
- A ZIP export (`GET /export/data` with `include_files=true`) leaves it out and lists it in `FILES_NOT_INCLUDED.txt` as stored in another member's Paperless-ngx or Papra.

Before deleting any other Paperless document, MediKeep reads it through the caller's connection. When that instance holds a document with the file's ID whose original file name (or title) is not the file's name, the file is also only unlinked: the uploader is unknown or their URL changed, so the ID names another document. When the document cannot be read, the delete goes ahead as before.

### Sync Checks

`POST /entity-files/sync/paperless` and `POST /entity-files/sync/papra` check, through the caller's own connection, the files on every patient the caller can **edit** (owned, or shared with `edit` or `full`), on every record type that holds files. View-only shares are not checked, because a check changes the file's status for everyone who sees it. Files stored elsewhere (above) are skipped, and so are files with no recorded uploader on a patient the caller does not own: those were most likely uploaded by the owner into their own instance. The Paperless check first reads the task of each upload that has one and records a finished task the same way `POST /entity-files/processing/update` does (below), so an upload Paperless rejected is marked `duplicate` or `failed`, never left `processing`. Each returns an object mapping each checked file ID to `true` (found, or for Paperless still processing, a `duplicate`, or or an upload whose task just `failed`), `false` (marked `missing`) or `null`. `null` means the check failed and the file is marked `error`, never `missing`; or, for Paperless, that another user's upload was not found and its status is left as it was, because Paperless also answers `404` for a document the caller's account may not view. A Paperless file whose document Paperless answers `404` for is only marked `missing` when the caller uploaded it, or it has no recorded uploader and is on the caller's own patient. A Paperless file with no document ID and no task in progress, such as an upload whose task failed, is marked `missing` on the next check whoever uploaded it, because that needs no answer from Paperless.

`POST /entity-files/processing/update` uses the same patient rule: an upload with no recorded uploader is only resolved on a patient the caller owns.

### List Files for Entity

`GET /entity-files/{entity_type}/{entity_id}/files`

- **Purpose**: List files attached to an entity
- **Authentication**: Yes
- **Success Response** (200): Array of entity file objects, each with `stored_elsewhere` for the caller (see above)

### Upload File to Entity

`POST /entity-files/{entity_type}/{entity_id}/files`

- **Content-Type**: `multipart/form-data`
- **Request Body**:
  - `file` (required): File to upload
  - `description` (optional): File description
  - `category` (optional): Category label
  - `storage_backend` (optional): Storage backend (`local`, `paperless`, `papra`)
- **Max Size**: 1GB
- **Allowed Extensions**: PDF, images, documents, medical imaging (DICOM, NIfTI), video, audio, archives
- **Permission**: `edit` on the owning patient
- **Success Response** (200): Created entity file object
- **Papra duplicates**: Papra keeps one copy of each file's SHA-256 in an organisation and answers a re-upload with HTTP 409 (`document.already_exists`). MediKeep searches by the quoted upload filename, confirms the match by hash, and falls back to at most 5 unfiltered pages of 100 documents. A reused document is stored as a linked attachment (`papra://document/{id}`), so deleting it only unlinks it from MediKeep. If the same Papra document is already on this record, the existing entity file is returned; a non-empty `description` or `category` from the new request is applied, and `sync_status` is refreshed to `synced`. If the existing document cannot be listed, the response is `integration_duplicate_document`

### Get File Metadata

`GET /entity-files/files/{file_id}`

- **Authentication**: Yes
- **Success Response** (200): Entity file object

### View File (Inline)

`GET /entity-files/files/{file_id}/view`

- **Purpose**: Stream file inline (e.g., PDF preview, image display)
- **Authentication**: Yes
- **Content types**: PDF, plain text, CSV, JSON, common image formats, audio and video are sent with `Content-Disposition: inline`. Every other type, including XML, HTML and SVG, is sent as `attachment` because browsers can run script from it. Responses other than PDF, audio and video also carry `Content-Security-Policy: sandbox`.
- **Errors**: `409` with `integration_stored_elsewhere` for a file stored elsewhere

### Download File

`GET /entity-files/files/{file_id}/download`

- **Purpose**: Download file with `Content-Disposition: attachment`
- **Authentication**: Yes
- **Errors**: `409` with `integration_stored_elsewhere` for a file stored elsewhere

### Update File Metadata

`PUT /entity-files/files/{file_id}/metadata`

- **Authentication**: Yes
- **Permission**: `edit` on the owning patient
- **Request Body**: Updatable metadata fields (e.g., `description`, `category`)
- **Success Response** (200): Updated entity file object

### Delete File

`DELETE /entity-files/files/{file_id}`

- **Authentication**: Yes
- **Permission**: `edit` on the owning patient
- **Success Response** (200): File operation result. A linked document or a file stored elsewhere is only unlinked from MediKeep
- **Errors**: when Paperless or Papra does not delete the document, the file is kept and the response carries an `integration_` error code ([13.2](#132-integration-error-responses-paperless-ngx-and-papra)): `400` for a known cause (for example `integration_delete_permission_denied` for a refused delete, `integration_timeout`, `integration_http_error`), `500` with `integration_error` otherwise or when Paperless is turned off for the caller (a Papra file is then removed from MediKeep only and the document stays in Papra). A document the integration no longer has (HTTP 404) counts as deleted
- A `lab-result` file copied from `lab_result_files` also removes the `lab_result_files` row it was copied from (same lab result, same stored file), so the copy is not recreated at the next start

### Deleting the Parent Record

Deleting a record of any supported type through its own `DELETE` endpoint (for example `DELETE /medications/{medication_id}`) also removes its attachments, after the record itself is deleted:

- Locally stored files move to trash (`TRASH_DIR`).
- Paperless-ngx and Papra documents stay in those services; only the link to the record is removed.
- The `entity_files` rows are deleted. Deleting an encounter removes files attached as either `encounter` or `visit`.

The record's response does not change, except `DELETE /lab-results/{lab_result_id}`, which also reports `files_deleted` and `files_preserved`.

Deletes that remove records without going through their own endpoint clean up the same way:

- `DELETE /patient-management/{patient_id}` and `DELETE /users/me`: the attachments of every record of the deleted patient. For `DELETE /users/me`, that is every patient the user owns.
- `DELETE /admin/models/{model_name}/{record_id}` and `POST /admin/bulk/delete`: the attachments of each deleted record. Deleting a `patient` covers all of its records. Deleting a `user` through `DELETE /admin/models/user/{record_id}` covers the records of every patient deleted with them. Deleting an `entity_file` or `lab_result_file` record moves its stored file to trash.

Lab results also have older attachments in `lab_result_files`. Those rows are deleted along with the lab result, and their locally stored files move to trash.

In every delete that removes file records, a locally stored file stays in place while an `entity_files` or `lab_result_files` row outside that delete still points to it. This covers the deletes listed above, `DELETE /entity-files/files/{file_id}` and the legacy lab result file deletes. Paths are compared once resolved, so a relative and an absolute path to the same file match.

Imaging studies of a deleted patient (and `DELETE /imaging-studies/{study_id}`) move their whole study folder to trash as one entry, named `imaging_{patient_id}_{study_instance_uid}`.

The cleanup runs only after the delete has been committed, so if the delete fails the attachments stay in place. A failure during cleanup is logged and does not change the response.

### Batch File Counts

`POST /entity-files/files/batch-counts`

- **Purpose**: Fetch attachment counts for many entities in one call (used by list views)
- **Authentication**: Yes
- **Request Body**: Array of `{entity_type, entity_id}` pairs
- **Success Response** (200): Array of `{entity_type, entity_id, file_count}` objects

### Update Processing Files

`POST /entity-files/processing/update`

- **Purpose**: Finish Paperless-ngx uploads that are still `processing` by reading their task from Paperless
- **Authentication**: Yes
- **Scope**: Only files the caller uploaded, files uploaded by users whose saved Paperless URL is the same as the caller's, on patients the caller can edit (own patients, and patients shared with `edit` or `full`), and files with no recorded uploader on the caller's own patients, checked through the caller's own Paperless connection. An upload in a different Paperless instance is left for its uploader
- **Behaviour**: Only the task whose `task_id` matches the file's task is used. If the task status request fails (Paperless can't be reached or answers with an error), the file stays `processing` with its task kept and is checked again on the next call. If Paperless refuses the task read with `403` (the account lacks the View permission on PaperlessTask), the document is looked up by checksum and upload time instead (see below): when found, the file is `synced`, or `duplicate` if Paperless is a 2.x release and already held the file; otherwise it stays `processing` with its task kept. If no matching task is returned, the file also stays `processing` and is left out of the response. If the task succeeded but gave no usable document ID, the document is looked up by checksum and upload time; when that finds nothing, the file is marked `duplicate` and its task is cleared. If either checksum request fails (Paperless can't be reached, or answers with an error) and no document is linked, the file stays `processing` with its task kept, here and when the task can't be read, and is looked up again on the next call. An account that can never list documents leaves it `processing`. The lookup asks Paperless for documents whose `checksum` is the SHA-256 of the uploaded bytes (Paperless-ngx 3.x), then the MD5 (2.x), both stored on the file when it was uploaded, and only counts a document added within 30 minutes of the upload. A document another file in the same Paperless already holds is skipped, because 3.x keeps a copy of each re-upload. Paperless 2.x rejects a re-upload, so there a match held by another file, or one added before the upload, means `duplicate`; on 3.x the file waits for its own copy, so a 3.x instance with `PAPERLESS_CONSUMER_DELETE_DUPLICATES` on leaves a rejected re-upload `processing` (delete that file; Paperless already holds its content). Files uploaded before MediKeep stored these checksums are not looked up. Returns an empty object when Paperless is not enabled for the caller
- **Success Response** (200): Object mapping each checked file ID to its new status (`synced`, `processing`, `duplicate` or `failed`)

---

## 10. Sharing & Collaboration

### 10.1 Patient Sharing

Base path: `/api/v1/patient-sharing`

#### Share Patient Record

`POST /patient-sharing/`

- **Purpose**: Share a patient record with another user via email invitation
- **Authentication**: Yes
- **Request Body**:

```json
{
  "patient_id": 1,
  "recipient_email": "doctor@example.com",
  "access_level": "view",
  "expiration_date": "2025-12-31",
  "message": "Sharing medical records for consultation"
}
```

- **Access levels**: `view`, `edit`, `full`
- **Success Response** (201): Share invitation object

#### Bulk Invite

`POST /patient-sharing/bulk-invite`

- **Purpose**: Send sharing invitations to multiple recipients at once
- **Authentication**: Yes
- **Request Body**:

```json
{
  "patient_id": 1,
  "recipient_emails": ["doctor1@example.com", "doctor2@example.com"],
  "access_level": "view",
  "expiration_date": "2025-12-31",
  "message": "Sharing medical records for consultation"
}
```

- **Success Response** (200):

```json
{
  "successful_invites": 2,
  "failed_invites": 0,
  "results": [...]
}
```

#### Revoke Access

`DELETE /patient-sharing/{share_id}`

- **Purpose**: Revoke a user's access to a shared patient record
- **Authentication**: Yes
- **Success Response** (200): `{"message": "Access revoked successfully"}`

#### Remove My Access

`DELETE /patient-sharing/remove-my-access/{patient_id}`

- **Purpose**: Remove your own access to a patient record shared with you
- **Authentication**: Yes
- **Success Response** (200): `{"message": "Access removed successfully"}`

#### List Patients Shared With Me

`GET /patient-sharing/shared-with-me`

- **Purpose**: Get all patient records that others have shared with you
- **Authentication**: Yes
- **Success Response** (200): Array of shared patient access objects

#### List Patients I've Shared

`GET /patient-sharing/shared-by-me`

- **Purpose**: Get all patient records you have shared with others
- **Authentication**: Yes
- **Success Response** (200): Array of patient sharing objects with recipient info

#### Get Sharing Statistics

`GET /patient-sharing/stats/user`

- **Purpose**: Get statistics about patient sharing for current user
- **Authentication**: Yes
- **Success Response** (200):

```json
{
  "total_shared_with_me": 3,
  "total_shared_by_me": 5,
  "active_shares": 4,
  "pending_invitations": 2
}
```

#### Cleanup Expired Shares

`POST /patient-sharing/cleanup-expired`

- **Purpose**: Deactivate every expired patient share, across all users
- **Authentication**: Yes (Admin only)
- **Success Response** (200):

```json
{
  "message": "Cleaned up 5 expired shares"
}
```

### 10.2 Invitations

Base path: `/api/v1/invitations`

#### Get Pending Invitations

`GET /invitations/pending`

- **Purpose**: Get all pending invitations for the current user
- **Authentication**: Yes
- **Success Response** (200): Array of pending invitation objects

#### Get Sent Invitations

`GET /invitations/sent`

- **Purpose**: Get all invitations sent by the current user
- **Authentication**: Yes
- **Success Response** (200): Array of sent invitation objects

#### Respond to Invitation

`POST /invitations/{invitation_id}/respond`

- **Purpose**: Accept or reject an invitation
- **Authentication**: Yes
- **Request Body**:

```json
{
  "action": "accept"
}
```

- **Actions**: `accept`, `reject`
- **Success Response** (200): Updated invitation object

#### Revoke Invitation

`POST /invitations/{invitation_id}/revoke`

- **Purpose**: Revoke an invitation you sent (before it's accepted)
- **Authentication**: Yes
- **Success Response** (200): `{"message": "Invitation revoked successfully"}`

#### Cleanup Expired Invitations

`POST /invitations/cleanup`

- **Purpose**: Mark overdue pending invitations as expired, across all users
- **Authentication**: Admin only
- **Success Response** (200):

```json
{
  "message": "Expired 10 old invitations",
  "expired_count": 10
}
```

#### Get Invitation Summary

`GET /invitations/summary`

- **Purpose**: Get summary counts of invitations by status
- **Authentication**: Yes
- **Success Response** (200):

```json
{
  "pending_received": 2,
  "pending_sent": 3,
  "accepted": 10,
  "rejected": 1,
  "expired": 5
}
```

### 10.3 Family History Sharing (V1.5)

Base path: `/api/v1/family-history-sharing`

**Purpose**: Share family medical history with relatives for better health tracking

#### Get My Family History

`GET /family-history-sharing/mine`

- **Purpose**: Get all family history accessible to current user (owned + shared)
- **Success Response** (200):

```json
{
  "owned_family_members": [...],
  "shared_family_members": [...],
  "total_owned": 5,
  "total_shared": 3
}
```

#### Get Family Member Shares

`GET /family-history-sharing/{family_member_id}/shares`

- **Purpose**: Get list of users who have access to this family member's history
- **Success Response** (200): Array of share objects with user info

#### Share Family Member

`POST /family-history-sharing/{family_member_id}/shares`

- **Purpose**: Share a family member's history with another user
- **Request Body**:

```json
{
  "shared_with_user_id": 5,
  "permission_level": "view",
  "notes": "Sharing father's medical history"
}
```

- **Permission levels**: `view`, `edit`
- **Success Response** (201): Created share object

#### Revoke Family History Access

`DELETE /family-history-sharing/{family_member_id}/shares/{user_id}`

- **Purpose**: Remove a user's access to family member history
- **Success Response** (200): `{"message": "Access revoked successfully"}`

#### Remove My Access

`DELETE /family-history-sharing/shared-with-me/{family_member_id}/remove-access`

- **Purpose**: Remove own access to shared family history
- **Success Response** (200): `{"message": "Access removed successfully"}`

#### Bulk Invite

`POST /family-history-sharing/bulk-invite`

- **Purpose**: Invite multiple family members at once
- **Request Body**:

```json
{
  "family_member_ids": [1, 2, 3],
  "recipient_emails": ["sibling1@example.com", "sibling2@example.com"],
  "permission_level": "view",
  "message": "Sharing our family medical history"
}
```

- **Success Response** (200):

```json
{
  "successful_invites": 5,
  "failed_invites": 1,
  "results": [...]
}
```

#### Get Family Member Details

`GET /family-history-sharing/{family_member_id}/details`

- **Purpose**: Get detailed family member information with medical history
- **Success Response** (200): Family member object with full medical history

#### Get Family History Shared With Me

`GET /family-history-sharing/shared-with-me`

- **Purpose**: Get all family history shared with current user by others
- **Success Response** (200): Array of shared family member objects

#### Get My Own Family Members

`GET /family-history-sharing/my-own`

- **Purpose**: Get only family members owned by current user
- **Success Response** (200): Array of owned family member objects

#### Get Family History I've Shared

`GET /family-history-sharing/shared-by-me`

- **Purpose**: Get family history records that current user has shared with others
- **Success Response** (200): Array of family members with share information

---

## 11. Search & Tags

### 11.1 Search

Base path: `/api/v1/search`

#### Global Search

`GET /search/`

- **Purpose**: Search the active (or specified) patient's records in one request. Results are grouped by record type.
- **Query Parameters**:
  - `q` (string, optional): Search text, matched case-insensitively as a substring of each record type's searchable text fields (such as name, notes and description) and its tags; `%` and `_` match literally. Omit it to list records.
  - `types` (array, optional): Record types to search; repeat the parameter for several. Default: all of `medications`, `conditions`, `lab_results`, `procedures`, `immunizations`, `treatments`, `encounters`, `allergies`, `injuries`, `symptoms`, `medical_equipment`, `blood_donations`, `vitals`
  - `patient_id` (integer, optional): Patient to search (must be accessible to the caller)
  - `sort` (string, default: `relevance`): `relevance`, `date_desc`, `date_asc`, `title`
  - `date_from`, `date_to` (ISO date, optional): Restrict to records dated within the range
  - `skip` (integer, default: 0), `limit` (integer, default: 20, max: 100): Pagination, applied per record type
- **Success Response** (200):

```json
{
  "query": "ankle",
  "total_count": 1,
  "results": {
    "injuries": {
      "count": 1,
      "items": [
        {
          "id": 3,
          "type": "injury",
          "injury_name": "Sprained ankle",
          "body_part": "Ankle",
          "severity": "moderate",
          "status": "active",
          "date_of_injury": "2026-09-01",
          "tags": [],
          "highlight": "Sprained ankle",
          "score": 0.9
        }
      ]
    }
  },
  "pagination": { "skip": 0, "limit": 20, "has_more": false }
}
```

Only the groups for the requested `types` appear in `results`. Injuries without a `date_of_injury` and equipment without a `prescribed_date` sort after dated records in both date directions.

Blood donation items (`type: "blood_donation"`) carry `donation_type` (the raw enum value, e.g. `whole_blood`), `location` and `donation_date`; `q` matches the donation type, location, notes and tags. `highlight` is the donation type code.

Code columns stored in snake_case (blood donation `donation_type`, equipment `equipment_type`) also match `q` with spaces in place of underscores, so `whole blood` finds `whole_blood`.

### 11.2 Tags

Base path: `/api/v1/tags`

**Note**: Tags are stored directly on entities (medications, lab results, conditions, etc.) as arrays. The tags API provides cross-entity tag management, search, and autocomplete functionality.

**Scoping**: Each user has their own tag registry (`user_tags`, unique per user and tag name). The read endpoints (`/popular`, `/autocomplete`, `/suggestions`) return only the calling user's tags, and usage counts include only records of patients that user owns. Two users can have the same tag name without seeing each other's tags.

**Bulk changes** (`/rename`, `/delete`, `/replace`): change only records of patients the caller owns, never a patient shared with them. Each runs in one transaction: on any error nothing is saved and the endpoint returns 500. A changed record keeps its `updated_at`. Each writes one activity entry (entity type `tag`) per patient whose records changed, naming the tags and the number of records; these appear in the patient's recent activity and in the admin audit log.

#### Get Popular Tags

`GET /tags/popular`

- **Purpose**: Get the calling user's tags, ordered by usage across their owned patients
- **Authentication**: Yes
- **Query Parameters**:
  - `entity_types` (array, default: all types): Entity types to count usage in (lab_result, medication, condition, procedure, immunization, treatment, encounter, allergy, injury, symptom, medical_equipment, blood_donation)
  - `limit` (integer, default: 20, max: 50): Maximum number of tags
- **Success Response** (200): Each tag name appears at most once.

```json
[
  {
    "id": 12,
    "tag": "cardiology",
    "color": "#e03131",
    "usage_count": 25,
    "entity_types": ["medication", "condition"]
  },
  {
    "id": 7,
    "tag": "routine",
    "color": null,
    "usage_count": 18,
    "entity_types": ["lab_result", "immunization"]
  }
]
```

#### Search by Tags

`GET /tags/search`

- **Purpose**: Search the active (or specified) patient's records by exact tag, newest first
- **Authentication**: Yes
- **Query Parameters**:
  - `tags` (array, required): Tags to search for
  - `entity_types` (array, default: all types): Entity types to search (same values as `/tags/popular`)
  - `limit_per_entity` (integer, default: 10, max: 20): Max results per entity type
  - `match_mode` (string, default: `any`): `any` matches records with at least one tag, `all` records with every tag
- **Success Response** (200): Every column of each matching record. An unknown entity type returns an empty list.

```json
{
  "medication": [
    { "id": 1, "medication_name": "Aspirin", "tags": ["cardiology", "daily"] }
  ],
  "condition": [
    { "id": 3, "diagnosis": "Hypertension", "tags": ["cardiology", "chronic"] }
  ],
  "lab_result": []
}
```

#### Autocomplete Tags

`GET /tags/autocomplete`

- **Purpose**: Get the calling user's tags that start with the typed prefix (case-insensitive; `%` and `_` match literally)
- **Authentication**: Yes
- **Query Parameters**:
  - `q` (string, required, min: 1, max: 50): Query string
  - `limit` (integer, default: 10, max: 20): Maximum suggestions
- **Success Response** (200):

```json
["cardiology", "cardiac", "cardio-checkup"]
```

#### Get Tag Suggestions

`GET /tags/suggestions`

- **Purpose**: Get the calling user's most-used tag names
- **Authentication**: Yes
- **Query Parameters**:
  - `entity_type` (string, optional): Suggest tags for specific entity type
  - `limit` (integer, default: 20, max: 50): Maximum suggestions
- **Success Response** (200):

```json
["routine", "annual", "follow-up", "urgent", "cardiology"]
```

#### Rename Tag

`PUT /tags/rename`

- **Purpose**: Rename a tag on the caller's records (see **Bulk changes** above). A record that already has `new_tag` keeps one copy. If the caller already has `new_tag` in their registry, `old_tag` is merged into it
- **Authentication**: Yes
- **Query Parameters**:
  - `old_tag` (string, required): Current tag name to rename
  - `new_tag` (string, required): New tag name
- **Success Response** (200):

```json
{
  "message": "Successfully renamed 'cardio' to 'cardiology'",
  "records_updated": 15
}
```

#### Delete Tag

`DELETE /tags/delete`

- **Purpose**: Remove a tag from the caller's records and registry (see **Bulk changes** above). A record left with no tags has `tags: []`
- **Authentication**: Yes
- **Query Parameters**:
  - `tag` (string, required): Tag name to delete
- **Success Response** (200):

```json
{
  "message": "Successfully deleted tag 'old-tag'",
  "records_updated": 8
}
```

#### Replace Tag

`PUT /tags/replace`

- **Purpose**: Replace one tag with another on the caller's records (see **Bulk changes** above). Each changed record's tags end up sorted with no duplicates. `old_tag` leaves the registry and `new_tag` joins it
- **Authentication**: Yes
- **Query Parameters**:
  - `old_tag` (string, required): Tag to replace
  - `new_tag` (string, required): Replacement tag
- **Success Response** (200):

```json
{
  "message": "Successfully replaced 'cardio' with 'cardiology'",
  "records_updated": 15
}
```

#### Create Tag

`POST /tags/create`

- **Purpose**: Create a new tag in the user tags registry
- **Authentication**: Yes
- **Request Body**:

```json
{
  "tag": "new-category"
}
```

- **Success Response** (200):

```json
{
  "message": "Successfully created tag 'new-category'",
  "tag": "new-category"
}
```

---

## 12. Reports & Export

### 12.1 Custom Reports

Base path: `/api/v1/custom-reports`

#### Data Summary

`GET /custom-reports/data-summary`

Counts and the first 250 records (newest first) of each record type for the
active patient, used by the report builder to pick records. Filters narrow both
the counts and the records.

- **Query Parameters** (all optional):
  - `start_date`, `end_date` (date): inclusive range on each type's primary date
    (e.g. onset date, date administered, recorded date). Records with no date are
    excluded once a bound is set. Types with no date are not date-filtered.
  - `tags` (string, repeatable): a record matches if it has any of the tags
    (case-insensitive). Types without tags show 0. Practitioners and pharmacies
    are never filtered.
- **Errors**: `422` for an end date before the start date, or an invalid tag list
  (more than 50 tags, or a tag over 100 characters).

#### Preview Count

`POST /custom-reports/preview-count`

How many of the selected records survive the filters. Uses the same filter code
as report generation.

- **Request Body**: same shape as Generate (`selected_records`, `date_range`, `tags`)
- **Success Response** (`200`):

```json
{
  "total": 3,
  "categories": { "medications": 2, "allergies": 1 },
  "matching_ids": { "medications": [4, 9], "allergies": [2] }
}
```

- **Errors**: `403` if a selected record is not accessible to the user, `422` for
  an invalid category or filter.

#### Generate Report

`POST /custom-reports/generate`

- **Request Body**:

```json
{
  "selected_records": [
    { "category": "medications", "record_ids": [4, 9] }
  ],
  "report_title": "Custom Medical Report",
  "date_range": { "start_date": "2025-01-01", "end_date": "2025-12-31" },
  "tags": ["fred"]
}
```

`date_range` and `tags` narrow the selected records (see Data Summary for the
rules). Other options: `trend_charts`, `include_patient_info`,
`include_profile_picture`, `include_summary`, `include_header_footer`.

- **Success Response**: `200` with `application/pdf`
- **No matching records**: `204 No Content` when `date_range` or `tags` leave
  nothing to report (not an error)
- **Errors**: `403` for records the user cannot access, `422` for invalid input

#### Templates

`POST /custom-reports/templates`, `GET /custom-reports/templates`,
`GET|PUT|DELETE /custom-reports/templates/{template_id}`

A template stores the selected record ids and its `report_settings`, which
include `date_range` and `tags`. Templates are a snapshot: the ids are saved
along with the filters, not re-evaluated when loaded.

### 12.2 Export

Base path: `/api/v1/export`

#### Export Data

`GET /export/data`

Exports the current user's active patient; there is no `patient_id` parameter.

- **Query Parameters**:
  - `scope` (string, optional): `all` (default) or one record type, e.g. `medications`, `lab_results`, `imaging_studies`. `GET /export/formats` lists them.
  - `format` (string, optional): `json` (default), `csv` or `pdf`
  - `start_date`, `end_date` (date, optional): Date range filter
  - `include_files` (boolean, optional): Add the records' attached files; the download is a ZIP when there are any (default: false)
  - `include_imaging_files` (boolean, optional): Add the DICOM files of the exported imaging studies; ignored unless `scope` is `all` or `imaging_studies`. The download is a ZIP when there are any (default: false)
  - `include_patient_info` (boolean, optional): Default: true
  - `unit_system` (string, optional): `imperial` (default) or `metric`
- **Success Response**: File download
- **Error Responses**:
  - `413`: `include_imaging_files` is set and the studies in the date range total more than `IMAGING_EXPORT_MAX_SIZE` bytes
- **Encounters**: each exported visit carries `upcoming` (boolean, true when dated after today in the server timezone). CSV shows it as a Yes/No column; the PDF shows it only on upcoming visits. `time` is the visit start as `HH:MM`, or empty for an all-day visit.
- **Imaging studies** (`imaging_studies` scope): one entry per study with `name` (the user's title, else the DICOM description, else the modalities), `description`, `study_date`, `modalities`, `body_part`, `institution`, `referring_physician`, `accession_number`, `practitioner`, `series`, `images`, `report`, `notes`, `tags`, `study_instance_uid`, and the names of linked records in `linked_visits` (reason and date), `linked_procedures`, `linked_conditions` and `linked_lab_results`. With `include_imaging_files`, each study's files are stored uncompressed under `imaging/{study date}_{name}/{series number}_{modality}_{series description}/{image number}.dcm`, listed in `attachments/INDEX.csv` with the attachments; files missing on disk are listed in `FILES_NOT_INCLUDED.txt`. The date range filters on `study_date`; studies come out newest first, with undated studies last. CSV and PDF join `tags` with `, ` and the other lists with `; `.

#### Export Summary

`GET /export/summary`

Record counts per scope for the active patient in `data.counts`, and `data.imaging_files` with `studies` (imaging studies that have files) and their `total_bytes` (no date range) and `max_bytes` (`IMAGING_EXPORT_MAX_SIZE`).

#### Bulk Export

`POST /export/bulk`

- **Request Body**: `scopes` (list), `format`, `start_date`, `end_date`, `include_patient_info`, `unit_system`, and `include_imaging_files` (default false; used when `scopes` contains `imaging_studies`)
- **Success Response**: ZIP with one file per scope plus the records' attachments
- **Error Responses**: `413` as for `GET /export/data`

---

### 12.3 Health Record Import

Base path: `/api/v1/health-records`

Imports records exported from another system. Each upload is converted to a
FHIR R4 Bundle by a format importer, then resource mappers write MediKeep rows
and an `import_provenance` row per record. Formats and resource types are added
by registering importers and mappers.

C-CDA documents and MyChart zips are converted by the
[healthrecord-bridge](https://github.com/barkerd427/healthrecord-bridge) package,
pinned in `requirements-import.txt`, where every package is pinned by sha256
hash. It is installed in the Docker image; on a
bare install it is optional, and the `ccda` format is only listed when it is
present.

#### Import Formats

`GET /health-records/import/formats`

- **Purpose**: List supported upload formats and the size limit
- **Authentication**: Yes
- **Success Response** (200):
```json
{
  "formats": [
    {"key": "fhir_bundle", "name": "FHIR R4 Bundle (JSON)", "extensions": ["json"]},
    {"key": "ccda", "name": "C-CDA document or MyChart export (XML, zip)", "extensions": ["xml", "zip"]}
  ],
  "max_file_size_bytes": 52428800
}
```

#### Preview Import

`POST /health-records/patient/{patient_id}/import/preview`

- **Purpose**: Report what an import would create, skip or change, without writing
- **Authentication**: Yes (edit access to the patient)
- **Request**: multipart form with `file` and optional `format_key` (auto-detected when omitted)
- **Success Response** (200):
```json
{
  "source": "fhir",
  "format_key": "fhir_bundle",
  "total_resources": 4,
  "counts": {"condition": {"new": 2, "duplicate": 0, "changed": 0, "edited": 0}},
  "unsupported": {"Observation": 1},
  "patient": {"full_name": "Jane Sampleton", "birth_date": "1980-04-12", "gender": "female"},
  "warnings": []
}
```
- **Notes**: `changed` counts rows that exist but differ, either because the file changed or because the row was edited in MediKeep; `edited` is the part of `changed` that execute skips by default. A visit's stored `visit_time` or `duration_minutes` is not counted as an edit when the last file written to the visit gave no storable value for it. A visit matched by its id that is not edited and whose update would change no hashed value, because its only differences are a `visit_time` or `duration_minutes` the file does not give, or the file gives the `visit_time` or `duration_minutes` the row already holds, counts as `duplicate` (execute: `skipped_duplicate`); execute still sets its provenance hash to the file's, so that file then counts as the last file written to the visit. A resource repeated within one file counts as `duplicate` after its first copy; two encounters from the same source with different ids are never copies of each other (a C-CDA encounter has an id only when it has an `identifier`), and an encounter with an id is not a copy of an earlier encounter without one (it can still match a stored row). Resource types without a mapper are counted under `unsupported` and produce no warning. `warnings` includes a line when the file's patient name or birth date differs from the selected patient, one line per entry whose `resourceType` is missing or not a string (also counted under `unsupported.invalid`), per resource whose mapper failed on it (`Skipped <type>/<id>: could not be mapped`) and per mapped row that failed validation, one line for each kind of current no-known-allergies statement in the file (such as food) and one for a no-known-medications statement, whose entries are skipped, a `Skipped` line for a medication order not to give a drug, which is skipped, one for a medication that is skipped because the file has differing `Medication` resources for its `medicationReference`, one line for the Encounters left out (no full valid date, a planned visit dated before today in the server timezone (`TZ`), or a status other than finished, arrived, triaged, in-progress, onleave or planned: the line that starts `Encounters: visits without a full, valid date`), and one per visit with no reason or type (no coding display or text of at least two characters), which is imported with the reason `Visit` (`Encounter/<id>: no visit reason or type in the file, 'Visit' is used`). For C-CDA input it also has one line per unconverted section that has entries, per converted section marked with a `nullFlavor`, and per section and reason for skipped entries, with a count; past 20 such lines the rest are counted in one more line, and when a zip holds several documents each line starts with the document's path in the zip. Not every skipped resource gets a line: a condition, allergy or medication with no name and no code, a withdrawn condition, allergy or medication (refuted, entered in error or cancelled) that is not one of the no-known statements above and a `MedicationRequest` that a `MedicationStatement` covers are skipped without a warning, as listed under Supported Resources. Warnings never carry parser or mapper error text. A `.zip` is taken as C-CDA without being read when the format is auto-detected, so a damaged one, or one with no C-CDA document in it (`The zip file contains no C-CDA documents`), gets its own 400 message with or without `format_key`. A zip is read in memory, with a cap of 500 entries; only entries whose name ends in `.xml`, in any case, are read, stored or deflate ones only (a zip with an `.xml` entry in another method, such as bzip2 or LZMA, is refused, since those cannot be unpacked in bounded pieces, while the method of an entry that is not read, such as a PDF, is not checked), with a cap on the XML documents it reads of 50 MB each and 250 MB in total once unpacked; the path of every entry and the size and method of every `.xml` entry are checked before the first document is read or converted; the upload itself is limited to 50 MB like any other file; an XML entry counts as a C-CDA when its root element is `ClinicalDocument` and the namespace bound to that element is the CDA one, whatever the length of the prolog before it, and other XML entries are skipped; every such document is converted and the bundles are merged by resource type and id, newest document last (by its date, then its place in the archive) so that its copy of an entry two documents share is the one kept, except that a Patient keeps the most exact `birthDate` any of the documents gives for its id, with a warning that counts the records whose copies differed, a separate one for records whose kept copy comes from a dated document and a differing copy from a document with no date, which may be the newer one, and a third for records whose differing copies come from documents with the same date or no date, where the place in the archive decided (a record is counted once, in the last of these that applies); the upload is rejected if any document cannot be read. Every Patient record in the file is compared with the selected patient, and the birth date decides who is a different person. A `birthDate` given as `YYYY` or `YYYY-MM` is compared as far as it goes: it is a different birth date when its year or month differs from the selected patient's, and otherwise it is treated as no readable birth date is, except that a Patient with it is not reported as unchecked or as checked by name only. Patients are left out only when the file holds both a Patient with the selected patient's birth date and a Patient with a different one; the latter are then left out of both preview and execute. A Patient with no readable birth date is never left out and does not count as having the selected patient's birth date. With someone left out, only records that can be attributed are kept: a resource whose `subject` or `patient` reference resolves to a left-out Patient is dropped, one whose reference resolves to a kept Patient is kept, one with neither field, or with `null` in it, is kept when its type is one the import does not store (an Organization, a Medication) and dropped as unidentified when its type is one under Supported Resources (a Condition with no `subject`), which would be written as a row of the selected patient, and one whose `subject` or `patient` holds any other value that resolves to no Patient in the file is dropped as unidentified. A Provenance is dropped when any of its `target`s resolves to a left-out Patient. A reference resolves to a Patient by the exact `fullUrl` of its entry, or by id from `Patient/<id>`, an absolute URL ending in `/Patient/<id>` (each optionally followed by `/_history/<version>`), `urn:uuid:<id>` or `urn:oid:<id>`; a reference to another resource type, a contained (`#`) reference and a logical reference with only an `identifier` or `display` resolve to none. `warnings` then starts with a `Left out N records whose patient could not be identified in the file.` line when there are any, followed by a `Left out N records for <name>` line per person who had records left out (a left-out Patient that no record names gets no line), which gives the birth date at the precision the file has it and adds up Patients with the same name and birth date, and `total_resources`, `counts`, `unsupported` and `patient` describe only what is kept. When a left-out Patient and a kept Patient have the same id or the same `fullUrl`, records cannot be attributed and both endpoints answer 400. A Patient with the selected patient's birth date and a different name is kept and gets the name warning. When no Patient has the selected patient's birth date and the differing birth dates in the file can all be one person's (any two are equal, or one is the year or year and month of the other), the file is about one person and is imported whole with the name and birth date warnings, as a file with a single Patient is; when no Patient has it and two of the differing birth dates cannot be one person's, both endpoints answer 400 and nothing is written. For a zip, both endpoints also answer 400 before merging in three cases: two documents use the same resource type and id for records whose `subject` or `patient` reference, each resolved as `Patient/<id>` within its own document, names Patients with different ids, unless both Patients have a full `YYYY-MM-DD` birth date and it is the same day, where a Patient's birth date is the most exact one any document gives for its id, since merging could replace one person's record with another's, who may then be left out; or two documents have a Patient with the same id and birth dates that cannot be one person's, since merging would make one Patient of two people; or two documents have a resource with the same id, of a type that a stored record reads through a reference (a `Medication` named by `medicationReference`), whose copies differ in anything but `meta`, where a document whose records refer to that id, other than by a `#<id>` reference, without holding the resource counts as holding a differing copy, unless the copies' Patients have the same id or the same full birth date, since one person's medication would otherwise take its drug from another person's document. A copy of such a resource goes by the Patient of its document that its `subject` or `patient` names, else by the one Patient of its document, and a copy that names none in a document with no Patient or several confirms nobody. Copies of a record that name a Patient with the same id are merged whatever birth dates the documents give for it, short of that second case. Any other copy with no `subject` or `patient` reference, or one that names a Patient not in its own document, is not checked and is merged, as are copies of such a `Medication` that are the same. So documents that give one person different Patient ids are merged when no record of theirs has the same resource type and id, or when both ids have the same full birth date; with a `YYYY`, a `YYYY-MM` or no readable birth date for either id, such a record is a reason to refuse. A Patient record with a usable name and no readable birth date is compared by name only and gets one line: the name warning when the name differs, and otherwise, when the selected patient has a birth date, `The file has no usable birth date for <name>, so only the name could be checked against the selected patient.`; one with no usable name or birth date gets a warning that it could not be checked. Each distinct patient warning appears once, in the order unidentified line, left-out lines, warnings about the Patients kept, and past 20 of them the rest, left-out lines included, are counted in one more line. Warnings do not block execute: the preview is where the patient is checked.
- **Errors**: `422` for a missing, oversized or wrong-extension file; `400` for a file the importer cannot parse

#### Execute Import

`POST /health-records/patient/{patient_id}/import/execute`

- **Purpose**: Write the records and one provenance row each
- **Authentication**: Yes (edit access to the patient)
- **Request**: multipart form with `file`, optional `format_key`, optional `sections` (comma-separated record types to write, default all) and `skip_edited` (default `true`: leave rows edited in MediKeep alone; a visit's `visit_time` or `duration_minutes` does not count as an edit when the last file written to the visit gave no storable value for it).
- **Success Response** (200):
```json
{
  "source": "fhir",
  "format_key": "fhir_bundle",
  "import_batch_id": "3f2a9c1e4b7d4f0e8a6c2b1d9e5f7a3c",
  "counts": {"condition": {"created": 2, "updated": 0, "skipped_duplicate": 0, "skipped_edited": 0}},
  "unsupported": {"Observation": 1},
  "warnings": []
}
```
- **Notes**: The records, their provenance rows and one activity log entry (`imported` / `health_record_import`) are committed together, so a failure writes nothing. Duplicates are matched on the source record id first, then on a content hash (an encounter with an id is never matched on the hash to a row of the same source with a different id, and a row of that source without an id is matched on the hash by at most one encounter with an id per execute, which normally gives it its id; a C-CDA encounter counts as having an id only when it has an `identifier`, and is otherwise stored without `external_id`); when one resource in the file matches a row by id and another by content, the id match wins regardless of order. A provenance row is only updated by a file from the same source. Two executes of the same file at once can collide on the unique key (patient, record type, source, external id); the second one gets `409`.

#### Supported Resources

| FHIR resource | Record type | Table |
|---|---|---|
| `Condition` | `condition` | `conditions` |
| `AllergyIntolerance` | `allergy` | `allergies` |
| `MedicationStatement`, `MedicationRequest` | `medication` | `medications` |
| `Encounter` | `encounter` | `encounters` |

Decisions where the source and the table do not line up:

- Allergies without a reaction are stored with reaction `Not specified`, since the column is required. Severity comes from the first reaction that has one, then from `criticality` (`high` is severe, `low` is mild), else `none`. Allergies with verification status `refuted` or `entered-in-error` are skipped. An entry that states there are no known allergies is skipped: a refuted entry coded with a SNOMED kind of allergy (`419199007` allergy to substance, `609328004` allergic disposition, `416098002` drug, `414285001` food, `426232007` environmental, `232347008` animal dander, `444316004` seasonal, `12481000132103` biological substance, or a propensity to adverse reactions code), or an entry coded with a SNOMED no-known-allergy situation (`716186003` and every code under it: `409137002` drug, `429625007` food, `428607008` environmental, `428197003` insect, `716220001` animal, `1003774007` latex) that is neither refuted nor entered in error. Unless its clinical status is `inactive` or `resolved`, it adds the warning `Allergies: file states no known <kind>`. A refuted no-known-allergy entry is skipped without a warning.
- RxNorm codes have no column in the medications table; one is written only as the medication name when the file gives no drug name. Statuses `cancelled` and `entered-in-error` are skipped, `not-taken` becomes `cancelled`, `intended` and `draft` become `active`. A `not-taken` statement of SNOMED `410942007` (drug or medicament) is how C-CDA says there are no known medications; it is skipped with the warning `Medications: file states no known medications`, as is a statement or request coded with SNOMED `787481004` (no known medications); a `not-taken` one of that code is a double negative and is skipped without a warning. A `MedicationRequest` with `doNotPerform` is an order not to give the drug and is skipped with a `Skipped MedicationRequest/<id>: ...` warning. A cancelled or entered-in-error entry gets neither warning.
- Routes are mapped from SNOMED codes and common wordings only where one of the values `MedicationBase` accepts fits. The respiratory tract route (`447694001`) is broader than `inhalation`, but maps to it as the closest value; nasal has its own code. Any other route (ophthalmic, vaginal, transdermal and so on) is left empty and kept in the notes as `Route: ...`, with a warning. A SNOMED code decides the route, and the wording only counts when there is no code. A code outside the map leaves the route empty even when the wording names a MediKeep route, and is kept in the notes as `Route: <wording> (SNOMED <code>)` with a warning. When a mapped code comes with wording that names a different route, or wording the importer does not recognize, the wording is kept in the notes and reported; each mapped code's SNOMED CT synonyms (`Oral use`, `Per os`, ...) are recognized. Doses and timing numbers are written in full (`2400000 [iU]`, never `2.4e+06`). A nonzero number of 10^51 or more, or under 10^-50, in size (such as `1e-999990`) is not used: the dose moves on to the next `doseAndRate` entry and then to the sig text, and a timing with such a period or frequency is dropped with a warning. A timing period under one day or hour is written as `N times per day` (or `per hour`), rounded half up.
- A `MedicationRequest` is dropped, without a warning, when a `MedicationStatement` in the same file covers the same drug with the same start date, or when either has no start date, so one prescription does not become two rows. The drug matches on the RxNorm code (read through a referenced `Medication` when needed) when both sides have one, and on the name when either side has none. The check runs after the whole file has been mapped and validated, so only statements that map and pass validation count, whether or not they are already in MediKeep. A `not-taken` statement never counts.
- A condition, allergy or medication whose name is only a code (no text or display) is kept with the code as its name and a warning. One with no name and no code is skipped without a warning. A medication name falls back to `medicationReference.display` when the referenced `Medication` has no name. A `medicationReference` that starts with `#`, spaces around it aside, resolves only inside the resource that carries it: to the first of its contained resources whose id is everything after the `#`, without a check of the contained resource's type, and to nothing when none has that id (as for a bare `#`); it is never looked up in the uploaded bundle. A `medicationReference` of any other form (`Medication/<id>`, `urn:uuid:<id>` or an absolute URL) is never answered by a contained resource: it resolves to the `Medication` entry with that exact `fullUrl`, else to the `Medication` with that id, looked up in the uploaded bundle; an entry of another type with that `fullUrl` plays no part; a target that is left out of the import counts as not found. A `/_history/<version>` after `Medication/<id>`, also at the end of an absolute URL, is not part of the id and names a version: the entry found by `fullUrl` or by id is then used only when its `meta.versionId` is that version or is not a string (a missing one included), and when the bundle has several copies of it that are the same apart from `meta`, the first kept copy with that `meta.versionId` is used, else the first kept copy whose `meta.versionId` is not a string, else the reference is not found; a reference without a version resolves whatever the `meta.versionId`. When the uploaded bundle, resources left out of the import included, has more than one `Medication` entry with the exact `fullUrl` of such a reference, or has none with it and more than one `Medication` with that id, and they differ in anything but `meta` or are nested too deeply to compare, the reference resolves to none of them, whatever version it names, so that a medication never takes its drug from a `Medication` that may be another person's: it is imported under `medicationReference.display` when it has one, like any medication whose reference is not found, and is otherwise skipped with `Skipped <type>/<id>: the file has more than one Medication for its reference, with different content`. Copies that are the same apart from `meta` resolve as one. A medication whose reference is not found for any other reason, and that has no `medicationReference.display` and no drug of its own, is skipped without a warning.
- Conditions with verification status `refuted` or `entered-in-error` are skipped; `provisional`, `differential` and `unconfirmed` are imported with a `Verification: ...` note. Status `remission` becomes `inactive`. An abatement date sets `resolved` unless the status is already `resolved` or `inactive`; an abatement before the onset is dropped with a warning first and does not affect the status. Without a `clinicalStatus` the status is `resolved` when an abatement date remains, else `active`. Values longer than a column allows are cut and reported in `warnings`, except ICD-10 and SNOMED codes, which are never cut: the next code that fits is used, or none.
- Encounters (visits): a concept's name is its first coding display of at least two characters, else its own `text` of at least two characters (for C-CDA, the converter fills `text` from the entry's original text, which can point into the document's narrative and name a clinician or a place); the Encounter's own narrative (`text.div`) is never read; a visit with no name for any reason or type gets the reason `Visit`, with a warning, and a bare code is not used as the reason. A start with a UTC offset (zero included) is converted to the server timezone (`TZ`, UTC when unset or not a known zone name): the stored date and `HH:MM` are the converted ones, and a planned visit is compared with today by the converted date; a start with no offset, a date only, a time that cannot be parsed or a time that cannot be converted gives the written date and no time. A duration is stored only when start and end both carry a UTC offset (zero included) and it is 1–600 minutes; it is left empty, without a warning, when either time has no offset or it is out of range. Statuses `finished`, `arrived`, `triaged`, `in-progress` and `onleave` are imported on any date, and `planned` from today (converted date) in the server timezone (`TZ`) on, so future-dated visits arrive as upcoming visits; any other status, a planned visit dated before today and a visit without a full, valid date are left out with one warning. Practitioner, location and priority are left empty. The notes hold the names of any further reasons (`Reasons: a; b`) and of the discharge disposition (`Discharge: x`), one line each. Two visits with the same date, start time, reason, visit type and duration become one row, even when their notes differ, unless both have ids from the same source and the ids differ (a C-CDA visit has an id only when it has an `identifier`): those are not merged with each other, normally two rows, so a visit re-exported under a new id normally becomes a second row; when a visit with that content from the other source is already stored, both may match it instead. Within one file, a visit with an id is not a copy of an earlier visit without an id, so such a pair can give two rows. When a visit is updated, whether it was matched by id or by content, the update leaves the stored `visit_time` as it is when the file gives no storable time and the file's date equals the stored `date`; when the file gives no storable time and the dates differ, it writes the file's date and clears `visit_time`, and leaves `reminder_offsets` as they are (offsets that are not whole days do not fire while the visit has no `visit_time`). A stored `duration_minutes` is left as it is when the file gives no storable one, also when the dates differ. Neither the stored `visit_time` nor the stored `duration_minutes` counts as a local edit when the last file written to the visit gave no storable value for it; otherwise a change to it counts as one. A visit with no id is matched only by its content hash (date, `visit_time`, reason, type, duration), so a time added or dropped gives a second visit.
- Every mapped row is validated through the record type's create schema (`ConditionCreate`, `AllergyCreate`, `MedicationCreate`, `EncounterCreate`) before it is written; a row that fails is skipped with `Skipped <type>/<id>: failed validation`. Only the failing field names and error types are logged, never the values. Condition, allergy and medication onset and end dates after today, which those schemas reject, are dropped by the mapper with a warning so the rest of the row still imports.
- The content hash is taken from the file's validated values and covers every column a re-import overwrites, so an edit to any of them marks the row as changed and, by default, leaves it alone; the exceptions are a visit's stored `visit_time` and `duration_minutes`: each is left out of the local-edit comparison when the last file written to the visit gave no storable value for it, so such a value alone neither marks the row edited nor makes it differ (a hand-added time and the same date-only file give a duplicate, not a changed row); any other change (to `date`, `reason`, `visit_type`, or a change to or removal of a `visit_time` or `duration_minutes` the last file gave; case and runs of whitespace are ignored, and numbers are compared by value, see the hash normalisation) still makes the visit edited, and by default it is skipped whole, time included. Columns the encounter mapper does not map (apart from ids and audit timestamps, every column but `date`, `visit_time`, `reason`, `visit_type`, `duration_minutes` and `notes`: practitioner, location, priority, reminders, diagnosis and the like) are outside the hash and never set from the file: an import leaves them at their defaults on create and never writes them on update. `notes`, `tags`, a condition's `condition_name` and a medication's `medication_type` are never overwritten: when mapped, the source sets them only when the row is created. A change to a visit's notes is not an edit, because notes are not hashed. The provenance hash is that of the file's values (no time or duration when the file gave none), not necessarily of what the row holds.

## 13. Integrations

### 13.1 Paperless-ngx

Base path: `/api/v1/paperless`

#### Upload to Paperless

`POST /paperless/upload`

- **Request Body**:

```json
{
  "document_id": 123,
  "tags": ["medical", "lab-results"],
  "correspondent": "LabCorp"
}
```

#### Sync from Paperless

`POST /paperless/sync`

#### List Paperless Documents

`GET /paperless/documents`

#### Paperless Settings

`GET /paperless/settings` · `PUT /paperless/settings`

- **Authentication method**: `paperless_auth_method` is `token` or `basic_auth`. Only the
  chosen method's saved credentials are used for every Paperless request, so a saved token
  no longer takes priority once `basic_auth` is chosen (and the other way round). Both
  credential sets are kept when switching. Users who never chose a method keep the earlier
  behaviour: a saved token is tried first, and username/password is used if the token cannot be used. Methods are registered in
  `app/services/paperless_auth_methods.py`; the column has no database constraint, so
  adding a method does not need a migration.
- **`PUT` validation**: an unknown `paperless_auth_method` returns `400`, as does a method
  that would have no credentials after the update. Credentials sent in the same request
  count.
- **Response**: both return the method in effect as `paperless_auth_method`.

#### Test Paperless Connection

`POST /paperless/test-connection`

- **Request Body**: `paperless_url`, then either `paperless_api_token`, or
  `paperless_username` and `paperless_password`, or none of them to test saved credentials.
- **`paperless_auth_method`** (optional): which method's saved credentials to test when
  none are sent. Defaults to the stored choice. An unknown value returns `422`; a method
  with no saved credentials returns `400`.
- **Errors**: `400` with `X-Error-Code: integration_credentials_unusable` when the saved
  credentials cannot be decrypted (see the error table in 13.2).
- **Warnings**: when the account can connect but Paperless refuses to let it read upload
  tasks, the test still succeeds and the response adds
  `"warnings": ["task_permission_missing"]`. Without that permission MediKeep cannot read
  an upload's result and has to find the document by checksum.

### 13.2 Integration Error Responses (Paperless-ngx and Papra)

Linking, uploading, deleting and searching documents in Paperless-ngx or Papra
(`POST /entity-files/{type}/{id}/files`, `.../link-paperless`, `.../link-papra`,
`DELETE /entity-files/files/{file_id}`, `GET /papra/documents/search`) answer a failure
with a message that says what went wrong and an `error_code` that identifies it:

```json
{
  "data": null,
  "status": "FAIL",
  "message": "Unable to connect to Papra: connection refused. Check that Papra is running and that the URL and port are correct.",
  "error_code": "integration_connection_refused",
  "description": "HTTP 400 error occurred",
  "detail": null
}
```

- **Status**: `400`. These are never `401`: the frontend treats any `401` from this
  API as an expired MediKeep session and signs the user out. An unrecognised
  failure is still a generic `500` (for example `Failed to upload to paperless`). A
  delete answers an unrecognised failure with `500` and `integration_error`.
- **`POST /papra/test-connection` is the exception.** It reports a rejected API token, a
  blocked redirect, or an unreachable server as HTTP `200` with
  `{"status": "error", "message": "..."}` and no `error_code`, because the settings page
  shows the message next to the form. The messages are fixed text written in this codebase.
  Only a blocked URL (`integration_url_blocked`, HTTP `400`) and an unexpected error
  (HTTP `500`) follow the contract on this page.
- **No upstream text**: the integration URL is user-configured and may point at any
  service reachable from the server, so nothing the other end wrote (response bodies,
  library error strings) is returned. The message is built from text written in this
  codebase, the kind of connection failure, and an upstream HTTP status number. The full
  error is written to the server log.
- **Clients**: every `error_code` starting with `integration_` carries a message that is
  safe to show as written. Codes are stable: new ones are added, existing ones are not
  renamed.

| `error_code` | Meaning |
| --- | --- |
| `integration_auth_failed` | The token or credentials were rejected (HTTP 401/403 from the integration; for a delete, HTTP 401 only) |
| `integration_credentials_unusable` | No usable credentials: the saved ones cannot be decrypted (for example after `SECRET_KEY` changed) or none were provided. Raised before any request is made; HTTP `400` |
| `integration_connection_refused` | Nothing is listening at that address and port |
| `integration_host_unreachable` | No route to the host |
| `integration_dns_failed` | The host name could not be resolved |
| `integration_timeout` | The request timed out |
| `integration_tls_error` | The TLS certificate could not be verified |
| `integration_redirect_blocked` | The server redirected to a different address |
| `integration_url_blocked` | The configured URL is not allowed (private, link-local or insecure address) |
| `integration_connection_failed` | The connection failed for another reason |
| `integration_http_error` | The integration answered with an unexpected HTTP status (named in the message) |
| `integration_duplicate_document` | Upload rejected: the document already exists. For Papra this is returned only when the existing document could not be found to attach |
| `integration_unsupported_format` | Upload rejected: file type not supported |
| `integration_file_too_large` | Upload rejected: file too large |
| `integration_permission_denied` | Upload rejected: no permission |
| `integration_delete_permission_denied` | `DELETE /entity-files/files/{file_id}`: the integration refused the delete with HTTP 403 (Paperless: the account needs the Delete permission on Documents; Papra: the API key needs permission to delete documents). The file is kept |
| `integration_task_permission_denied` | `GET /paperless/tasks/{task_uuid}/status`: the Paperless account may not read upload tasks (it needs the View permission on PaperlessTask) |
| `integration_stored_elsewhere` | View or download (`409`): the file is in another member's Paperless or Papra, which the caller's connection cannot reach |
| `integration_storage_full` | Upload rejected: the integration is out of storage |
| `integration_processing_failed` | Upload accepted but processing failed |
| `integration_network_error` | Upload failed on the network |
| `integration_upload_failed` | Upload rejected for a reason that is not classified |
| `integration_error` | The integration reported an error with no further classification |

Code and message travel in the `X-Error-Code` header and are copied into the body by the
global error handler, as for the authentication codes.

---

## 14. System & Utilities

### 14.1 System

#### Liveness Check

`GET /health`

Served from the application root, not under `/api/v1`. Used by the Docker
`HEALTHCHECK` and the compose healthcheck.

- **Authentication**: No
- **Purpose**: Confirm the process is serving requests; does not check the database
- **Success Response** (200):

```json
{
  "status": "ok",
  "app": "MediKeep",
  "version": "0.71.0"
}
```

#### Unknown API Paths

A `GET` to any `/api/...` path that matches no endpoint returns 404 in the
standard error format with `error_code` `NOT-404`.

Base path for the endpoints below: `/api/v1/system`

#### Health Check

`GET /system/health`

- **Authentication**: No
- **Purpose**: Basic system health check
- **Success Response** (200):

```json
{
  "status": "healthy",
  "timestamp": "2025-10-19T12:00:00Z",
  "logging_system": {
    "current_level": "INFO",
    "level_valid": true,
    "categories_configured": 2
  }
}
```

#### Version Information

`GET /system/version`

- **Authentication**: No
- **Purpose**: Get application version information
- **Success Response** (200):

```json
{
  "app_name": "MediKeep",
  "version": "0.40.0",
  "timestamp": "2025-10-19T12:00:00Z"
}
```

#### Log Level Configuration

`GET /system/log-level`

- **Authentication**: No
- **Rate Limit**: 60 requests/minute per IP
- **Purpose**: Get current logging configuration for frontend integration
- **Success Response** (200):

```json
{
  "current_level": "INFO",
  "available_levels": ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"],
  "default_level": "INFO",
  "categories": ["app", "security"],
  "log_level_numeric": 20,
  "timestamp": "2025-10-19T12:00:00Z",
  "rate_limit_info": {
    "requests_remaining": 59,
    "requests_limit": 60,
    "window_seconds": 60,
    "reset_time": "2025-10-19T12:01:00Z"
  }
}
```

- **Error Response** (429 - Rate Limit Exceeded):

```json
{
  "detail": "Rate limit exceeded. Maximum 60 requests per minute."
}
```

- **Headers** (on rate limit):
  - `X-RateLimit-Limit`: 60
  - `X-RateLimit-Remaining`: 0
  - `X-RateLimit-Reset`: Unix timestamp
  - `Retry-After`: Seconds until reset

#### Log Rotation Configuration

`GET /system/log-rotation-config`

- **Authentication**: Yes (Admin only)
- **Purpose**: Get current log rotation configuration and status
- **Success Response** (200):

```json
{
  "rotation_method": "python",
  "logrotate_available": false,
  "configuration": {
    "method": "auto",
    "size": "5M",
    "time": "daily",
    "backup_count": 30,
    "compression": true,
    "retention_days": 180
  },
  "log_directory": "E:\\path\\to\\logs",
  "log_files": {
    "app": {
      "path": "E:\\path\\to\\logs\\app.log",
      "size_bytes": 1048576,
      "size_mb": 1.0,
      "exists": true
    },
    "security": {
      "path": "E:\\path\\to\\logs\\security.log",
      "size_bytes": 524288,
      "size_mb": 0.5,
      "exists": true
    }
  },
  "features": {
    "size_based_rotation": true,
    "time_based_rotation": false,
    "compression": false,
    "hybrid_rotation": false
  },
  "notes": {
    "python_rotation": "Size-based only, fallback for development/Windows",
    "logrotate_rotation": "Full features including time-based and compression"
  },
  "timestamp": "2025-10-19T12:00:00Z"
}
```

- **Use Cases**:
  - Monitor log file sizes and rotation status
  - Verify which rotation method is active (logrotate vs Python)
  - Check if log rotation features are working correctly
  - Troubleshoot log management issues

#### System Backup

`POST /system/backup`

- **Authentication**: Yes (Admin only)

#### System Restore

`POST /system/restore`

- **Authentication**: Yes (Admin only)

#### Get Release Notes

`GET /system/releases`

- **Authentication**: No (public information)
- **Purpose**: Get application release notes from GitHub, and whether a newer release exists
- **Query Parameters**:

| Parameter | Type    | Default | Description                                         |
| --------- | ------- | ------- | --------------------------------------------------- |
| limit     | integer | 10      | Maximum number of releases to return (capped at 20) |

- **Success Response** (200):

```json
{
  "releases": [
    {
      "tag_name": "v0.58.0",
      "name": "v0.58.0",
      "body": "## Changes\n- Feature X\n- Bug fix Y",
      "published_at": "2026-03-15T00:00:00Z",
      "html_url": "https://github.com/afairgiant/MediKeep/releases/tag/v0.58.0",
      "prerelease": false
    }
  ],
  "current_version": "0.58.0",
  "latest_version": "v0.59.0",
  "whats_new_popup_enabled": true,
  "timestamp": "2026-03-15T12:00:00Z"
}
```

- `latest_version` is the newest stable (non-prerelease) release tag above `current_version`,
  or `null` when the installed version is the latest or the admin turned off **Check for
  updates** (`release_check_enabled`). The check covers every release fetched from GitHub,
  not just the `limit` returned. `releases` is returned either way.
- `whats_new_popup_enabled` mirrors the admin setting **Show release notes after an upgrade**.
- **Error Handling**: Returns empty releases list on GitHub API failure (graceful degradation).

### 14.2 Utils

Base path: `/api/v1/utils`

#### Get Timezone Information

`GET /utils/timezone-info`

- **Purpose**: Get facility timezone information for proper date/time handling
- **Authentication**: No
- **Success Response** (200):

```json
{
  "timezone": "America/New_York",
  "utc_offset": "-05:00",
  "current_time": "2025-10-19T14:30:00-05:00",
  "is_dst": false
}
```

### 14.3 Frontend Logs

Base path: `/api/v1/frontend-logs`

**Purpose**: Centralized logging for frontend events, errors, and user actions.

#### Log Frontend Event

`POST /frontend-logs/log`

- **Purpose**: Log frontend events and errors from the React frontend
- **Authentication**: No. A `user_id` in the body is unverified: it is logged as `client_user_id`, never as the user
- **Rate Limit**: 600 requests/minute per IP, shared with `/frontend-logs/error`
- **Size limits**: `message` is truncated in the log line
- **Request Body**:

```json
{
  "level": "error",
  "message": "JavaScript error occurred",
  "category": "error",
  "timestamp": "2025-10-19T14:30:00Z",
  "url": "/dashboard",
  "user_agent": "Mozilla/5.0...",
  "stack_trace": "Error: Something went wrong\n    at Component.render...",
  "user_id": 1,
  "session_id": "abc123",
  "component": "PatientList",
  "action": "load_data",
  "details": {
    "patient_id": 123,
    "attempt": 3
  }
}
```

- **Log levels**: `debug`, `info`, `warn`/`warning`, `error`, `critical` (case-insensitive)
- **Categories**: `error`, `user_action`, `performance`, `security`
- **Success Response** (200):

```json
{
  "status": "logged",
  "timestamp": "2025-10-19T14:30:00Z"
}
```

#### Log Frontend Error

`POST /frontend-logs/error`

- **Purpose**: Log frontend errors with detailed context (for React error boundaries)
- **Authentication**: No. Same `user_id`, rate limit and size rules as `/frontend-logs/log`
- **Request Body**:

```json
{
  "error_message": "Cannot read property 'id' of undefined",
  "error_type": "TypeError",
  "stack_trace": "TypeError: Cannot read property 'id'...",
  "component_name": "MedicationList",
  "props": {
    "patientId": 123
  },
  "user_id": 1,
  "url": "/medications",
  "timestamp": "2025-10-19T14:30:00Z",
  "user_agent": "Mozilla/5.0...",
  "browser_info": {
    "name": "Chrome",
    "version": "118.0"
  }
}
```

- **Success Response** (200):

```json
{
  "status": "error_logged",
  "timestamp": "2025-10-19T14:30:00Z"
}
```

#### Log User Action

`POST /frontend-logs/user-action`

- **Purpose**: Log user actions for analytics and audit purposes
- **Authentication**: Yes
- **Request Body**:

```json
{
  "action": "medication_created",
  "component": "MedicationForm",
  "details": {
    "medication_name": "Aspirin",
    "dosage": "100mg"
  },
  "user_id": 1,
  "timestamp": "2025-10-19T14:30:00Z",
  "url": "/medications/new"
}
```

- **Success Response** (200):

```json
{
  "status": "action_logged",
  "timestamp": "2025-10-19T14:30:00Z"
}
```

#### Health Check

`GET /frontend-logs/health`

- **Purpose**: Health check endpoint for frontend logging service
- **Authentication**: No
- **Success Response** (200):

```json
{
  "status": "healthy",
  "service": "frontend_logging",
  "timestamp": "2025-10-19T14:30:00Z"
}
```

### 14.4 Feature Flags

`GET /features`

- **Authentication**: Required
- **Purpose**: Which optional, deployment-controlled features are on, so the UI can hide the
  rest. Booleans only. `mcp` reflects `FEATURE_MCP_ENABLED`.
- **Success Response** (200):

```json
{
  "mcp": false
}
```

---

## 15. Admin Dashboard

Base path: `/api/v1/admin`

**Purpose**: Admin-only endpoints for system management, backups, restores, and maintenance operations. All endpoints in this section require admin role authentication.

### 15.1 Dashboard & Statistics

#### Get Dashboard Statistics

`GET /admin/dashboard/stats`

- **Purpose**: Get comprehensive dashboard statistics
- **Authentication**: Yes (Admin only)
- **Success Response** (200):

```json
{
  "total_users": 150,
  "total_patients": 145,
  "total_practitioners": 25,
  "total_medications": 450,
  "total_lab_results": 1200,
  "total_vitals": 800,
  "total_conditions": 350,
  "total_allergies": 180,
  "total_immunizations": 220,
  "total_procedures": 150,
  "total_treatments": 100,
  "total_encounters": 500,
  "recent_registrations": 12,
  "active_medications": 280,
  "pending_lab_results": 15
}
```

#### Get Recent Activity

`GET /admin/dashboard/recent-activity`

- **Purpose**: Get recent activity across all models
- **Authentication**: Yes (Admin only)
- **Query Parameters**:
  - `limit` (integer, default: 20): Number of items
  - `action_filter` (string, optional): Filter by action (`created`, `updated`, `deleted`)
  - `entity_filter` (string, optional): Filter by entity type (`medication`, `patient`, etc.)
- **Success Response** (200):

```json
[
  {
    "id": 123,
    "model_name": "Medication",
    "action": "created",
    "description": "Created Medication: Aspirin 100mg",
    "timestamp": "2025-10-04T10:30:00Z",
    "user_info": "johndoe"
  }
]
```

An entry an agent made also carries `actor_type`, `agent_token_name` and `agent_client`, as in the activity log (section 15.10).

#### Get System Health

`GET /admin/dashboard/system-health`

- **Purpose**: Get comprehensive system health information
- **Authentication**: Yes (Admin only)
- **Success Response** (200):

```json
{
  "database_status": "healthy",
  "total_records": 5000,
  "last_backup": "2025-10-03T02:00:00Z",
  "system_uptime": "5 days, 3 hours",
  "database_connection_test": true,
  "memory_usage": "Normal",
  "disk_usage": "Database: 45.5 MB"
}
```

#### Get System Metrics

`GET /admin/dashboard/system-metrics`

- **Purpose**: Get detailed system performance metrics
- **Authentication**: Yes (Admin only)
- **Success Response** (200):

```json
{
  "timestamp": "2025-10-04T10:30:00Z",
  "services": {
    "api": { "status": "operational", "response_time_ms": 15.2 },
    "authentication": { "status": "operational" },
    "frontend_logging": { "status": "operational" },
    "admin_interface": { "status": "operational" }
  },
  "database": {
    "connection_pool_size": "Available",
    "active_connections": 1,
    "query_performance": "fast"
  },
  "application": {
    "memory_usage": "normal",
    "cpu_usage": "low",
    "response_time": "< 100ms",
    "system_load": "normal"
  },
  "storage": {
    "database_size": "45.5 MB",
    "upload_directory_size": "120.3 MB",
    "available_space": "Available"
  },
  "security": {
    "ssl_enabled": true,
    "authentication_method": "JWT",
    "environment": "production",
    "authentication_status": "operational",
    "authorization_status": "operational",
    "session_status": "operational"
  }
}
```

#### Get Storage Health

`GET /admin/dashboard/storage-health`

- **Purpose**: Check storage system health
- **Authentication**: Yes (Admin only)
- **Success Response** (200):

```json
{
  "status": "healthy",
  "directories": {
    "uploads": {
      "path": "uploads/lab_result_files",
      "exists": true,
      "write_permission": true,
      "size_mb": 120.3,
      "file_count": 450
    },
    "backups": {
      "path": "backups",
      "exists": true,
      "write_permission": true,
      "size_mb": 250.0,
      "file_count": 10
    },
    "logs": {
      "path": "logs",
      "exists": true,
      "write_permission": true,
      "size_mb": 15.5,
      "file_count": 5
    }
  },
  "disk_space": {
    "total_gb": 500.0,
    "used_gb": 150.5,
    "free_gb": 349.5,
    "usage_percent": 30.1
  }
}
```

#### Get Analytics Data

`GET /admin/dashboard/analytics-data`

- **Purpose**: Get analytics data for dashboard charts
- **Authentication**: Yes (Admin only)
- **Query Parameters**:
  - `days` (integer, default: 7): Number of days to analyze
- **Success Response** (200):

```json
{
  "weekly_activity": {
    "labels": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
    "data": [45, 52, 48, 55, 60, 30, 25],
    "total": 315
  },
  "model_activity": {
    "medication": 45,
    "lab_result": 60,
    "vitals": 80
  },
  "hourly_activity": {
    "labels": ["00:00", "01:00", ...],
    "data": [5, 2, 1, 0, 0, 3, ...]
  }
}
```

#### Test Admin Access

`GET /admin/dashboard/test-access`

- **Purpose**: Verify admin access and token validity
- **Authentication**: Yes (Admin only)
- **Success Response** (200):

```json
{
  "message": "Admin access verified",
  "user": "admin_user",
  "role": "admin",
  "timestamp": "2025-10-04T10:30:00Z"
}
```

### 15.2 Model Management

Base path: `/api/v1/admin/models`

**Purpose**: Django-style generic CRUD operations for all models

#### List Available Models

`GET /admin/models/`

- **Purpose**: Get list of all available models for management
- **Authentication**: Yes (Admin only)
- **Success Response** (200):

```json
["user", "patient", "medication", "lab_result", "condition", "allergy", ...]
```

#### Get Model Metadata

`GET /admin/models/{model_name}/metadata`

- **Purpose**: Get metadata for a specific model (fields, types, relationships)
- **Success Response** (200):

```json
{
  "name": "medication",
  "table_name": "medications",
  "fields": [
    { "name": "id", "type": "integer", "nullable": false, "primary_key": true },
    {
      "name": "medication_name",
      "type": "string",
      "nullable": false,
      "max_length": 255
    },
    {
      "name": "status",
      "type": "string",
      "choices": ["active", "stopped", "on-hold"]
    }
  ],
  "relationships": { "patient": "Patient", "practitioner": "Practitioner" },
  "display_name": "Medication",
  "verbose_name_plural": "Medications"
}
```

#### List Model Records

`GET /admin/models/{model_name}/`

- **Purpose**: Get paginated list of records
- **Query Parameters**:
  - `page` (integer, default: 1): Page number
  - `per_page` (integer, default: 25, max: 100): Items per page
  - `search` (string, optional): Search term
- **Success Response** (200):

```json
{
  "items": [...],
  "total": 450,
  "page": 1,
  "per_page": 25,
  "total_pages": 18
}
```

#### Get Model Record

`GET /admin/models/{model_name}/{record_id}`

- **Purpose**: Get a specific record by ID
- **Success Response** (200): Record object with all fields

#### Create Model Record

`POST /admin/models/{model_name}/`

- **Purpose**: Create a new record
- **Request Body**: Model-specific fields
- **Success Response** (201): Created record object

#### Update Model Record

`PUT /admin/models/{model_name}/{record_id}`

- **Purpose**: Update a record
- **Note**: Password fields cannot be updated through this endpoint
- **Request Body**: Fields to update
- **Success Response** (200): Updated record object
- **Error Response** (400): for `model_name: "user"`, setting
  `must_change_password: true` on an account with `auth_method: "sso"` is refused —
  such an account has no local password to change, so the flag would lock it out.
  Reset the user's password first (which promotes the account to `hybrid`), then set
  the flag. Clearing the flag (`false`) is always allowed. Audited as
  `forced_password_change_blocked_sso_account`.

#### Delete Model Record

`DELETE /admin/models/{model_name}/{record_id}`

- **Purpose**: Delete a record
- **Note**: Protects against deleting last user or last admin
- **Note**: Also removes the record's attachments (see [Deleting the Parent Record](#deleting-the-parent-record))
- **Note**: Deleting a `patient` keeps its activity history; those entries remain with `patient_id` set to null
- **Success Response** (200):

```json
{
  "message": "medication record 123 deleted successfully",
  "deleted_id": 123
}
```

#### Admin Reset Password

`POST /admin/models/users/{user_id}/reset-password`

- **Purpose**: Admin reset of any user's password
- **Request Body**:

```json
{
  "new_password": "NewSecurePass123!"
}
```

- **Validation**: Min 6 chars, must contain letter and number
- **Success Response** (200): `{"message": "Password reset successfully"}`
- **Side effect**: an account with `auth_method: "sso"` is promoted to `"hybrid"`.
  This grants no new capability — `/auth/login` authenticates on the password hash
  alone and never read `auth_method`, so local login already worked the moment the
  password was set. The promotion makes the stored label match that reality, which is
  what the forced-password-change guard and the SSO login flow both key off. Audited
  as `sso_account_promoted_to_hybrid`. `local` and `hybrid` accounts are untouched.
- **Side effect**: ends every session of the target user. When admins reset their own
  password, the response sets a fresh cookie so their session continues.

### 15.3 Backup Operations

Base path: `/api/v1/admin/backup`

#### Create Database Backup

`POST /admin/backup/create-database`

- **Purpose**: Create a database-only backup
- **Request Body**:

```json
{
  "description": "Weekly backup"
}
```

- **Success Response** (200):

```json
{
  "id": 1,
  "backup_type": "database",
  "filename": "database_backup_20251004_103000.dump",
  "size_bytes": 5242880,
  "status": "completed",
  "created_at": "2025-10-04T10:30:00Z",
  "description": "Weekly backup"
}
```

#### Create Files Backup

`POST /admin/backup/create-files`

- **Purpose**: Create a files-only backup (uploads directory)
- **Request Body**: Same as database backup
- **Success Response** (200): Backup response object

#### Create Full Backup

`POST /admin/backup/create-full`

- **Purpose**: Create a full system backup (database + files)
- **Request Body**: Same as database backup
- **Success Response** (200): Backup response object

#### List Backups

`GET /admin/backup/`

- **Purpose**: List all backup records
- **Success Response** (200):

```json
{
  "backups": [
    {
      "id": 1,
      "backup_type": "full",
      "filename": "backup_full_2025-10-04.zip",
      "size_bytes": 15728640,
      "status": "completed",
      "file_exists": true,
      "file_path": "/backups/backup_full_2025-10-04.zip",
      "created_at": "2025-10-04T02:00:00Z"
    }
  ],
  "total": 5
}
```

#### Download Backup

`GET /admin/backup/{backup_id}/download`

- **Purpose**: Download a backup file
- **Success Response**: File download (application/octet-stream)
- **Error Responses**:
  - `404`: Backup or file not found

#### Verify Backup

`POST /admin/backup/{backup_id}/verify`

- **Purpose**: Verify backup integrity
- **Success Response** (200):

```json
{
  "valid": true,
  "backup_id": 1,
  "verification_details": {...}
}
```

#### Delete Backup

`DELETE /admin/backup/{backup_id}`

- **Purpose**: Delete a backup record and file
- **Success Response** (200): Deletion confirmation

#### Cleanup Old Backups

`POST /admin/backup/cleanup`

- **Purpose**: Clean up old backups based on retention policy
- **Success Response** (200): Cleanup results

#### Cleanup Orphaned Files

`POST /admin/backup/cleanup-orphaned`

- **Purpose**: Clean up orphaned backup files
- **Success Response** (200): Cleanup results

#### Cleanup All Old Data

`POST /admin/backup/cleanup-all`

- **Purpose**: Clean up old backups, orphaned files, and old trash
- **Success Response** (200): Combined cleanup results

Retention values and user registration are read and changed through [15.8 Admin Settings](#158-admin-settings).

#### Get Retention Stats

`GET /admin/backup/retention/stats`

- **Purpose**: Get backup retention statistics
- **Success Response** (200): Statistics and cleanup preview

#### Get Auto-Backup Schedule

`GET /admin/backups/settings/schedule`

- **Purpose**: The automatic full backup schedule, its next runs and the time zone they run in
- **Success Response** (200):

```json
{
  "preset": "weekly",
  "time_of_day": "02:00",
  "interval_hours": 12,
  "days_of_week": ["mon", "wed", "fri"],
  "day_of_month": 1,
  "enabled": true,
  "last_run_at": "2026-10-28T06:00:00+00:00",
  "last_run_status": "success",
  "last_run_error": null,
  "next_run_at": "2026-10-30T02:00:00-04:00",
  "upcoming_runs": [
    "2026-10-30T02:00:00-04:00",
    "2026-11-02T02:00:00-05:00",
    "2026-11-04T02:00:00-05:00"
  ],
  "timezone": "America/New_York"
}
```

- `preset` is `disabled`, `interval`, `daily`, `weekly` or `monthly`. Every field is always
  present; only the ones the preset uses apply. `upcoming_runs` includes a pending catch-up run.
- Schedules saved before custom presets (`every_6_hours`, `every_12_hours`, a single
  `day_of_week`) are returned in this shape and rewritten in it on the next save or backup.

#### Update Auto-Backup Schedule

`POST /admin/backups/settings/schedule`

- **Request Body**: `preset`, an optional `time_of_day` (`HH:MM`, 24-hour; used by `daily`,
  `weekly` and `monthly`), and the field the preset needs:

| Preset | Required field |
|---|---|
| `interval` | `interval_hours`, 1-168 |
| `weekly` | `days_of_week`, one or more of `mon`...`sun`; stored Monday first without duplicates |
| `monthly` | `day_of_month`, 1-28 |

- Fields other presets use are ignored and keep their saved values. The old preset names are
  rejected.
- **Success Response** (200): `{"message": "...", "schedule": {...}}` with the schedule in the GET shape
- **Errors**: 422 for invalid input; 500 with a fixed message (details are logged)

#### Preview Auto-Backup Schedule

`POST /admin/backups/settings/schedule/preview`

- **Purpose**: Run times and disk estimate for a draft schedule; saves nothing
- **Request Body**: the update body, plus optional draft `backup_retention_days` and
  `backup_min_count` (same limits as [15.8 Admin Settings](#158-admin-settings)); omitted
  values use the saved settings
- **Success Response** (200):

```json
{
  "upcoming_runs": ["2026-10-30T02:00:00-04:00", "..."],
  "timezone": "America/New_York",
  "latest_backup_size_bytes": 52428800,
  "retained_count": 13,
  "estimated_bytes": 681574400
}
```

- `retained_count` is how many scheduled backups clean-up would keep: the runs inside the
  retention window, never fewer than `backup_min_count`. It ignores other backups, but clean-up
  counts manual, database-only and files-only backups toward `backup_min_count` too, so with
  those around it keeps fewer scheduled ones and the estimate runs high.
- `latest_backup_size_bytes` is the newest restorable full backup; it and `estimated_bytes`
  are `null` until one exists. For `disabled`, `upcoming_runs` is empty and the counts are `null`.
- **Errors**: 422 for invalid input; 500 with a fixed message

### 15.4 Restore Operations

Base path: `/api/v1/admin/restore`

#### Upload Backup File

`POST /admin/restore/upload`

- **Purpose**: Upload an external backup file for restore
- **Content-Type**: `multipart/form-data`
- **Supported Files**: `.dump` (database, PostgreSQL custom format), `.sql` (legacy database backup), `.zip` (files or full)
- **Note**: Uploads are typed as follows:
  - **Database backup:** a `.sql` or `.dump` file.
  - **Full backup:** a `.zip` with `database.dump` or `database.sql` at its top level. Without `uploads/` entries or a manifest files component, restoring it replaces only the database and leaves the uploads directory alone.
  - **Files backup:** any other `.zip`.
- **Note**: An uploaded database or full backup whose database content is plain SQL restores through psql with its backslash commands blocked (see Execute Restore). A file named `.sql` or `database.sql` that holds a custom-format archive restores through `pg_restore`.
- **Note**: A file named `.dump` is always treated as a custom-format archive and is never run by psql. If it actually holds plain SQL, `pg_restore` rejects it with a `500` before any table is dropped (after the safety backup is taken)
- **Success Response** (200):

```json
{
  "success": true,
  "message": "Backup file 'backup.zip' uploaded successfully",
  "backup_id": 5,
  "backup_type": "full",
  "backup_size": 15728640,
  "backup_description": "Uploaded backup"
}
```

#### Preview Restore

`POST /admin/restore/preview/{backup_id}`

- **Purpose**: Preview what will be affected by restore
- **Note**: When execute would refuse a backup (plain SQL that switches database with `\connect`, an uploaded files backup holding a database, or an archive with nothing to restore), the refusal is the first entry in `warnings`. Object counts leave out backup history, which a restore skips. A full backup that restores no files says it restores the database only. For a database backup (not a full backup), an archive newer than the bundled `pg_restore` is reported the same way
- **Success Response** (200):

```json
{
  "backup_id": 5,
  "backup_type": "full",
  "backup_created": "2025-10-04T02:00:00Z",
  "backup_size": 15728640,
  "backup_description": "Full backup",
  "warnings": ["This will replace all current data"],
  "affected_data": {
    "users": 150,
    "patients": 145,
    "medications": 450
  }
}
```

#### Get Confirmation Token

`GET /admin/restore/confirmation-token/{backup_id}`

- **Purpose**: Generate confirmation token for restore
- **Success Response** (200):

```json
{
  "backup_id": 5,
  "confirmation_token": "abc123...",
  "expires_at": "End of day (UTC)",
  "warning": "This token allows irreversible restore operations. Use with caution."
}
```

#### Execute Restore

`POST /admin/restore/execute/{backup_id}`

- **Purpose**: Execute restore with confirmation token
- **Request Body**:

```json
{
  "confirmation_token": "abc123..."
}
```

- **Success Response** (200):

```json
{
  "success": true,
  "message": "Restore completed successfully",
  "backup_id": 5,
  "backup_type": "full",
  "safety_backup_id": 6,
  "restore_completed": "2025-10-04T10:30:00Z",
  "warnings": null
}
```

- **Error Responses**:
  - `400`: A refused restore, or a PostgreSQL client version mismatch; `detail` says which. Plain SQL, uploaded or created here (a bare `.sql`, or `database.sql` inside a full backup), runs through psql in `\restrict` mode, which blocks psql's backslash commands such as `\!`. The `\restrict`/`\unrestrict` lines that `pg_dump` 17.6 and later write into the file are dropped first. SQL that switches database with `\connect` at the start of a line outside `COPY` data (`pg_dumpall` or `pg_dump --create` output) is refused before the safety backup is taken; any other backslash command fails the restore once tables are dropped (500), and nothing in it runs. A bundled psql too old for `\restrict` (before 17.6, 16.10, 15.14, 14.19 or 13.22) is refused before any table is dropped. A file named `.sql` that holds a custom-format archive restores through `pg_restore`. A file named `.dump` always goes to `pg_restore`, even if it holds plain SQL; then `pg_restore` rejects it before any table is dropped, and the response is a `500`. An uploaded files backup holding `database.dump` or `database.sql` at its top level, typed before such ZIPs counted as full backups, is refused the same way; uploading it again types it as a full backup. A custom-format archive, bare or inside a full backup, with nothing left to restore once backup history is skipped is refused before the safety backup is taken. The version mismatch is a backup written by a newer `pg_dump` than the bundled `pg_restore`, or a server newer than every bundled `pg_dump` when the safety backup is taken. A custom-format restore connects with the lowest bundled `pg_restore` at or above the server's major version, which is not an exact match when that major is not bundled (a PostgreSQL 16 server with only client 17 bundled uses 17), or with the bare `pg_restore` on `PATH` when no client is bundled. It first runs that client with nothing selected, so a backup too new for it, or a session setting the server rejects (a newer `pg_restore` against an older server), is refused before any table is dropped. A missing `pg_dump`, `pg_restore` or `psql` is reported by name. It returns 400 only while nothing has changed; once tables are dropped, any failure returns 500. A backup that is unreadable for any other reason returns 500
  - `409`: Another restore or an imaging import is in progress
  - `500`: Any other failure, with a generic `detail`
- **Note**: The restore always keeps this instance's backup history. A custom-format archive that includes the `backup_records` table, such as a manual `pg_dump` of the whole database, restores everything else and skips that table and its indexes

### 15.5 Bulk Operations

Base path: `/api/v1/admin/bulk`

#### Bulk Delete

`POST /admin/bulk/delete`

- **Purpose**: Delete multiple records at once
- **Note**: Also removes the attachments of each deleted record (see [Deleting the Parent Record](#deleting-the-parent-record))
- **Note**: Deleting a `patient` keeps its activity history; those entries remain with `patient_id` set to null
- **Note**: Each record is deleted on its own; a record that fails is listed in `failed_records` and does not stop the rest
- **Note**: Each deleted record gets a `deleted` activity entry for the admin, the same as a single admin delete
- **Request Body**:

```json
{
  "model_name": "medication",
  "record_ids": [1, 2, 3, 4, 5]
}
```

- **Success Response** (200):

```json
{
  "success": true,
  "affected_records": 5,
  "failed_records": [],
  "message": "Successfully deleted 5 medication records"
}
```

#### Bulk Update

`POST /admin/bulk/update`

- **Purpose**: Update multiple records with same data
- **Request Body**:

```json
{
  "model_name": "medication",
  "record_ids": [1, 2, 3],
  "update_data": {
    "status": "stopped"
  }
}
```

- **Success Response** (200):

```json
{
  "success": true,
  "affected_records": 3,
  "failed_records": [],
  "message": "Successfully updated 3 medication records"
}
```

### 15.6 Trash Management

Base path: `/api/v1/admin/trash`

#### List Trash Contents

`GET /admin/trash/`

- **Purpose**: List all files currently in trash
- **Success Response** (200): Array of trash file objects. A folder trashed as one entry
  (an imaging study) is listed once, with the total size of its files. `entity_type` names
  the kind of record a file was deleted from (for example `lab-result`), or is `null` when
  restoring it will not reattach it to a record. `record_deleted` is `true` when that record
  no longer exists, so the file cannot be restored

#### Cleanup Old Trash

`POST /admin/trash/cleanup`

- **Purpose**: Clean up old files based on retention policy
- **Success Response** (200):

```json
{
  "deleted_count": 15,
  "freed_bytes": 52428800
}
```

#### Restore File from Trash

`POST /admin/trash/restore`

- **Purpose**: Restore a file, or a folder trashed as one entry, from trash. An attachment
  deleted on its own (`DELETE /entity-files/files/{file_id}`) or along with its record keeps
  its `entity_files` row in the trash metadata; restoring it recreates the row, pointing at
  the restored path, so the file shows on its record again. When that record no longer
  exists the restore is refused, rather than bringing back a file nothing links to. A row
  that still exists (its delete failed) is not duplicated. Other entries (imaging study
  folders, legacy lab result files, rows deleted in the admin data editor, and anything
  trashed before this was added) come back as files only
- **Request Body** (JSON):
  - `trash_path` (string, required): Path to file in trash; any other folder is refused
  - `restore_path` (string, optional): Target restore path inside the upload directory and
    outside trash; defaults to the original location, or the upload directory when that is
    no longer valid
- **Success Response** (200):

```json
{
  "status": "success",
  "trash_path": "/app/uploads/trash/2026-01-01/note.txt",
  "restored_path": "/app/uploads/files/note.txt",
  "reattached": 1
}
```

- `reattached` is the number of `entity_files` rows the restored file is attached to,
  recreated or still present; `0` for a file-only restore
- **Error Responses**: `400` for a path outside trash, a day folder or a `restore_path`
  outside the upload directory or inside trash; `404` when nothing is at `trash_path`;
  `409` when the record the file was attached to has been deleted, in which case it stays
  in trash; `500` when the entry cannot be moved out of trash, in which case it stays in
  trash, or when its row cannot be saved. In that case the restore tries to move the file
  back into trash; if that also fails, the file stays at its restored location, which the
  server error log records so an administrator can recover it

#### Permanently Delete from Trash

`DELETE /admin/trash/permanently-delete`

- **Purpose**: Permanently delete a file, or a folder trashed as one entry (cannot be recovered)
- **Query Parameters**:
  - `trash_path` (string, required): Path to file in trash; the trash root and its day
    folders are refused with `400`
- **Success Response** (200):

```json
{
  "status": "success",
  "message": "File permanently deleted"
}
```

### 15.7 Maintenance

Base path: `/api/v1/admin/maintenance`

#### Get Test Library Info

`GET /admin/maintenance/test-library/info`

- **Purpose**: Get information about the current test library
- **Success Response** (200):

```json
{
  "version": "1.2.0",
  "test_count": 4500,
  "categories": {
    "chemistry": 1200,
    "hematology": 800,
    "urinalysis": 500
  }
}
```

#### Reload Test Library

`POST /admin/maintenance/test-library/reload`

- **Purpose**: Reload the test library from disk
- **Use Case**: After updating test library JSON file
- **Success Response** (200):

```json
{
  "success": true,
  "version": "1.2.1",
  "test_count": 4520,
  "message": "Test library reloaded successfully"
}
```

#### Sync Test Library

`POST /admin/maintenance/test-library/sync`

- **Purpose**: Sync lab test components with the test library
- **Request Body**:

```json
{
  "force_all": false
}
```

- **Note**: If `force_all` is true, re-processes all components. If false, only processes components without canonical names.
- **Success Response** (200):

```json
{
  "success": true,
  "components_processed": 1200,
  "canonical_names_updated": 350,
  "categories_updated": 120,
  "message": "Successfully synced 1200 components"
}
```

### 15.8 Admin Settings

Admin-editable settings persisted in `system_settings`. An environment variable supplies the
value until an admin saves one; a saved value then wins on every restart.

#### Get Admin Settings

`GET /admin/settings`

- **Purpose**: Every admin-editable setting with where its value comes from, plus read-only
  values set by the deployment files
- **Success Response** (200):

```json
{
  "settings": {
    "trash_retention_days": {
      "value": 14,
      "source": "saved",
      "fallback": 30,
      "fallback_source": "env",
      "min": 1,
      "max": 365,
      "zero_means_forever": false
    },
    "activity_log_retention_days": {
      "value": 0,
      "source": "default",
      "fallback": 0,
      "fallback_source": "default",
      "min": 1,
      "max": 3650,
      "zero_means_forever": true
    },
    "allow_user_registration": {
      "value": true,
      "source": "default",
      "fallback": true,
      "fallback_source": "default",
      "min": null,
      "max": null,
      "zero_means_forever": false
    }
  },
  "deployment": [
    { "name": "SSO_ONLY_MODE", "value": false },
    { "name": "LOG_LEVEL", "value": "INFO" }
  ]
}
```

- `source` is `saved` (a row exists), `env` (the variable is set) or `default` (built-in value).
- `fallback` is the value used if the saved row is removed; `fallback_source` says where it comes from.
- Keys: `allow_user_registration`, `trash_retention_days`, `backup_retention_days`,
  `backup_min_count`, `backup_max_count`, `backup_auto_cleanup_enabled`,
  `release_check_enabled`, `whats_new_popup_enabled`, `activity_log_retention_days`,
  `notification_history_retention_days`.
- `backup_auto_cleanup_enabled` (default `false`): when on, each successful scheduled backup is
  followed by the same retention clean-up as `POST /admin/backups/cleanup`. A clean-up failure is
  logged and does not mark the backup as failed.
- When `zero_means_forever` is `true`, `0` is also accepted and means rows are kept forever;
  any other value must be between `min` and `max`.
- `deployment` is a fixed allowlist (`SSO_ONLY_MODE`, `SSO_AUTO_REDIRECT`,
  `ALLOW_PRIVATE_INTEGRATION_URLS`, `LOG_LEVEL`); the environment is never enumerated.

#### Update Admin Settings

`PATCH /admin/settings`

- **Purpose**: Change settings; send only the keys that changed. A `null` value deletes the
  saved row so the fallback applies again.
- **Request Body**:

```json
{
  "changes": {
    "trash_retention_days": 14,
    "allow_user_registration": false,
    "backup_retention_days": null
  }
}
```

- **Validation**: all changes are checked before anything is written; one invalid value saves
  nothing. Returns 400 for an unknown key, a wrong type (`true` for a number field), a value
  outside `min`/`max`, or `backup_min_count` greater than `backup_max_count`. Returns 422 for a
  value that is neither a boolean nor an integer.
- **Success Response** (200): fresh settings in the GET shape, the changed keys, and warnings

```json
{
  "settings": { "...": "same shape as GET" },
  "updated": ["allow_user_registration"],
  "warnings": [
    {
      "code": "sso_only_no_registration_route",
      "message": "SSO_ONLY_MODE is enabled and user registration is disabled..."
    }
  ]
}
```

`warnings` is always present and usually empty. Entries are advisory: the update
succeeded regardless. Clients should render their own copy keyed by `code` and treat
`message` as a fallback for codes they do not recognize.

Current codes:

| Code | Raised when |
|---|---|
| `sso_only_no_registration_route` | Registration was turned off while `SSO_ONLY_MODE` is on, leaving no self-service route into the instance |

The auto-backup schedule keeps its own endpoints; see [15.3 Backup Operations](#153-backup-operations).

### 15.9 User Sign-In Security

Base path: `/api/v1/admin/user-management`. Admin only; a non-admin gets `403`.

`GET /security-summary`

- Two-factor state and sign-in lockout per user id. Users with two-factor off and no
  lockout are left out:

```json
{
  "status": "success",
  "data": {
    "7": {"totp_enabled": true, "backup_codes_remaining": 8, "sign_in_locked": false}
  }
}
```

- `sign_in_locked` is true while the user's password checks (from any address) or
  second-factor checks have no tries left. Lockouts are kept per server process

`DELETE /users/{user_id}/two-factor?revoke_mcp_tokens=true`

- Turns off the user's two-factor (authenticator and backup codes) and ends all their
  sessions. Their password is unchanged. `204`
- Also revokes the user's MCP tokens unless `revoke_mcp_tokens=false`
- Recorded as `two_factor_reset` with the admin as the actor, and sends the user the
  `two_factor_disabled` notification
- `404` unknown user; `409` `two_factor_not_enabled`

`DELETE /users/{user_id}/sign-in-lockout`

- Forgets the user's failed password checks from every address, and their failed
  two-factor checks, so they can try again now. `204`, also when nothing was locked
- Clears this server process only. A lock on the address itself
  (`LOGIN_MAX_FAILED_ATTEMPTS_PER_IP`) is not cleared
- Recorded as `sign_in_lockout_cleared` with the admin as the actor, and in the
  security log; `404` unknown user
- A lockout that ends without being cleared is recorded too, as
  `sign_in_lockout_cleared` entered under the locked account: when it lapses (checked
  every 15 seconds), or when a server shutdown ends it. `description` says which; the
  entry's metadata holds `cause` (`admin`, `expired` or `restart`) and, for the last
  two, `ended_at`

`GET /users/{user_id}/login-history?page=1&per_page=20`

- Sign-ins, failed sign-ins and ended lockouts, newest first. Each item: `id`,
  `action` (`login`, `login_failed` or `sign_in_lockout_cleared`), `failure_reason`
  (set for `login_failed` only), `timestamp`, `ip_address`, `user_agent`,
  `description`. For a lockout cleared by an administrator, the address and user
  agent are the administrator's

### 15.10 Activity Log

Base path: `/api/v1/admin/activity-log`. Each entry carries `ip_address`, `user_agent`
(as the client sent it, null when none was recorded) and `failure_reason`, set on
`login_failed` entries only. The CSV export (`GET /export`) ends with `IP Address`,
`User Agent` and `Via` columns. In this and every other admin CSV export, a text cell starting
with `=`, `+`, `-`, `@`, tab, carriage return or line feed (other than a plain number) is
prefixed with `'` so spreadsheet apps do not run it as a formula.

**Entries made by an agent** (AI access, MCP) carry `actor_type` `mcp`, which is null
for a person's entry, and `agent_token_name` and `agent_client`: the token's name and the
client name the agent reported, as they were when the entry was written, so they remain
after the token is purged. A person's entry has all three null, whatever its metadata
holds. `GET /` and `GET /export` accept `actor_type=mcp` to return only agent entries,
and answer `422` to any other value. In the export, `Via` is `MCP: <token>` or
`MCP: <token> (<client>)` for an agent's entry and empty otherwise. Neither depends on
`FEATURE_MCP_ENABLED`: entries made earlier are history, and stay attributed after the
feature is turned off.

**Failed sign-ins** are recorded as `login_failed` with `event_metadata`
`{"reason": ..., "method": ...}`:

| `reason` | When |
|---|---|
| `wrong_password` | The password was wrong for an existing username |
| `unknown_user` | No account has that username. `user_id` is null and the typed username is not stored |
| `deactivated` | The credentials were right but the account is deactivated |
| `wrong_code` | A wrong authenticator or backup code |
| `code_reused` | An authenticator or backup code that was already used |
| `locked` | Written after the failure that used the last try; refusals while locked write nothing |

`method` is `password`, `totp`, `backup_code` or `sso` (a deactivated SSO account, or
a wrong password while linking GitHub). Only attempts that count toward a limit are
recorded, so the entries stay bounded. Refusals that check no credential (password
sign-in under `SSO_ONLY_MODE`, a failed SSO handshake with no account) go to the
security log only. In the list and CSV export, a `login_failed` entry with no user
shows as `Unknown user` instead of `System`.

**Filter options.** `GET /filters` lists `entity_types` sorted by display name.

**One entry.** `GET /{entry_id}` returns the fields of a list entry plus `details`, the
`event_metadata` object stored with the entry (null when there is none). The list and the
CSV export do not carry it. Which keys it has depends on what wrote the entry, for example
`method` on a sign-in or `tool` and `returned` on an agent's read. It answers `404` for an
id with no entry, and `422` for one that is not a positive 32-bit integer.

---

### 15.11 MCP (Preview)

MCP (AI agent access through the Model Context Protocol): the instance-wide switch and
each user's MCP access and tokens. See [mcp-design.md](mcp-design.md).

While `FEATURE_MCP_ENABLED` is off, every route below answers **404 before authentication**,
so unauthenticated, non-admin and admin callers get the same response. With it on, they
require an admin; a non-admin gets `403`.

The switch is stored in `system_settings` (`mcp_enabled`) but is not part of
`/admin/settings`: it is neither listed there nor accepted by its `PATCH`.

No admin response includes a token's secret, hash, scopes or patients. Every change to a
user's access is recorded in the activity log with the admin as the actor.

#### Get MCP Status

`GET /admin/mcp`

- **Success Response** (200):

```json
{
  "instance_enabled": false,
  "token_max_days": 365,
  "token_max_days_limit": 9125
}
```

- `token_max_days`: the longest token lifetime now; `token_max_days_limit`: the most it
  can be set to (25 years)

#### Set the Longest Token Lifetime

`PUT /admin/mcp/token-lifetime`

- **Body**: `{"max_days": 3650}`. A strict integer from 1 to 9125; any other field is
  rejected (`422`)
- Takes effect immediately, for existing tokens too: a token ends at its own expiry or
  at its creation plus `max_days`, whichever is sooner. Lowering it can expire tokens
  at once
- Expiry is final: raising the limit never revives an expired token. A token that has
  not expired gets the later date back, never past its own expiry
- Logged as the security event `mcp_token_lifetime_changed`
- **Success Response** (200): the new status, as for `GET /admin/mcp`

#### Turn MCP On or Off

`PUT /admin/mcp/instance`

- **Body**: `{"enabled": true}`. A strict boolean; any other field is rejected.
- **Purpose**: Turns MCP on or off for the whole instance, immediately and without a restart.
  Off pauses MCP: `/mcp` answers 404. Logged as the security event `mcp_instance_toggled`.
  Turning it on first finishes a kill switch that a startup with `FEATURE_MCP_ENABLED` off
  could not complete: every token is revoked (`feature_disabled`) and their holders notified.
- **Success Response** (200): the new status, as for `GET /admin/mcp`.
- **Errors**: `422` for an invalid body, `500` if it could not be saved, or if a pending kill
  switch could not be completed (MCP then stays off).

#### List Users' MCP Access

`GET /admin/mcp/users?search=&status=all&page=1&per_page=50`

- `search` matches username, full name or email (at most 100 characters)
- `status`: `all`, `allowed`, `not_allowed` or `with_tokens`; `per_page` at most 100

```json
{
  "items": [
    {"id": 7, "username": "alex", "full_name": "Alex Doe", "allowed": true, "enabled": true, "active_tokens": 2}
  ],
  "total": 1,
  "page": 1,
  "per_page": 50
}
```

#### Get One User's MCP Access

`GET /admin/mcp/users/{user_id}`

```json
{
  "id": 7,
  "username": "alex",
  "full_name": "Alex Doe",
  "allowed": true,
  "allowed_changed_by": "admin",
  "allowed_changed_at": "2026-11-30T10:00:00",
  "enabled": true,
  "tokens": [
    {"id": 3, "name": "Assistant on my laptop", "token_prefix": "Ab3dE9", "created_at": "...",
     "expires_at": "...", "last_used_at": "...", "last_client_name": "example-client"}
  ]
}
```

- `404` unknown user

#### Allow or Disallow One User

`PUT /admin/mcp/users/{user_id}/allowed` with `{"allowed": false}`

- Returns the user's detail, as above
- Disallowing revokes every token of the user (`admin_revoked`), turns their own MCP
  switch off and keeps their access matrix. They cannot turn MCP on again until allowed.
  The user gets the `mcp_access_revoked_by_admin` notification

#### Revoke Tokens

- `POST /admin/mcp/users/{user_id}/revoke-tokens`: every token of one user; whether
  they are allowed is unchanged. Returns `{"users": 1, "tokens_revoked": 2}`
- `POST /admin/mcp/tokens/{token_id}/revoke`: one token. `204`; `404` if there is no
  such active token
- The user gets the `mcp_access_revoked_by_admin` notification

#### Bulk Actions

`POST /admin/mcp/users/allow`, `POST /admin/mcp/users/disallow`,
`POST /admin/mcp/users/revoke-tokens`

- **Body**: `{"user_ids": [7, 9]}` or `{"all": true}`; exactly one of them. `all` means
  every user that exists at that moment: users created later start not allowed
- All or nothing: an unknown id (`404`) or a failure part-way changes nothing
- **Success Response** (200): `{"users": 2, "tokens_revoked": 3}`

### 15.12 User MCP Settings (Preview)

Base path: `/api/v1/users/me/mcp`. The signed-in user's own MCP switch, access matrix and
tokens. Like the admin routes, every route answers 404 before authentication while
`FEATURE_MCP_ENABLED` is off. Refusals use the standard error body with an
`error_code`.

**Re-authentication.** Widening the access matrix and creating a token need proof of
identity, given in the same request body:

- accounts with a password (outside `SSO_ONLY_MODE`): `current_password`, plus `code`
  (authenticator or backup code) when two-factor is on. Wrong values count toward the
  same limit as the two-factor settings (`429` when used up)
- accounts without a password, or any account under `SSO_ONLY_MODE`: a sign-in within
  the last 10 minutes (the session's `auth_time` claim, set only by a real sign-in)

When it is missing or too old the answer is `400` `reauth_required`, with
`data: {"method": "password" | "recent_sign_in", "code_required": bool}`.

Timestamps in MCP responses are UTC with an explicit offset (`...Z`).

#### Get Status

`GET /users/me/mcp`

```json
{
  "instance_enabled": true,
  "allowed": true,
  "enabled": false,
  "access": {"patient": "read"},
  "catalog": [{"category": "patient", "levels": ["none", "read"]}, {"category": "allergies", "levels": ["none"]}],
  "reauth": {"method": "password", "code_required": false},
  "notice": null,
  "notice_at": null,
  "default_token_days": 1,
  "max_token_days": 365
}
```

- `catalog` lists every category with the levels that can be granted now
- `notice` says why access was last taken away without the user doing it:
  `admin_disallowed`, `admin_revoked`, `feature_disabled` or `restore`. It is
  cleared when the user turns MCP on or creates a token

#### Turn MCP On or Off

`PUT /users/me/mcp/enabled` with `{"enabled": true}`

- Off blocks every token of the user at once
- `403` `mcp_not_allowed` until an admin allows the user; `409` `mcp_instance_off`
  while the instance switch is off (turning off always works)

#### Set the Access Matrix

`PUT /users/me/mcp/access`

```json
{"access": {"patient": "read"}, "current_password": "..."}
```

- The whole matrix; categories left out are `none`. The matrix is the ceiling for every
  token: narrowing it narrows them at once, widening never widens them
- Re-authentication only when the change widens access; `409` `mcp_instance_off` for a
  widening change while the instance switch is off
- `400` `invalid_scopes` for an unknown category or level, or one not in the catalog

#### List Tokens

`GET /users/me/mcp/tokens`: the user's tokens that are not revoked or expired, newest
first. `expires_at` is when the token stops working, which the admin's longest lifetime
can make sooner than the lifetime chosen at creation

```json
[
  {"id": 3, "name": "Assistant on my laptop", "token_prefix": "Ab3dE9", "scopes": {"patient": "read"},
   "patient_ids": [12], "created_at": "...", "expires_at": "...", "last_used_at": null,
   "last_client_name": null}
]
```

#### Create a Token

`POST /users/me/mcp/tokens`

```json
{
  "name": "Assistant on my laptop",
  "expires_in_days": 90,
  "patient_ids": [12],
  "scopes": {"patient": "read"},
  "current_password": "..."
}
```

- `scopes` is optional and defaults to the whole access matrix; it may be narrower, never
  wider (`400` `scopes_exceed_access`). A token must grant something (`400` `no_access`)
- `patient_ids`: patients the user owns. A missing patient and another user's (or one
  shared with the user) give the same `400` `patient_not_found`. More than one patient
  needs `patient: read` (`400` `patient_read_required`)
- `name`: up to 100 characters, no control characters; `expires_in_days` (1 if omitted) from 1 to
  the admin's longest lifetime (`max_token_days` in the status; `400` `invalid_expiry`
  above it); at most 20 active tokens (`409` `token_limit`)
- `409` `mcp_off` unless the user is allowed and has MCP on; `409` `mcp_instance_off`
- **Success Response** (201), with `Cache-Control: no-store`. The secret is shown only
  here; only its SHA-256 is stored

```json
{"token": {"id": 3, "name": "Assistant on my laptop", "...": "..."}, "secret": "mkp_..."}
```

- Sends the user the `mcp_token_created` notification

#### Revoke a Token

`DELETE /users/me/mcp/tokens/{token_id}`: `204`; `404` if it is not the user's or is
already revoked

---

## Appendices

### A. Error Codes Reference

| Code     | Meaning                  | Common Causes                  |
| -------- | ------------------------ | ------------------------------ |
| AUTH_001 | Invalid credentials      | Wrong username/password        |
| AUTH_002 | Token expired            | Session timeout                |
| AUTH_003 | Insufficient permissions | Accessing restricted resource  |
| VAL_001  | Validation failed        | Invalid input data             |
| RES_001  | Resource not found       | Invalid ID or deleted resource |
| RES_002  | Resource conflict        | Duplicate entry                |
| RATE_001 | Rate limit exceeded      | Too many requests              |

### B. Data Types

**Date Format**: ISO 8601 (`YYYY-MM-DD`)
**DateTime Format**: ISO 8601 with timezone (`YYYY-MM-DDTHH:MM:SSZ`). Responses always carry a zone and give the time in UTC
**Phone Format**: E.164 (`+1234567890`)
**Email Format**: RFC 5322

### C. Security Best Practices

1. Always use HTTPS in production
2. Store tokens securely (never in localStorage for sensitive apps)
3. Implement token refresh mechanism
4. Handle 401 responses by redirecting to login
5. Validate all user inputs on client side
6. Never log sensitive patient data
7. Implement CSRF protection for state-changing operations

### D. Versioning Policy

- Current version: v1
- Breaking changes require new version
- Deprecated endpoints supported for 6 months
- Version specified in URL path (`/api/v1/`)

---

**For Support:**

- GitHub Issues: [github.com/afairgiant/MediKeep/issues](https://github.com/afairgiant/MediKeep/issues)
- API Documentation: http://localhost:8005/docs (Swagger UI)
- Developer Guide: [docs/developer-guide/](../developer-guide/)
