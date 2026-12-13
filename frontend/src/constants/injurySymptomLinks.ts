/**
 * Link sources for the links injuries and symptoms have with other records. The injury
 * or symptom owns each link: both sides read their own list, and both write through the
 * owner's routes, which address a link by the other record's id rather than the link's.
 */
import { apiService } from '../services/api';
import { symptomApi } from '../services/api/symptomApi';
import { ENCOUNTER_LINK_TYPE_BY_KEY } from './encounterLinkTypes';
import type { LinkRow, LinkSource, LinkUpdate } from '../types/encounterLinks';
import { asList, asString, type Raw } from '../utils/rawValues';

export type OwnerPath = 'injuries' | 'symptoms';
export type RecordPath =
  | 'conditions'
  | 'medications'
  | 'procedures'
  | 'treatments';

/** The kinds of record each owner links to, besides visits. */
export const OWNER_LINK_KINDS: Record<OwnerPath, RecordPath[]> = {
  injuries: ['conditions', 'medications', 'procedures', 'treatments'],
  symptoms: ['conditions', 'medications', 'treatments'],
};

/** The other side: what each record can be linked to. A procedure has no symptoms. */
export const RECORD_OWNER_KINDS: Record<RecordPath, OwnerPath[]> = {
  conditions: ['injuries', 'symptoms'],
  medications: ['injuries', 'symptoms'],
  procedures: ['injuries'],
  treatments: ['injuries', 'symptoms'],
};

/** A listed record's key in a link row (its id is `<key>_id`) and its name field. */
const LISTED: Record<
  OwnerPath | RecordPath,
  { key: string; nameField: string; dateField?: string }
> = {
  conditions: { key: 'condition', nameField: 'diagnosis' },
  medications: { key: 'medication', nameField: 'medication_name' },
  procedures: { key: 'procedure', nameField: 'procedure_name' },
  treatments: { key: 'treatment', nameField: 'treatment_name' },
  injuries: {
    key: 'injury',
    nameField: 'injury_name',
    dateField: 'date_of_injury',
  },
  symptoms: {
    key: 'symptom',
    nameField: 'symptom_name',
    dateField: 'first_occurrence_date',
  },
};

/** Row from either side's list; `listed` is the kind of record the row names. */
export const injurySymptomLinkRow = (
  listed: OwnerPath | RecordPath,
  raw: Raw
): LinkRow => {
  const { key, nameField, dateField } = LISTED[listed];
  const record = (raw[key] ?? {}) as Raw;
  const targetId = raw[`${key}_id`] as number;
  return {
    id: raw.id as number,
    targetId,
    name: asString(record[nameField]) ?? `#${targetId}`,
    date: dateField ? asString(record[dateField]) : null,
    status: asString(record.status),
    relevanceNote: asString(raw.relevance_note),
    // Only a symptom's medication links have a type
    purpose: asString(raw.relationship_type),
  };
};

/** One link, named from the owner's side. */
interface Ends {
  owner: OwnerPath;
  ownerId: number;
  kind: RecordPath;
  recordId: number;
}

const createLink = (
  { owner, ownerId, kind, recordId }: Ends,
  note: string | null,
  type: string | null
) => {
  const data = {
    [`${LISTED[kind].key}_id`]: recordId,
    relevance_note: note,
  };
  if (owner === 'injuries') {
    return apiService.createInjuryLink(ownerId, kind, data);
  }
  return symptomApi.createLink(ownerId, kind, {
    ...data,
    symptom_id: ownerId,
    ...(kind === 'medications' && {
      relationship_type: type ?? 'related_to',
    }),
  });
};

const updateLink = (
  { owner, ownerId, kind, recordId }: Ends,
  updates: LinkUpdate
) => {
  const data = { relevance_note: updates.relevance_note ?? null };
  if (owner === 'injuries') {
    return apiService.updateInjuryLink(ownerId, kind, recordId, data);
  }
  return symptomApi.updateLink(ownerId, kind, recordId, {
    ...data,
    // A link always has a type, so clearing it puts the plain one back
    ...(kind === 'medications' && {
      relationship_type: updates.purpose ?? 'related_to',
    }),
  });
};

const removeLink = ({ owner, ownerId, kind, recordId }: Ends) =>
  owner === 'injuries'
    ? apiService.deleteInjuryLink(ownerId, kind, recordId)
    : symptomApi.deleteLink(ownerId, kind, recordId);

/** A source over the link rows of one record; `ends` completes it for another id. */
const linkSource = (
  listed: OwnerPath | RecordPath,
  patientId: number | null | undefined,
  load: (_signal?: AbortSignal) => Promise<unknown>,
  ends: (_listedId: number) => Ends
): LinkSource => ({
  loadRows: async signal =>
    asList(await load(signal)).map(raw => injurySymptomLinkRow(listed, raw)),
  fetchCandidates: signal =>
    patientId
      ? ENCOUNTER_LINK_TYPE_BY_KEY[listed].fetchCandidates(patientId, signal)
      : Promise.resolve([]),
  // The routes take one record at a time
  createLinks: async (ids, note, type) => {
    for (const id of ids) {
      await createLink(ends(id), note, type);
    }
  },
  updateLink: async (row, updates) => {
    await updateLink(ends(row.targetId), updates);
  },
  removeLink: async row => {
    await removeLink(ends(row.targetId));
  },
});

/** The source behind one of an injury's or symptom's own cards. */
export const ownerLinkSource = (
  owner: OwnerPath,
  kind: RecordPath,
  ownerId: number,
  patientId: number | null | undefined
): LinkSource =>
  linkSource(
    kind,
    patientId,
    signal =>
      owner === 'injuries'
        ? apiService.getInjuryLinks(ownerId, kind, signal)
        : symptomApi.getLinks(ownerId, kind, signal),
    recordId => ({ owner, ownerId, kind, recordId })
  );

/** The source behind the Injuries or Symptoms card of another record. */
export const recordSideLinkSource = (
  owner: OwnerPath,
  kind: RecordPath,
  recordId: number,
  patientId: number | null | undefined
): LinkSource =>
  linkSource(
    owner,
    patientId,
    signal => apiService.getRecordLinks(kind, recordId, owner, signal),
    ownerId => ({ owner, ownerId, kind, recordId })
  );
