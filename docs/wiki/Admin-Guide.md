# Admin Guide

This guide covers the administrative features available to users with the **admin** role in MediKeep.

---

## Overview

Admin users have access to a dedicated Admin Panel with system-wide management capabilities. Regular users manage their own patients and records; admins can additionally manage users, reference data, backups, and system health.

To access the Admin Panel, click the **Admin** link in the navigation sidebar (visible only to admin users).

---

## Admin Dashboard

The Admin Dashboard provides a system overview at a glance:

- **User count** - Total registered users
- **Patient count** - Total patient profiles in the system
- **Storage usage** - Disk space used by uploads and documents
- **System health** - Database status and connectivity
- **Quick actions** - Shortcuts to common admin tasks

---

## User Management

Admins can manage all user accounts in the system.

### Viewing Users

**Admin > User Management** lists each user's name, username and email, their role, and whether the account is active. A **Locked out** badge marks a user who cannot sign in for the moment (see [Two-Factor Recovery](#two-factor-recovery)). On a phone each user is shown as a card.

The search box finds users by username (not by name or email). The role, sign-in method and status filters apply to the page of 20 you are looking at.

Choose **Manage**, or the user's name, to open that user. Everything you can do to an account is in this dialog:

| Tab | Shows | Actions |
|---|---|---|
| **General** | Username, email, full name, role, status, when the account was created and when it last signed in | Change role, deactivate or activate, delete |
| **Security** | Sign-in method (local, SSO or both), password, two-factor and its remaining backup codes, sign-in lockout, and [AI access (MCP)](#ai-access-mcp) while that feature is on | Reset password, reset two-factor, clear sign-in lockout, allow or disallow AI access, revoke tokens |
| **Login History** | Sign-ins, failed sign-ins and ended lockouts, newest first, 20 to a page, with IP address and device | |

Each change is confirmed inside the dialog before it is made. The address bar follows the dialog (`/admin/users?user=<id>&tab=general`, `security` or `history`), so you can bookmark or share a link to one user. Only administrators can open it. Your browser's Back button closes the dialog.

### Creating Users

- Create new user accounts with username, email, and password
- Assign role (user or admin)
- Use the **Add New** button on the User Management page. This works even when public registration is disabled, so it is the way to add users in that case.

### Editing Users

- Change a user's role with **Change role** on the **General** tab. You cannot remove your own admin role.
- Name and email are not edited here. Use **Data Models** if you need to correct them.

### Password Reset

- Reset a user's password with **Reset password** on the **Security** tab. It needs at least 6 characters, with a letter and a number.
- The user will need to use the new password on their next sign-in. Leave **Force password change on next login** ticked to make them choose their own.
- For an SSO account, setting a password also lets them sign in with it, as well as through SSO.

### Deactivating / Deleting Users

- **Deactivate** (General tab) prevents sign-in without removing the user's data.
- **Delete user**, in the **Danger zone** of the General tab, removes the account and its data. It cannot be undone, and asks you to type the username.
- You cannot deactivate or delete your own account.

### Emergency Admin Recovery (CLI)

If every admin account is ever demoted, deactivated, or deleted, the admin panel itself becomes unreachable and no UI action can recover it. MediKeep ships a CLI recovery script (`app/scripts/create_emergency_admin.py`) that runs directly against the database and can either **promote an existing user back to admin** (preserving their password) or **create a fresh admin user**.

**Most common recovery — default `admin` account was demoted:**

```bash
docker exec -it <container_name> python app/scripts/create_emergency_admin.py --username admin
```

The script auto-detects state and picks promote-vs-create, shows a plan, asks for confirmation, and writes to both the security log and the activity log so the recovery action appears under the admin activity log after you regain access.

**Why this should be rare:** the server refuses to demote, deactivate or delete the last administrator, and you cannot do any of those to your own account. If the system is left with no usable admin anyway, for example after editing the database directly, the admin panel is unreachable and this script is the way back. MediKeep logs a `WARNING`-level security event on every app startup when zero admin users exist, so a lockout shows up in `logs/security.log` on the next restart.

Full CLI documentation: [`app/scripts/README_EMERGENCY_ADMIN.md`](../../app/scripts/README_EMERGENCY_ADMIN.md).

### Two-Factor Recovery

Users turn two-factor authentication on for their own account in Settings. When one of them cannot get past the code step:

1. **They still have a backup code.** They choose "Use a backup code" at sign-in, then turn two-factor off and on again in Settings to set up a new phone and get new codes. Nothing for you to do.
2. **No backup codes left.** In **Admin > User Management**, open the user, go to the **Security** tab and choose **Reset two-factor**. This removes their authenticator, backup codes and remembered browsers and signs out all their sessions; their password is unchanged. They get a "Two-factor turned off" notification if they have that event turned on. The same tab shows whether they have it on and how many backup codes they have left. If no admin can sign in, reset it from the host instead:

   ```bash
   docker exec -it <container_name> python app/scripts/reset_user_mfa.py --username alice
   ```

3. **Everyone is locked out**, usually because `SECRET_KEY` changed or a backup was restored onto a server with a different one. Set `TWO_FACTOR_ENABLED=false` in the container environment and restart. Users then sign in with their password alone. Restore the original `SECRET_KEY` if you can, then remove the setting. MediKeep logs a warning at every startup while it is off and users are enrolled.

**Locked out after too many wrong attempts.** Wrong passwords or codes lock a user out for a while (15 minutes by default). The User Management list marks them **Locked out**; open the user and choose **Clear sign-in lockout** on the **Security** tab to let them try again now instead of waiting. If the lockout is on their network address because of failures across many usernames, it is not cleared and ends on its own. On a server running more than one worker, the lockout is cleared only in the worker that handled your click.

**When a lockout ends.** The end of a lockout is recorded as well as its start, in the Audit Log (action **Sign-in lockout cleared**), in the user's **Login History** and in the security log. The description says how it ended:

- **cleared by an administrator:** recorded under the administrator who did it, with their IP address and device.
- **ended automatically:** the waiting time passed. The entry appears within about 15 seconds.
- **ended by a server restart:** lockouts are held in memory, so stopping or restarting the server ends them.

Filtering the Audit Log by user shows the automatic and restart entries under the locked account, but an administrator's clearing under the administrator; the Login History tab shows all three for the account. A server that stops without shutting down cleanly records nothing for the lockouts it held. A lockout on a username that does not exist has no account, so its end is not recorded.

**Failed sign-ins in the Audit Log.** Each counted failure appears as a red **Failed sign-in** entry with the reason: wrong password, unknown username, account deactivated, wrong code, code already used, or locked. Filter the Audit Log by the **Failed sign-in** action, or open a user and go to the **Login History** tab to see their failures next to their sign-ins. Both the Audit Log and Login History have a **Device** column naming the browser and system each entry came from, such as "Firefox on Windows"; hover over it for the full user agent the browser sent. An entry made by an agent shows **MCP client** instead, since no browser was involved. The Audit Log's CSV export includes the IP address and full user agent. When the username does not exist the entry shows **Unknown user**, and what was typed is not saved, since people sometimes type a password into that box. Attempts refused during a lockout are not written, so a password-guessing run adds a limited number of entries. The **Activity history** retention setting (Admin Settings > Data and storage) removes them along with other activity.

Backup codes keep working after a `SECRET_KEY` change; authenticator codes do not. Keep `SECRET_KEY` set and stable: while it is unset, nobody can turn two-factor on. Details: [Deployment Guide, Two-Factor Authentication](../developer-guide/04-deployment.md#two-factor-authentication).

---

## AI access (MCP)

AI access lets a user's AI agents work with their medical records through the Model Context Protocol. It is off until an administrator turns it on, and nothing about it appears if the server was started with `FEATURE_MCP_ENABLED=false` (see the [Deployment Guide](../developer-guide/04-deployment.md)). What users do with it is in [MCP Integration](MCP-Integration.md).

A user's records are reachable only when all of these hold: AI access is on for the server, an administrator has allowed the account, the user has switched it on, and the user's token permits it. You control the first two.

Two things revoke every token on the server without clearing any other AI access setting:

- **Restarting with `FEATURE_MCP_ENABLED=false`**, which also turns AI access off for the server. After restarting with the flag on, turn it back on at **Admin > AI access (MCP)**; users need only new tokens.
- **Restoring a database or full backup.** The other AI access settings, yours and your users', come back as they were in the backup. After a restore from the command line, restart MediKeep.

### The AI access (MCP) page

**Admin > AI access (MCP)** (under **Tools** in the sidebar) has:

- **Allow AI access (MCP) on this instance:** the switch for the whole server. Turning it off refuses every request, and keeps tokens and settings for when it is turned back on.
- **Longest token lifetime:** from 1 to 9,125 days. Lowering it can expire existing tokens at once, and an expired token cannot be restored.
- **Users:** every account with its status. Search by name, username or email, or filter by status.

| Status | Meaning |
|---|---|
| **Not allowed** | The account cannot use AI access. Every new account starts here. |
| **Allowed, off** | Allowed, but the user has not switched it on, or has switched it off. A token count means tokens still exist and work again if they switch it back on. |
| **On, N tokens** | Allowed and switched on, with that many active tokens. |

Tick users to **Allow**, **Disallow** or **Revoke tokens** for several at once; **Select all on this page** ticks everyone listed. Each button works when at least one ticked user needs it, and acts only on those: **Allow** on users not allowed yet, **Disallow** and **Revoke tokens** on allowed ones. The selection is cleared when you search, filter or change page. Accounts created later start as not allowed.

**Manage** opens that user's dialog on its **Security** tab.

### One user's AI access

On the **Security** tab of a user's dialog:

- **Allowed to use MCP**, with who last changed it and when.
- Whether the user has switched it on. Only the user can change that.
- Their active tokens: name, first characters, when each was created, expires and was last used, and the client name it reported. Revoke one or all of them.

You never see a token's secret, what it may read, or which patients it covers.

**Disallowing** revokes the user's tokens and switches AI access off for them; their access settings are kept. **Revoking** tokens leaves them allowed. Either way, they get a notification if they have that event turned on, and your action is written to the Audit Log and the security log.

Other actions in the same dialog also revoke tokens, and say so before you confirm: **Deactivate**, **Reset password**, and **Reset two-factor**, where you can untick **Also revoke their AI access (MCP) tokens**.

### What agents did

Every call an agent makes is recorded in the Audit Log as a **Viewed** entry, under the user whose token it used. A list of one kind of record is one entry, and so is opening a single record; a call that is refused is not an entry (it goes to the security log). Under the username, a grey line says who really acted: **via MCP: token name (client)**. The client is the name the agent reported about itself, so treat it as a label and not as proof of which program it was. Hover over a long line to read all of it. The token's name is kept with the entry, so it is still shown after the token has been removed. Entries never contain record contents.

- With AI access on, the Audit Log has a **Who acted** filter, **AI agents only (MCP)**, and the CSV export has a **Via** column that is empty for a person's own entries.
- On a user's **Security** tab, **View agent activity in the Audit Log** opens the log for that user with the filter on. If the user has no entries at all, the log is empty and the User filter looks blank; use **Clear Filters** to go back.
- Entries made earlier keep their line, and stay in the log, when AI access is turned off.
- Agent entries are kept and removed with all other activity, under the **Activity history** setting. A short setting also removes the record of what agents did, so if you set one, use at least 90 days: that keeps an agent's activity for as long as its token is still listed.

The Dashboard's **Recent activity** lists show the same line under entries an agent made, but they leave out what agents only read: one conversation would fill them, so reads are in the Audit Log only. On a user's own Dashboard, the token and client names appear only on their own agent's entries; entries made by someone else's agent on a patient they share say only that an agent acted.

---

## Data Model Management

Admins can perform CRUD operations on reference data and lookup tables used throughout the system. This includes:

- **Injury Types** - Predefined injury type classifications available to all users
- **Encounter Types** - Visit/encounter type options
- **Standardized Lab Tests** - Lab test definitions with reference ranges
- **Other Lookup Tables** - Any model in the system can be viewed and managed

### How to Use

1. Navigate to **Admin Panel** > **Model Management**
2. Select a model from the list of available models
3. Browse, create, edit, or delete records
4. All changes are logged in the activity log

---

## Backup & Restore

MediKeep includes a built-in backup system for database protection.

### Creating Backups

1. Go to **Admin Panel** > **Backups**
2. Click **Create Backup**
3. The system creates a database backup and confirms when complete

### Viewing Backup History

- Browse all backups with creation date and size
- Paginated list for easy navigation

### Restoring from Backup

1. Find the backup you want to restore in the backup list
2. Click **Restore**
3. Confirm the restore operation
4. The system restores the database to the selected backup state

**Warning:** Restoring a backup replaces the current database state. Make sure to create a fresh backup before restoring an older one.

### Deleting Backups

- Remove old backups that are no longer needed
- The automatic backup schedule and how long backups are kept are set under **Settings** > **Backups** (see below)

---

## Settings

**Admin Panel** > **Settings** holds the system-wide settings, grouped into sections:

- **General** - **Check for updates** shows signed-in users when a newer MediKeep version is out, in the page footer and next to the version number in their settings. **Show release notes after an upgrade** opens the notes for the new version once for each user, the first time they sign in after an upgrade
- **Users and sign-in** - whether people can create their own accounts from the login page, and the single sign-on status with a **Test SSO Connection** button
- **Data and storage** - how long deleted files stay in the trash, and how long activity history and notification history are kept. Both history settings default to **Keep forever**; when set, a daily job deletes older entries, and older activity also disappears from the Audit Log and Recent Activity
- **Backups** - the automatic backup schedule (every few hours, daily, on chosen days of the week, or monthly), how old a backup can get before clean-up removes it, and the minimum number to always keep. Below the schedule, a preview shows the next three runs, the time zone they run in and, once a backup exists, roughly how many scheduled backups clean-up keeps and how much space they take. The estimate leaves out manual backups; because they also count toward the minimum, clean-up may keep fewer scheduled ones than shown
- **Set by deployment** - values that can only be changed in `docker-compose.yml` or `.env`, shown read-only

Changes are held until you click **Save changes** in the bar at the bottom of the page. **Discard** puts everything back.

Each setting shows where its value comes from:

- **Default** - the built-in value
- **From compose** - set by an environment variable in your deployment files
- **Saved here** - saved on this page; it overrides the environment variable from then on. **Reset to default** removes the saved value so the compose or built-in value applies again

---

## Trash Management

When records are soft-deleted by users, they go to the trash rather than being permanently removed.

- **View trashed records** - Browse soft-deleted records across all models
- **Restore records** - Recover accidentally deleted records
- **Permanently delete** - Remove records from the system entirely

---

## System Health

Monitor the health and status of your MediKeep instance:

- **Database status** - Connection health and performance
- **Storage usage** - Disk space consumption
- **System metrics** - Overview of system resource usage

---

## Activity Logging

All administrative actions are automatically recorded in the activity log:

- **What was done** - Create, read, update, or delete operations
- **Which record** - The entity type and record ID affected
- **Who did it** - The admin user who performed the action
- **When** - Timestamp of the action

This provides a complete audit trail for administrative operations.

### Reading an entry

In the Audit Log, click a row (or press Enter or Space on it) to open **Audit record**: the time, user, action, affected record, whole message, IP address, and the device with its full user agent. **Open record** goes to the record itself, as the link icon in the last column does; neither is offered for a deletion. **Back** on that record returns to the Audit Log where you left it, with the same page and filters and, if you came from **Audit record**, with it open again. In the table, hovering over a description that is cut off shows all of it.

Some entries also have a **Details** section:

- **Agent entries:** the tool called, how many records a list returned, and the token prefix.
- **Sign-ins and failed sign-ins:** the sign-in method.
- **Ended sign-in lockouts:** when the lockout ended.
- **AI access disallowed or tokens revoked:** how many tokens were revoked.
- **Tag changes:** what was done, and how many records of each type changed.
- **Activity history cleanup:** how many entries were deleted, and how old they were.

---

## Maintenance

Admins can run maintenance tasks to keep the system clean:

- **Clean up expired invitations** - Remove invitations that have passed their expiration date
- **Purge soft-deleted records** - Permanently remove records that have been in the trash
- **Database optimization** - Run optimization routines for improved performance

---

## Need Help?

- [User Guide](User-Guide) - End-user documentation
- [Deployment Guide](Deployment-Guide) - Server setup and configuration
- [FAQ](FAQ) - Common questions
