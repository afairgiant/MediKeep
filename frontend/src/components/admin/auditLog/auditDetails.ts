import type { TFunction } from 'i18next';
import { ACTOR_MCP } from '../../shared/AgentLabel';
import type { AuditEntry } from './auditEntry';

/** The extra details stored with an entry; which keys it has varies. */
export type AuditDetails = Record<string, unknown>;

interface FormatContext {
  t: TFunction<any>;
  formatDateTime: (_value: string) => string;
  entityTypeLabel: (_entityType: string) => string;
}

interface DetailField {
  labelKey: string;
  label: string;
  format: (_value: unknown, _context: FormatContext) => string | null;
}

export interface DetailRow {
  key: string;
  label: string;
  value: string;
}

const asText = (value: unknown): string | null => {
  if (typeof value === 'number') return String(value);
  return typeof value === 'string' && value ? value : null;
};

const asDateTime = (
  value: unknown,
  { formatDateTime }: FormatContext
): string | null => {
  const text = asText(value);
  return text && formatDateTime(text);
};

const translated =
  (prefix: string) =>
  (value: unknown, { t }: FormatContext): string | null => {
    const text = asText(value);
    return text && String(t(`${prefix}.${text}`, { defaultValue: text }));
  };

/** "Medication: 2, Lab Result: 1" from the counts per record type. */
const asRecordCounts = (
  value: unknown,
  { entityTypeLabel }: FormatContext
): string | null => {
  if (!value || typeof value !== 'object') return null;
  const parts = Object.entries(value).map(
    ([entityType, count]) => `${entityTypeLabel(entityType)}: ${count}`
  );
  return parts.join(', ') || null;
};

const FIELDS: Record<string, DetailField> = {
  tool: {
    labelKey: 'admin:auditLog.dialog.tool',
    label: 'Tool',
    format: asText,
  },
  returned: {
    labelKey: 'admin:auditLog.dialog.returned',
    label: 'Records returned',
    format: asText,
  },
  mcp_token_prefix: {
    labelKey: 'admin:auditLog.dialog.tokenPrefix',
    label: 'Token prefix',
    format: asText,
  },
  method: {
    labelKey: 'admin:auditLog.dialog.signInMethod',
    label: 'Sign-in method',
    format: translated('admin:auditLog.signInMethods'),
  },
  ended_at: {
    labelKey: 'admin:auditLog.dialog.lockoutEnded',
    label: 'Lockout ended',
    format: asDateTime,
  },
  revoked_count: {
    labelKey: 'admin:auditLog.dialog.tokensRevoked',
    label: 'AI access tokens revoked',
    format: asText,
  },
  operation: {
    labelKey: 'admin:auditLog.dialog.tagChange',
    label: 'Tag change',
    format: translated('admin:auditLog.tagOperations'),
  },
  records_changed: {
    labelKey: 'admin:auditLog.dialog.recordsChanged',
    label: 'Records changed',
    format: asRecordCounts,
  },
  deleted: {
    labelKey: 'admin:auditLog.dialog.entriesDeleted',
    label: 'Entries deleted',
    format: asText,
  },
  cutoff: {
    labelKey: 'admin:auditLog.dialog.cutoff',
    label: 'Removed entries older than',
    format: asDateTime,
  },
};

// Which stored values are worth showing, and for which entries. A key means
// different things to different writers ("method" is also the parser of a PDF
// extraction), so keys are picked by the kind of entry, never by name alone.
const GROUPS: { applies: (_entry: AuditEntry) => boolean; keys: string[] }[] = [
  {
    applies: entry => entry.actor_type === ACTOR_MCP,
    keys: ['tool', 'returned', 'mcp_token_prefix'],
  },
  {
    applies: entry =>
      entry.action === 'login' || entry.action === 'login_failed',
    keys: ['method'],
  },
  {
    applies: entry => entry.action === 'sign_in_lockout_cleared',
    keys: ['ended_at'],
  },
  {
    // An administrator taking AI access away is recorded as a change to a user
    applies: entry =>
      entry.action === 'updated' && entry.entity_type === 'user',
    keys: ['revoked_count'],
  },
  {
    applies: entry => entry.entity_type === 'tag',
    keys: ['operation', 'records_changed'],
  },
  {
    applies: entry => entry.action === 'maintenance_completed',
    keys: ['deleted', 'cutoff'],
  },
];

/** The stored values to show for an entry; empty when there are none to fetch. */
export const detailKeys = (entry: AuditEntry): string[] =>
  GROUPS.filter(group => group.applies(entry)).flatMap(group => group.keys);

export const detailRows = (
  keys: string[],
  details: AuditDetails,
  context: FormatContext
): DetailRow[] =>
  keys.flatMap(key => {
    const field = FIELDS[key];
    const value = field.format(details[key], context);
    if (value === null) return [];
    const label = String(context.t(field.labelKey, field.label));
    return [{ key, label, value }];
  });
