export const AUDIT_LOG_PATH = '/admin/audit-log';

/**
 * Where the reader was in the audit log when they opened a record from it.
 * Carried in the router state, so a record page knows to go back there.
 */
export interface AuditReturn {
  page: number;
  search: string;
  dateRange: [unknown, unknown];
  actionFilter: string | null;
  entityTypeFilter: string | null;
  userFilter: string | null;
  actorFilter: string | null;
  /** The entry whose dialog was open; null when opened from the list. */
  entryId: number | null;
}

/** The audit log position in a location's state, or null if it has none. */
export const readAuditReturn = (state: unknown): AuditReturn | null =>
  (state as { auditReturn?: AuditReturn } | null)?.auditReturn ?? null;
