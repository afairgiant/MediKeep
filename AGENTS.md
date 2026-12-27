# Agent notes for MediKeep

MediKeep stores personal health records. Use fake data only. Never log or commit real patient information.

## Verify a change

- UI or user-journey changes: follow `.cursor/skills/verify-medikeep/SKILL.md`. Launch the isolated stack with `control-medikeep`, drive the mapped feature in the browser, and keep proof under `/tmp/medikeep-verify-evidence/`.
- Patient sharing, privacy, or access checks: follow `.cursor/skills/verify-patient-access/SKILL.md` and run `check_patient_access.py`.
- Backend unit tests: `pytest`. Frontend: `npm run test:run` in `frontend/`.

## pstack

This repo ships project-local verification skills. Contributors who use Cursor can install the pstack plugin and run `/setup-pstack`, then `/poteto-mode` for rigorous changes. See `docs/developer-guide/06-agent-verification.md`.
