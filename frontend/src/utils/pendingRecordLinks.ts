import type {
  RecordLinkKind,
  RecordLinkPath,
} from '../constants/recordLinkKinds';
import { recordLinkSource } from '../constants/recordLinkSources';
import { notifyWarning } from './notifyTranslated';
import { savePendingLinks } from './pendingLinks';
import type { PendingLink } from '../types/encounterLinks';

/** The form field that holds the links of each kind chosen before the record exists. */
export const PENDING_LINK_FIELDS = {
  conditions: 'pending_condition_links',
  medications: 'pending_medication_links',
  procedures: 'pending_procedure_links',
  treatments: 'pending_treatment_links',
  injuries: 'pending_injury_links',
  symptoms: 'pending_symptom_links',
} as const;

export type PendingLinkKind = keyof typeof PENDING_LINK_FIELDS;

export type PendingByKind = Partial<Record<RecordLinkKind, PendingLink[]>>;

/** The links of these kinds chosen in an Add form, by kind, from its form data. */
export const pendingByKind = (
  formData: object,
  kinds: readonly string[]
): PendingByKind =>
  Object.fromEntries(
    kinds.map(kind => [
      kind,
      (formData as Record<string, PendingLink[] | undefined>)[
        PENDING_LINK_FIELDS[kind as PendingLinkKind]
      ],
    ])
  );

/**
 * Link the records chosen in an Add form once the record exists, and warn once if any
 * call fails. The record is already created, so a failure never blocks the form.
 */
export const linkPendingRecordLinksOrWarn = async (
  recordPath: RecordLinkPath,
  recordId: number,
  pending: PendingByKind
): Promise<void> => {
  const chosen = (Object.keys(pending) as RecordLinkKind[]).flatMap(kind =>
    (pending[kind] ?? []).map(link => ({ kind, link }))
  );
  if (!chosen.length) return;

  const failed = await savePendingLinks(
    chosen,
    ({ kind, link }) =>
      recordLinkSource(kind, recordPath, recordId, null).createLinks(
        [link.entityId],
        link.relevanceNote,
        link.purpose
      ),
    {
      event: 'record_pending_links_failed',
      message: 'Failed to link records to new record',
      component: 'linkPendingRecordLinksOrWarn',
      context: { recordPath, recordId },
    }
  );
  if (failed > 0) {
    notifyWarning('common:recordRelationships.recordLinkFailed', {
      title: 'common:visits.notifications.relationshipLinkWarning',
    });
  }
};
