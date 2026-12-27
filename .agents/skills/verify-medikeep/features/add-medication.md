# Add a medication

Add medication lets a signed-in user create a named medication for the active patient and see it in the medications list after reload.

## Sub-features

- `med-open` opens `/medications` and the add form.
- `med-save` persists a medication with a required name.
- `med-list` shows the saved name in the medications list.
- `med-reload` still shows the name after a full page reload.
- `med-cancel` closes the form without creating a row.

## How to get to it (user POV)

- Choose `Medications` in the app navigation, or open `/medications`.
- Choose `Add New Medication`.

## Driving it with the browser

Preconditions:

- Signed in as `admin` after the forced password change (`Verify123`).
- `control-medikeep doctor` reports ok.
- No medication named `Verifycilin` exists yet.

- **Open list.** Go to `http://127.0.0.1:3000/medications`. The heading `Medications` and the button `Add New Medication` are visible.
- **Open form.** Choose `Add New Medication`. A dialog titled `Add New Medication` appears with `Medication Name`.
- **Cancel draft.** Type `Discardicillin` in `Medication Name`, choose `Cancel`. The dialog closes. The list does not show `Discardicillin`.
- **Save medication.** Choose `Add New Medication`, fill `Medication Name` with `Verifycilin`, leave `Medication Type` at its default, choose `Add Medication`. The dialog closes.
- **Confirm list.** The medications list shows `Verifycilin`.
- **Confirm reload.** Reload `/medications`. `Verifycilin` is still listed.
- **Proof.** Save `add-medication/list.png` in the evidence dir. The screenshot shows MediKeep, Medications, and `Verifycilin`.

## Gotchas

- `Medication Name` must be at least 2 characters.
- An empty required field shows a form error instead of saving. Fill `Medication Name` before `Add Medication`.
- View-only shared patients disable `Add New Medication`. The default admin patient is owned, so the button is enabled.
- A toast or closed dialog alone is insufficient proof. Reload the list.
