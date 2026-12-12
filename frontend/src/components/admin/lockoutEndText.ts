import type { TFunction } from 'i18next';

interface LockoutEntry {
  /** Set on an entry for an ended sign-in lockout. */
  lockout_end_cause?: string | null;
  lockout_username?: string | null;
  description?: string | null;
}

/**
 * The description of an ended sign-in lockout in the reader's language, or null
 * for any other entry. The stored description is always English.
 */
export const lockoutEndText = (
  t: TFunction<any>,
  entry: LockoutEntry
): string | null =>
  entry.lockout_end_cause
    ? String(
        t(`admin:auditLog.lockoutEnded.${entry.lockout_end_cause}`, {
          username: entry.lockout_username,
          defaultValue: entry.description,
        })
      )
    : null;
