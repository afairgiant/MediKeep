# MediKeep verification map

This directory is the maintained source for verifying the user-facing behavior of MediKeep. Read the index before driving the app, then use the matching feature file as the recipe.

## Baseline preconditions

- Launch with `.agents/skills/verify-medikeep/scripts/control-medikeep launch`.
- UI: `http://127.0.0.1:3000`. API: `http://127.0.0.1:8000`.
- Fresh database user: `admin` / `admin123`. First login requires a password change.
- After the forced change, sign in as `admin` with the verification password (`Verify123` unless a run chose another).
- Run `control-medikeep doctor` and require MediKeep health, this run's ports, and the verify database.
- Never drive an instance that was not started by this verification run.

## Driving conventions

- Start every recipe from the baseline state unless its preconditions say otherwise.
- Prefer labels and accessible names over CSS selectors or DOM position.
- Use the English UI.
- Restore or isolate data by using a fresh verify database per launch. Do not remove proof artifacts during cleanup.
- API reads may confirm persistence after a UI mutation. They do not replace the UI journey.

## Proof and skip reporting

- Capture the user action and the resulting state, not only the final screen.
- UI proof includes a screenshot with MediKeep identity visible.
- Mutation proof includes a second view of the stored value after navigation or reload.
- Record the feature ID and entry point used with every artifact.
- Report an unreachable path with the attempted action and the unmet precondition.
- Do not report a skipped entry point as verified through a different path.

## Feature entry contract

Each feature file starts with an H1 title and one paragraph describing the user-visible behavior. It then uses exactly four H2 sections in this order.

1. `Sub-features` lists short IDs with one line for each behavior.
2. `How to get to it (user POV)` lists every user entry point.
3. `Driving it with <harness>` starts with `Preconditions:` and uses labeled bullets that pair each user action with an exact command and observable result.
4. `Gotchas` lists traps that can waste or invalidate a verification run.

Keep implementation details out of the map. Name only user paths, stable handles, required state, commands, and observable proof.

## Features

- [Sign in](./sign-in.md) covers the login form, forced first password change, failed credentials, and reaching the dashboard.
- [Add a medication](./add-medication.md) covers opening the medication form, saving a named medication, and seeing it in the list after reload.
- [Search records](./search-records.md) covers dashboard search and the `/search` page for a saved medication name.
- [View dashboard](./view-dashboard.md) covers the signed-in dashboard, active patient identity, and navigation to medications.
