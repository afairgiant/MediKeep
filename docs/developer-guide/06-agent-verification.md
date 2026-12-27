# Agent verification and pstack

**Last Updated:** December 27, 2026

MediKeep accepts contributions from people and from coding agents. This page is the project setup for proving a change against the real app, and for using [pstack](https://github.com/cursor/plugins/tree/main/pstack) when you work in Cursor.

---

## What lives in this repo

| Path | Purpose |
| --- | --- |
| `.cursor/skills/verify-medikeep/` | Drive the MediKeep UI the way a user does and capture proof |
| `.cursor/skills/verify-patient-access/` | Check patient ownership, sharing, privacy, and expiry against the access service |
| `.cursor/rules/agent-verification.mdc` | Always-on rules for PHI and verification |
| `AGENTS.md` | Short agent entry point |

These files are project-local. They work in Cursor without pstack. pstack adds the surrounding workflow: `/setup-pstack`, `/poteto-mode`, and the other engineering skills.

---

## Prove a UI change

From the repo root, with Docker, the Python venv, and `frontend/node_modules` in place:

```bash
.cursor/skills/verify-medikeep/scripts/control-medikeep launch
.cursor/skills/verify-medikeep/scripts/control-medikeep doctor
```

Then follow `.cursor/skills/verify-medikeep/features/README.md`. Tear down with:

```bash
.cursor/skills/verify-medikeep/scripts/control-medikeep stop
```

The launch uses ports **3000** and **8000**, a throwaway Postgres on **5433**, and a fresh `admin` / `admin123` account. The first login forces a password change. Proof files stay in `/tmp/medikeep-verify-evidence/<run_id>/` after cleanup.

Do not point verification at a personal development database.

---

## Prove a patient-access change

```bash
.venv/bin/python .cursor/skills/verify-patient-access/scripts/check_patient_access.py
```

A pass means `PatientAccessService.can_access_patient` and `accessible_patient_ids` match the access oracle for the enumerated matrix. See the skill for bounds and the broken-variant command that shows the check can fail.

---

## Optional: pstack in Cursor

1. Install the plugin: `/add-plugin pstack`
2. Run `/setup-pstack` and choose models for your machine
3. Start rigorous work with `/poteto-mode`
4. Keep the verification map honest with `/maintain-verification-skill` when routes or labels change

pstack model choices are per user (`~/.cursor/rules/pstack-models.mdc`). They are not committed to MediKeep.

---

## Medical data safety

The same rules as the [Contributing Guide](05-contributing.md#medical-data-safety) apply to agent runs: fake data only, no PHI in logs, screenshots, or commits.
