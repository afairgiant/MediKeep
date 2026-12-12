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
  title: string | null;
  notes: string | null;
  report_text: string | null;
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

/** One DICOM header tag; binary values give only binary_length, sequences only items. */
export interface DicomTag {
  tag: string;
  keyword: string;
  name: string;
  vr: string;
  value: string | null;
  binary_length: number | null;
  items: DicomTag[][] | null;
}

/** truncated is set when the server left tags or sequence items out. */
export interface ImagingInstanceTags {
  tags: DicomTag[];
  truncated: boolean;
}

/** The user-editable fields, as the edit form holds them. */
export interface ImagingStudyFormData {
  title: string;
  notes: string;
  report_text: string;
  practitioner_id: string;
  tags: string[];
}

/** A practitioner offered as a link target. */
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

export interface ImagingImportStudyResult {
  study_id: number;
  created: boolean;
  series_added: number;
  instances_added: number;
  patient_mismatch: boolean;
}

/** A file left out of an import; reason is a stable code the frontend translates. */
export interface ImagingImportSkippedFile {
  name: string;
  reason: string;
}

/** skipped is capped by the server; skipped_count counts every skipped file. */
export interface ImagingImportSummary {
  studies: ImagingImportStudyResult[];
  instances_added: number;
  duplicates_skipped: number;
  skipped: ImagingImportSkippedFile[];
  skipped_count: number;
  /** Skips that may have been images: not ignored entries or non-DICOM files. */
  failed_count: number;
}

export type ImagingImportStatus = 'queued' | 'running' | 'completed' | 'failed';

export interface ImagingImportJob {
  job_id: string;
  status: ImagingImportStatus;
  patient_id: number;
  total_files: number;
  processed_files: number;
  summary: ImagingImportSummary | null;
  error: string | null;
}

/** An attachment that looks like a DICOM file or an imaging archive. */
export interface ImagingAttachmentCandidate {
  file_id: number;
  file_name: string;
  file_size: number | null;
  uploaded_at: string;
  entity_type: string;
  /** The export scope of the record's type, such as "procedures". */
  record_type: string;
  record_id: number;
  /** The record's own name; empty when it has none. */
  record_name: string;
  record_date: string | null;
  /** A study was already imported from this file. */
  imported: boolean;
}
