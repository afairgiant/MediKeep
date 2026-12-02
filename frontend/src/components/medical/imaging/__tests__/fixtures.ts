import type { ImagingStudy } from '../../../../types/imaging';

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
  procedure_id: null,
  encounter_id: null,
  practitioner_id: null,
  series_count: 2,
  instance_count: 120,
  total_size: 2048,
  tags: ['scan'],
  created_at: null,
  updated_at: null,
  ...overrides,
});
