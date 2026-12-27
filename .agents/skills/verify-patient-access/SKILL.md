---
name: verify-patient-access
description: Formally check MediKeep patient-record access control. Use when changing PatientAccessService, patient sharing, privacy_level, share expiry, or any route that decides who may view or edit a patient's records.
---

# Verify patient access

A user must see or edit a patient's records only when they own that patient, or they hold an active, unexpired share with enough permission and the patient is not private. A break leaks another person's medical records.

This skill checks that promise on the real `PatientAccessService` code with generated inputs. Python in this repo has no model checker or SMT verifier wired in, so the check enumerates a finite access matrix and runs `can_access_patient` and `accessible_patient_ids` against an independent oracle.

## Property

- **Promise:** `can_access_patient(user, patient, permission)` is true only if the user owns the patient, or the patient is not private and an active share to that user has not expired and has permission at least `permission`. `accessible_patient_ids` returns exactly those patient IDs.
- **Harm:** a false allow shows or edits PHI for the wrong account. A false deny hides a user's own or shared records.
- **Oracle (independent of the service):** owner → allow; else privacy `private` → deny; else no share or inactive share → deny; else expiry in the past → deny; else share rank must be ≥ required rank (`view` < `edit` < `full`).

## Scope

Covered:

- `app/services/patient_access.py`: `PatientAccessService.can_access_patient`, `_check_individual_sharing`, `accessible_patient_ids`

Not covered, verify separately:

- `verify_patient_access` in `app/api/deps.py` and other route callers. The checker never executes them, so a caller that skips the service or passes the wrong permission still passes this check.

Out of scope:

- Family sharing (commented as not implemented)
- Custom permission JSON on a share
- MCP token scopes
- Admin model browser routes
- Invitation accept/reject ordering (share rows are given as already stored)

Bounds: two users, one patient per case, privacy in `{owner, private}`, share level in `{none, view, edit, full}`, active true/false, expiry none/past/future, required permission view/edit/full. Time is "now" from `get_utc_now()`. SQLite in-memory-file database, foreign keys on.

A pass covers this matrix, not every route and not concurrent share updates.

## Coverage record

- Files: `app/services/patient_access.py`
- Last confirmed against commit: `2398cd98` plus the working tree that added this skill
- When those files change after that commit, rerun the check and move the sync commit forward only after confirming the oracle still describes the code.

## Run

From the repo root, with the project venv:

```bash
.venv/bin/python .agents/skills/verify-patient-access/scripts/check_patient_access.py
```

Exit 0 prints `patient access matches the oracle`. Exit 1 prints mismatched cases in the terms above.

Show the check can fail (broken privacy deny):

```bash
.venv/bin/python .agents/skills/verify-patient-access/scripts/check_patient_access.py --broken privacy
```

That run must exit 1. If it exits 0, the checker is not observing privacy and must be fixed.

## If a change touches access control

1. Read `PatientAccessService.can_access_patient` and `accessible_patient_ids`.
2. If the intended policy changed, update the oracle in the checker and this skill in the same change.
3. Run the checker. A failure is a real bug or an outdated oracle. Do not weaken the property to make it pass.
4. Tell a counterexample as: which user, whether they own the patient, privacy, share fields, required permission, expected vs actual.
5. After the covered code and the checker agree, set the coverage commit to the new HEAD.

This check is not TLA+. Do not invoke `/statechart` for it.

## Why this tool

The question is whether the access functions themselves are right for every combination of the stored fields they read. Generated inputs against the real Python code answer that. A hand-written TLA+ model would restate the policy without executing `PatientAccessService`.
