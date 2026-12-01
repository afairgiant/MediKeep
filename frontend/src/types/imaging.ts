/** Shapes returned by /api/v1/imaging-studies. */

export interface ImagingStudy {
  id: number;
  patient_id: number;
  study_instance_uid: string;
  study_date: string | null;
  modalities: string[] | null;
  body_part: string | null;
  study_description: string | null;
  accession_number: string | null;
  institution_name: string | null;
  referring_physician: string | null;
  notes: string | null;
  report_text: string | null;
  procedure_id: number | null;
  encounter_id: number | null;
  practitioner_id: number | null;
  series_count: number;
  instance_count: number;
  total_size: number;
  tags: string[] | null;
  created_at: string | null;
  updated_at: string | null;
}

export interface ImagingInstance {
  id: number;
  sop_instance_uid: string;
  instance_number: number | null;
  rows: number | null;
  cols: number | null;
  number_of_frames: number | null;
}

export interface ImagingSeries {
  id: number;
  series_instance_uid: string;
  modality: string | null;
  series_number: number | null;
  series_description: string | null;
  instance_count: number;
  instances: ImagingInstance[];
}

/** The user-editable fields, as the edit form holds them. */
export interface ImagingStudyFormData {
  notes: string;
  report_text: string;
  procedure_id: string;
  encounter_id: string;
  practitioner_id: string;
  tags: string[];
}

/** A procedure, visit or practitioner offered as a link target. */
export interface LinkOption {
  value: string;
  label: string;
}

/** A practitioner as the global practitioner list returns it. */
export interface Practitioner {
  id: number;
  name: string;
  specialty?: string | null;
}
