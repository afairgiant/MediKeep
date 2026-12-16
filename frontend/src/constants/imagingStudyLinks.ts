import { apiService } from '../services/api';
import { ENCOUNTER_LINK_TYPE_BY_KEY } from './encounterLinkTypes';
import type { LinkRow, LinkSource } from '../types/encounterLinks';
import { asList, asString, type Raw } from '../utils/rawValues';

/** Records that show the imaging studies linked to them (the link is made on either side). */
export type RecordImagingStudyPath = 'procedures' | 'conditions';

/** Row from a record-side response (/{type}/{id}/imaging-studies). */
export const recordImagingStudyRow = (raw: Raw): LinkRow => ({
  id: raw.id as number,
  targetId: raw.imaging_study_id as number,
  name: asString(raw.imaging_study_name) ?? `#${String(raw.imaging_study_id)}`,
  date: asString(raw.imaging_study_date),
  status: null,
  relevanceNote: asString(raw.relevance_note),
  purpose: null,
});

/** Link source for a procedure's or condition's "Imaging Studies" card. */
export const recordImagingStudyLinkSource = (
  recordPath: RecordImagingStudyPath,
  recordId: number,
  patientId: number | null | undefined
): LinkSource => ({
  loadRows: async signal =>
    asList(
      await apiService.getRecordImagingStudyLinks(recordPath, recordId, signal)
    ).map(recordImagingStudyRow),
  fetchCandidates: signal =>
    patientId
      ? ENCOUNTER_LINK_TYPE_BY_KEY.imagingStudies.fetchCandidates(
          patientId,
          signal
        )
      : Promise.resolve([]),
  createLinks: async (ids, note) => {
    await apiService.createRecordImagingStudyLinksBulk(recordPath, recordId, {
      imaging_study_ids: ids,
      relevance_note: note,
    });
  },
  updateLink: async (row, updates) => {
    await apiService.updateRecordImagingStudyLink(
      recordPath,
      recordId,
      row.id,
      {
        relevance_note: updates.relevance_note ?? null,
      }
    );
  },
  removeLink: async row => {
    await apiService.deleteRecordImagingStudyLink(recordPath, recordId, row.id);
  },
});

/**
 * Link source for an imaging study's "Procedures" or "Conditions" card. The study-side
 * rows have the same shape as a visit's, so the visit link type reads them.
 */
export const imagingStudyLinkSource = (
  linkType: RecordImagingStudyPath,
  studyId: number,
  patientId: number | null | undefined
): LinkSource => {
  const config = ENCOUNTER_LINK_TYPE_BY_KEY[linkType];
  return {
    loadRows: async signal =>
      asList(
        await apiService.getImagingStudyLinks(studyId, linkType, signal)
      ).map(config.toRow),
    fetchCandidates: signal =>
      patientId
        ? config.fetchCandidates(patientId, signal)
        : Promise.resolve([]),
    createLinks: async (ids, note, purpose) => {
      await apiService.createImagingStudyLinksBulk(
        studyId,
        linkType,
        config.bulkBody(ids, note, purpose)
      );
    },
    updateLink: async (row, updates) => {
      await apiService.updateImagingStudyLink(studyId, linkType, row.id, {
        relevance_note: updates.relevance_note ?? null,
      });
    },
    removeLink: async row => {
      await apiService.deleteImagingStudyLink(studyId, linkType, row.id);
    },
  };
};
