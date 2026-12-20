import { conditionMedicationLinkSource } from './conditionMedicationLinks';
import {
  IMAGING_STUDY_LINK_KINDS,
  imagingStudyLinkSource,
  recordImagingStudyLinkSource,
  type RecordImagingStudyPath,
} from './imagingStudyLinks';
import {
  OWNER_LINK_KINDS,
  ownerLinkSource,
  recordSideLinkSource,
  type OwnerPath,
  type RecordPath,
} from './injurySymptomLinks';
import { medicationConditionLinkSource } from './medicationConditionLinks';
import { genericVisitLinkSource } from './recordEncounterLinks';
import { recordLabResultLinkSource } from './recordLabResultLinks';
import type { RecordLinkKind, RecordLinkPath } from './recordLinkKinds';
import type { LinkSource, RecordLinkKey } from '../types/encounterLinks';

type SourceBuilder = (
  _path: RecordLinkPath,
  _recordId: number,
  _patientId: number | null | undefined
) => LinkSource;

/** Where each kind's links are read and written, unless the record owns them (below). */
const SOURCES: Partial<Record<RecordLinkKind, SourceBuilder>> = {
  // A treatment's visits are on its own relationship tabs, not here
  visits: (path, id, patientId) =>
    genericVisitLinkSource(path as RecordLinkKey, id, patientId),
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
  // The other side of an injury's or symptom's links
  injuries: (path, id, patientId) =>
    recordSideLinkSource('injuries', path as RecordPath, id, patientId),
  symptoms: (path, id, patientId) =>
    recordSideLinkSource('symptoms', path as RecordPath, id, patientId),
};

/** An injury's or symptom's own links, one builder per kind it has. */
const ownerSources = (owner: OwnerPath) =>
  Object.fromEntries(
    OWNER_LINK_KINDS[owner].map(kind => [
      kind,
      ((_path, id, patientId) =>
        ownerLinkSource(owner, kind, id, patientId)) as SourceBuilder,
    ])
  );

/** Kinds a record reads from its own routes. */
const OWNED_SOURCES: Partial<
  Record<RecordLinkPath, Partial<Record<RecordLinkKind, SourceBuilder>>>
> = {
  injuries: ownerSources('injuries'),
  symptoms: ownerSources('symptoms'),
  'imaging-studies': Object.fromEntries(
    IMAGING_STUDY_LINK_KINDS.map(kind => [
      kind,
      ((_path, id, patientId) =>
        imagingStudyLinkSource(kind, id, patientId)) as SourceBuilder,
    ])
  ),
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
