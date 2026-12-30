import type { TFunction } from 'i18next';
import type { AgentActivity } from '../../shared/AgentLabel';
import { lockoutEndText } from '../lockoutEndText';

/** One entry of the admin audit log, as the list returns it. */
export interface AuditEntry extends AgentActivity {
  id: number;
  user_id?: number | null;
  username?: string | null;
  action: string;
  entity_type: string;
  entity_type_display: string;
  entity_id?: number | null;
  description: string;
  timestamp?: string | null;
  ip_address?: string | null;
  user_agent?: string | null;
  failure_reason?: string | null;
  lockout_end_cause?: string | null;
  lockout_username?: string | null;
}

export const ACTION_COLORS: Record<string, string> = {
  created: 'green',
  updated: 'blue',
  deleted: 'red',
  viewed: 'gray',
  uploaded: 'cyan',
  downloaded: 'cyan',
  login: 'teal',
  logout: 'orange',
  two_factor_enabled: 'green',
  two_factor_disabled: 'orange',
  two_factor_reset: 'orange',
  backup_codes_regenerated: 'blue',
  sessions_revoked: 'orange',
  sign_in_lockout_cleared: 'blue',
  activated: 'green',
  deactivated: 'red',
  completed: 'green',
  cancelled: 'orange',
  backup_created: 'indigo',
  maintenance_started: 'yellow',
  maintenance_completed: 'green',
};

// Entity types that have admin model views (matches MODEL_REGISTRY keys)
const LINKABLE_ENTITY_TYPES = new Set([
  'user',
  'patient',
  'practitioner',
  'pharmacy',
  'medication',
  'lab_result',
  'lab_result_file',
  'lab_test_component',
  'vitals',
  'condition',
  'allergy',
  'immunization',
  'procedure',
  'treatment',
  'encounter',
  'emergency_contact',
  'insurance',
  'family_member',
  'family_condition',
  'entity_file',
  'injury',
  'injury_type',
  'symptom',
  'symptom_occurrence',
  'medical_equipment',
  'blood_donation',
  'patient_share',
  'invitation',
  'family_history_share',
]);

/** Where the record an entry is about can be opened, or null if it cannot. */
export function getEntityLink(entry: AuditEntry): string | null {
  if (
    !entry.entity_id ||
    !LINKABLE_ENTITY_TYPES.has(entry.entity_type) ||
    entry.action === 'deleted'
  ) {
    return null;
  }
  return `/admin/models/${entry.entity_type}/${entry.entity_id}`;
}

export const auditActionLabel = (
  t: TFunction<any>,
  action: string,
  fallback: string = action
): string =>
  String(t(`admin:auditLog.actions.${action}`, { defaultValue: fallback }));

export const auditUserName = (t: TFunction<any>, entry: AuditEntry): string =>
  entry.action === 'login_failed' && !entry.user_id
    ? String(t('admin:auditLog.unknownUser'))
    : entry.username || String(t('admin:auditLog.system', 'System'));

/** The entry's message, translated where the app knows how to. */
export const auditDescription = (
  t: TFunction<any>,
  entry: AuditEntry
): string => lockoutEndText(t, entry) ?? entry.description;
