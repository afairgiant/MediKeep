# Sign in

Sign in lets a user authenticate with a username and password, complete a required first password change, and reach the dashboard. Failed credentials stay on the login page.

## Sub-features

- `signin-open` shows the login form at `/login`.
- `signin-force-password` requires a new password on the first login of a fresh verify database.
- `signin-success` reaches `/dashboard` after a valid password.
- `signin-reject` stays on login and shows an error for a wrong password.
- `signin-protect` sends an unauthenticated visit to `/medications` back to login.

## How to get to it (user POV)

- Open `http://127.0.0.1:3000/` or `/login`.
- Open a protected path such as `/dashboard` while signed out.
- After a successful first login on a fresh install, complete `Password Change Required`.

## Driving it with the browser

Preconditions:

- `control-medikeep doctor` reports ok.
- Fresh verify database: `admin` still has `must_change_password`.
- Browser has no MediKeep session.

- **Open login.** Go to `http://127.0.0.1:3000/login`. The `Username` and `Password` fields and the `Sign In` button are visible.
- **Reject bad password.** Fill `Username` with `admin`, `Password` with `wrong-password`, choose `Sign In`. The page stays on login and shows an error. The dashboard does not appear.
- **First login.** Fill `Username` with `admin`, `Password` with `admin123`, choose `Sign In`. The heading `Password Change Required` appears.
- **Set password.** Fill `Current Password` with `admin123`, `New Password` and `Confirm New Password` with `Verify123`, choose `Set New Password`. The dashboard loads.
- **Protected route while signed out.** Sign out if a control is available, or use a fresh browser profile. Open `http://127.0.0.1:3000/medications`. The login form appears.
- **Proof.** Screenshot the dashboard after the password change to `artifacts` under the evidence dir as `sign-in/dashboard.png`. The screenshot shows MediKeep and a signed-in dashboard, not the login form.

## Gotchas

- `admin123` works only until the forced password change succeeds.
- The new password must include a letter and a number and be at least 6 characters.
- Vite may take a few seconds after launch before `/login` hydrates. Wait for the `Sign In` button, not a fixed sleep alone.
- SSO buttons are absent unless the instance was started with SSO enabled. This verify launch leaves SSO off.
- After first login, a `What's New` dialog can cover the password-change form. Choose `Got it` or `Close modal`, then continue.
