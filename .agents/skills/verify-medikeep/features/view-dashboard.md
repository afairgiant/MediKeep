# View dashboard

The dashboard is the signed-in home screen. It shows the active patient context, search, and navigation into medical record lists such as medications.

## Sub-features

- `dash-open` loads `/dashboard` for a signed-in user.
- `dash-patient` shows the active patient identity created for `admin`.
- `dash-nav-meds` reaches `/medications` from the dashboard or nav.
- `dash-unauth` redirects a signed-out visit to login.

## How to get to it (user POV)

- Sign in and land on `/dashboard`.
- Open `/dashboard` directly while signed in.
- Choose Dashboard in the navigation.

## Driving it with the browser

Preconditions:

- Signed in as `admin` with password `Verify123`.
- `control-medikeep doctor` reports ok.

- **Open dashboard.** Go to `http://127.0.0.1:3000/dashboard`. The page is the signed-in dashboard, not the login form. A search field with placeholder `Search medical records...` is visible.
- **Patient context.** The default admin patient is present (first name `Admin`, last name `User` on a fresh install).
- **Proof.** Before leaving the dashboard, save `view-dashboard/dashboard.png` in the evidence dir. The screenshot shows MediKeep and the signed-in dashboard.
- **Open medications.** Open `/medications` from navigation or by URL. The heading `Medications` appears.
- **Signed-out guard.** Sign out if possible, then open `/dashboard`. The login form appears.

## Gotchas

- A fresh admin patient uses placeholder demographics (`Admin` / `User`, birth date 1990-01-01). That is seed data, not a failed login.
- Layout changes at mobile widths. Drive a desktop viewport unless the change under test is responsive.
- Completing only login is not dashboard proof. Open `/dashboard` and capture it.
- A `What's New` dialog may cover the dashboard after login. Dismiss it with `Got it` before capturing proof.
