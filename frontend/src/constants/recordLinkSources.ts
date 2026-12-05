import { conditionMedicationLinkSource } from './conditionMedicationLinks';
import {
  imagingStudyLinkSource,
  recordImagingStudyLinkSource,
  type RecordImagingStudyPath,
} from './imagingStudyLinks';
import { medicationConditionLinkSource } from './medicationConditionLinks';
import { genericVisitLinkSource } from './recordEncounterLinks';
import { recordLabResultLinkSource } from './recordLabResultLinks';
import type { RecordLinkKind, RecordLinkPath } from './recordLinkKinds';
import type { LinkSource } from '../types/encounterLinks';

type SourceBuilder = (
  _path: RecordLinkPath,
  _recordId: number,
  _patientId: number | null | undefined
) => LinkSource;

/** Where each kind's links are read and written, unless the record owns them (below). */
const SOURCES: Partial<Record<RecordLinkKind, SourceBuilder>> = {
  visits: genericVisitLinkSource,
  // Medication, procedure and condition links to lab results share the record routes
  labResults: (path, id, patientId) =>
    recordLabResultLinkSource(path as 'medications', id, patientId),
  // The condition's medications and the medication's conditions are the same links
  medications: (_path, id, patientId) =>
    conditionMedicationLinkSource(id, patientId),
  conditions: (_path, id, patientId) =>
    medicationConditionLinkSource(id, patientId),
  imagingStudies: (path, id, patientId) =>
    recordImagingStudyLinkSource(path as RecordImagingStudyPath, id, patientId),
};

/** Kinds a record reads from its own routes. */
const OWNED_SOURCES: Partial<
  Record<RecordLinkPath, Partial<Record<RecordLinkKind, SourceBuilder>>>
> = {
  'imaging-studies': {
    procedures: (_path, id, patientId) =>
      imagingStudyLinkSource('procedures', id, patientId),
    conditions: (_path, id, patientId) =>
      imagingStudyLinkSource('conditions', id, patientId),
  },
};

/** The link source behind one kind's tab on a record's dialog. */
export const recordLinkSource = (
  kind: RecordLinkKind,
  path: RecordLinkPath,
  recordId: number,
  patientId: number | null | undefined
): LinkSource => {
  const build = OWNED_SOURCES[path]?.[kind] ?? SOURCES[kind];
  if (!build) throw new Error(`No ${kind} links for ${path}`);
  return build(path, recordId, patientId);
};
