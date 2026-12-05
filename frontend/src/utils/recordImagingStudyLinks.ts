import type { RecordImagingStudyPath } from '../constants/imagingStudyLinks';
import { apiService } from '../services/api';
import { notifyWarning } from './notifyTranslated';
import { savePendingLinks } from './pendingLinks';
import { groupByNoteAndPurpose } from './recordVisitLinks';
import type { PendingLink } from '../types/encounterLinks';

/**
 * Link the imaging studies chosen in a record's Add form once the record exists, and
 * warn once if any call fails. Links sharing a note go in one bulk call. The record
 * itself is already created, so a failure never blocks the form.
 */
export const linkPendingImagingStudiesOrWarn = async (
  recordPath: RecordImagingStudyPath,
  recordId: number,
  pending?: PendingLink[]
): Promise<void> => {
  if (!pending?.length) return;
  const failed = await savePendingLinks(
    groupByNoteAndPurpose(pending),
    group =>
      apiService.createRecordImagingStudyLinksBulk(recordPath, recordId, {
        imaging_study_ids: group.map(link => link.entityId),
        relevance_note: group[0].relevanceNote,
      }),
    {
      event: 'record_pending_imaging_study_links_failed',
      message: 'Failed to link imaging studies to new record',
      component: 'linkPendingImagingStudiesOrWarn',
      context: { recordPath, recordId },
    }
  );
  if (failed > 0) {
    notifyWarning('common:recordRelationships.imagingStudyLinkFailed', {
      title: 'common:visits.notifications.relationshipLinkWarning',
    });
  }
};
