import { apiService } from '../services/api';
import {
  ENCOUNTER_LINK_TYPE_BY_KEY,
  genericBody,
  genericRow,
} from './encounterLinkTypes';
import type { LinkRow, LinkSource } from '../types/encounterLinks';
import { asList, asString, type Raw } from '../utils/rawValues';

/** Records that show the imaging studies linked to them (the link is made on either side). */
export type RecordImagingStudyPath =
  | 'procedures'
  | 'conditions'
  | 'lab-results';

/** Kinds of record an imaging study's own dialog links to, besides visits. */
export const IMAGING_STUDY_LINK_KINDS = [
  'procedures',
  'conditions',
  'labResults',
] as const;

export type ImagingStudyLinkKind = (typeof IMAGING_STUDY_LINK_KINDS)[number];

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

/** Link source for a procedure's, condition's or lab result's "Imaging Studies" card. */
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
 * Link source for an imaging study's "Procedures", "Conditions" or "Lab Results" card.
 * Study-side rows have the generic shape of a visit's links, without a purpose.
 */
export const imagingStudyLinkSource = (
  kind: ImagingStudyLinkKind,
  studyId: number,
  patientId: number | null | undefined
): LinkSource => {
  const config = ENCOUNTER_LINK_TYPE_BY_KEY[kind];
  const linkPath = config.apiPath;
  return {
    loadRows: async signal =>
      asList(
        await apiService.getImagingStudyLinks(studyId, linkPath, signal)
      ).map(genericRow),
    fetchCandidates: signal =>
      patientId
        ? config.fetchCandidates(patientId, signal)
        : Promise.resolve([]),
    createLinks: async (ids, note) => {
      await apiService.createImagingStudyLinksBulk(
        studyId,
        linkPath,
        genericBody(ids, note)
      );
    },
    updateLink: async (row, updates) => {
      await apiService.updateImagingStudyLink(studyId, linkPath, row.id, {
        relevance_note: updates.relevance_note ?? null,
      });
    },
    removeLink: async row => {
      await apiService.deleteImagingStudyLink(studyId, linkPath, row.id);
    },
  };
};
