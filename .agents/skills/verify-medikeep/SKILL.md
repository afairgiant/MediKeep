---
name: verify-medikeep
description: Drive the MediKeep web UI the way a user does and capture proof. Use when verifying login, medications, search, dashboard, or other MediKeep user journeys after a code change.
---

# Verify MediKeep

MediKeep is a self-hosted personal medical records app: React UI plus FastAPI. The primary surface is the browser UI at `http://127.0.0.1:3000`. The API at `http://127.0.0.1:8000` is a side-effect check, not a substitute for the user path.

Read `features/README.md` before driving. Drive one mapped feature from that map; a single convenient entry point is incomplete when the map lists others.

## Launch

Vite proxies `/api` to `http://localhost:8000` and listens on port 3000. Those two ports cannot be shared. If either port is already taken, refuse to launch.

From the repo root:

```bash
.agents/skills/verify-medikeep/scripts/control-medikeep launch
```

That starts:

1. Docker Postgres `medikeep-verify-db` on `127.0.0.1:5433` (database `medikeep_verify`)
2. `alembic upgrade head`
3. Uvicorn on `127.0.0.1:8000` with isolated `UPLOAD_DIR`, `BACKUP_DIR`, and `LOG_DIR` under `/tmp/medikeep-verify`
4. Vite on `127.0.0.1:3000` with `BROWSER=none`

Ready means:

- `GET http://127.0.0.1:8000/health` returns `{"status":"ok","app":"MediKeep",...}`
- `GET http://127.0.0.1:3000/` serves the SPA
- A fresh database has user `admin` with password `admin123` and `must_change_password=true`

Startup logs: `/tmp/medikeep-verify/backend.log` and `frontend.log`.

`launch` daemonizes the API and Vite processes so they survive the launching shell. If `doctor` later reports a recorded pid is gone, read the logs under `/tmp/medikeep-verify/` and relaunch.

Teardown is **Cleanup** below. Do not launch a second copy. Do not drive a MediKeep process this run did not start.

Prerequisites: Docker, repo `.venv` with `requirements.txt`, `frontend/node_modules`.

## Doctor

```bash
.agents/skills/verify-medikeep/scripts/control-medikeep doctor
```

Read-only. It checks that this run's PIDs own ports 8000 and 3000, the verify Postgres container is up, `/health` names MediKeep, and the frontend responds. Run doctor first whenever the UI, login, or ports look wrong. If doctor fails, stop and relaunch; do not attach to a stranger's instance.

## Drive

Harness: a real browser against `http://127.0.0.1:3000`, English UI. Use whatever browser automation your agent has: Cursor's built-in browser, Playwright MCP, or Chrome DevTools MCP. Steps that say "evaluate in the page" mean that tool's JavaScript evaluation (`browser_cdp` `Runtime.evaluate` in Cursor, `browser_evaluate` in Playwright MCP, `evaluate_script` in Chrome DevTools MCP). With no browser tool, report that the UI cannot be verified; API calls are not a substitute. Prefer labels and accessible names over CSS position.

`.agents/skills/verify-medikeep/scripts/control-medikeep evidence-dir` prints the proof directory for this run.

Stable handles:

| Surface | Handle |
|---|---|
| Login username | textbox labeled `Username` (`#username`) |
| Login password | textbox labeled `Password` (`#password`) |
| Login submit | button `Sign In` |
| Forced password title | heading `Password Change Required` |
| Current / new / confirm password | `Current Password`, `New Password`, `Confirm New Password` |
| Forced password submit | button `Set New Password` |
| Dashboard search | textbox placeholder `Search medical records...` |
| Medications | path `/medications`, button `Add New Medication` |
| Medication name | textbox `Medication Name` |
| Medication type | `Medication Type` (defaults to prescription) |
| Save new medication | button `Add Medication` |
| Search page | path `/search`, placeholder `Search medical records...`, button `Search` |

First login on a fresh verify database always lands on `/change-password`. Complete that before any medical journey. Use a verification-only password such as `Verify123` (letter + number, at least 6 characters). After the change, `admin123` no longer works.

Follow the matching file under `features/` for the journey. Capture the action and the resulting state.

API side-effect checks after a UI mutation are allowed, using the same session the browser created. Do not create records only through the API and call the UI verified.

## Evidence

Proof directory: `/tmp/medikeep-verify-evidence/<run_id>/` (printed by launch and `evidence-dir`).

For each proof keep:

- Feature ID and entry point
- Screenshot of the resulting UI with MediKeep identity visible
- ARIA or accessibility snapshot when the harness can take one
- For mutations: a second user-facing view of the stored value (list, detail, or reload)

Standards:

- Exercise the real user path
- Capture action and resulting state, not only the final screen
- Confirm side effects (row visible after reload) alongside what the form showed
- Mocks only where production already isolates an external system (none of the seed journeys need mocks)

## Cleanup

```bash
.agents/skills/verify-medikeep/scripts/control-medikeep stop
```

Stops only the PIDs recorded at launch (and their children), after checking each recorded start time still matches, and removes the database container recorded at launch. Exit 1 means Docker could not remove that container; fix Docker and run `stop` again. Never kill by process name (`uvicorn`, `node`, `vite`). Cleanup does not delete `/tmp/medikeep-verify-evidence/`. After cleanup, confirm the evidence files still exist.

## Helpers

`control-medikeep` is executable. Invoke it as shown above. Subcommands: `launch`, `doctor`, `stop`, `evidence-dir`.
