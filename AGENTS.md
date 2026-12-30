# Agent notes for MediKeep

MediKeep stores personal health records. Use fake data only. Never log, screenshot, or commit real patient names, identifiers, or medical details.

## Verify a change

Project skills live in `.agents/skills/`. If your agent does not load them automatically, read the `SKILL.md` named below before starting.

- UI or user-journey changes: follow `.agents/skills/verify-medikeep/SKILL.md`. Launch the isolated stack with `control-medikeep`, drive the mapped feature in a real browser, and keep proof under `/tmp/medikeep-verify-evidence/`. Unit tests alone do not prove a user-facing change.
- Patient ownership, sharing, privacy, or `PatientAccessService` changes: follow `.agents/skills/verify-patient-access/SKILL.md` and run `check_patient_access.py`.
- Do not drive a MediKeep instance the verification run did not start. Ports 3000 and 8000 belong to that run.
- Backend unit tests: `pytest`. Frontend: `npm run test:run` in `frontend/`.

## pstack (optional)

pstack adds `/setup-pstack`, `/poteto-mode`, and other rigorous-workflow skills in Cursor and Claude Code. The verification skills above work without it. Setup per agent is in `docs/developer-guide/06-agent-verification.md`.
