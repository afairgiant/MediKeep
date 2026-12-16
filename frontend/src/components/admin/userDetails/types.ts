/** Shared by the User Management table and the per-user dialog. */

/** A user as the admin model API returns it. */
export interface AdminUser {
  id: number;
  username: string;
  email: string;
  full_name: string | null;
  role: string;
  auth_method: string | null;
  sso_provider: string | null;
  is_active: boolean;
  last_login_at: string | null;
  created_at: string | null;
}

/** An entry of the security summary; users with neither state are left out. */
export interface UserSecurity {
  totp_enabled: boolean;
  backup_codes_remaining: number;
  sign_in_locked: boolean;
}

// Above the admin sidebar (1000), which would otherwise cover the dialog's edge
export const USER_DIALOG_Z_INDEX = 2000;

export const USER_DIALOG_TABS = ['general', 'security', 'history'] as const;

export type UserDialogTab = (typeof USER_DIALOG_TABS)[number];

export interface UserActionRequest {
  action: () => Promise<unknown>;
  successKey: string;
  /** A function when the message depends on how far the action got. */
  errorKey: string | (() => string);
  /** Log event name used when the action fails. */
  event: string;
  interpolation?: Record<string, string>;
  /** The user no longer exists afterwards, so the dialog closes. */
  removesUser?: boolean;
}

/** Runs one admin action on the dialog's user; resolves to whether it worked. */
export type RunUserAction = (_request: UserActionRequest) => Promise<boolean>;
