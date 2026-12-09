import type {
  ImagingImportStudyResult,
  ImagingStudy,
} from '../../../../types/imaging';

export const makeStudy = (
  overrides: Partial<ImagingStudy> = {}
): ImagingStudy => ({
  id: 4,
  patient_id: 1,
  study_instance_uid: '1.2.840.1',
  study_date: '2026-03-04',
  modalities: ['CT', 'SR'],
  body_part: 'CHEST',
  study_description: 'CT Chest with contrast',
  accession_number: 'ACC-77',
  institution_name: 'City Hospital',
  referring_physician: 'Dr. Grey',
  title: null,
  notes: 'Follow-up in six months',
  report_text: 'No acute findings.',
  practitioner_id: null,
  series_count: 2,
  instance_count: 120,
  total_size: 2048,
  tags: ['scan'],
  created_at: null,
  updated_at: null,
  ...overrides,
});

export const studyResult = (
  studyId: number,
  overrides: Partial<ImagingImportStudyResult> = {}
): ImagingImportStudyResult => ({
  study_id: studyId,
  created: true,
  series_added: 1,
  instances_added: 10,
  patient_mismatch: false,
  ...overrides,
});

/** A promise the test settles by hand. */
export const deferred = <T = unknown>() => {
  let resolve: (_value: T) => void = () => {};
  const promise = new Promise<T>(settle => {
    resolve = settle;
  });
  return { promise, resolve };
};
