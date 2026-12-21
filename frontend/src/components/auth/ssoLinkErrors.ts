/** The server accepted the password and now needs the account's second factor. */
export const SSO_LINK_CODE_REQUIRED = 'sso_link_code_required';

// Refusals the user can fix by typing again, so the link dialog stays open
const RETRYABLE_LINK_ERRORS = new Set([
  'invalid_credentials',
  SSO_LINK_CODE_REQUIRED,
  'mfa_code_invalid',
  'mfa_code_reused',
  'mfa_backup_code_reused',
  // The authenticator cannot be checked, but a backup code can
  'mfa_secret_unavailable',
  'login_rate_limited',
  'mfa_rate_limited',
]);

export function isRetryableLinkError(code: string | null | undefined): boolean {
  return !!code && RETRYABLE_LINK_ERRORS.has(code);
}
