/** Display helpers for imaging studies. */

import type { ImagingStudy, Practitioner } from '../types/imaging';

type TFunc = (_key: string, _fallback: string) => string;

/** A stable empty list for a practitioner list not loaded yet. */
export const NO_PRACTITIONERS: Practitioner[] = [];

/** Matches the backend's ImagingStudyUpdate limits. */
export const IMAGING_TITLE_MAX_LENGTH = 255;
export const IMAGING_NOTES_MAX_LENGTH = 5000;
export const IMAGING_REPORT_MAX_LENGTH = 50000;

/** The server's default IMAGING_MAX_UPLOAD_SIZE; a server set higher also needs this raised. */
export const IMAGING_MAX_UPLOAD_BYTES = 2 * 1024 * 1024 * 1024;
/** Most attachments one run imports; the server refuses longer runs. */
export const IMAGING_MAX_RUN_FILES = 50;

const MODALITY_COLORS: Record<string, string> = {
  CT: 'blue',
  MR: 'violet',
  US: 'teal',
  CR: 'gray',
  DX: 'gray',
  MG: 'pink',
  PT: 'orange',
  NM: 'orange',
  XA: 'red',
  RF: 'red',
};

/** Readable name for a DICOM modality code; unknown codes are shown as-is. */
export const getModalityLabel = (code: string, t: TFunc): string =>
  t(`imaging:modalities.${code}`, code);

/** Readable names for a list of modality codes, comma-separated. */
export const getModalityLabels = (
  codes: string[] | null | undefined,
  t: TFunc
): string => (codes ?? []).map(code => getModalityLabel(code, t)).join(', ');

/** Name plus code when they differ, so two codes sharing a name stay distinct. */
export const getModalityOptionLabel = (code: string, t: TFunc): string => {
  const label = getModalityLabel(code, t);
  return label === code ? code : `${label} (${code})`;
};

export const getModalityColor = (code: string): string =>
  MODALITY_COLORS[code] ?? 'gray';

/** The fields a study's displayed name is built from. */
export type StudyTitleSource = Pick<
  ImagingStudy,
  'title' | 'study_description' | 'modalities'
>;

/** The user's name for the study, else its description, else its modality names, else a generic title. */
export const getStudyTitle = (study: StudyTitleSource, t: TFunc): string =>
  study.title ||
  study.study_description ||
  getModalityLabels(study.modalities, t) ||
  t('imaging:untitled', 'Untitled study');

export const getImagingViewerPath = (studyId: number): string =>
  `/imaging-studies/${studyId}/viewer`;

// Must match IMPORT_FILE_EXTENSIONS on the server
const IMAGING_FILE_EXTENSIONS = ['.dcm', '.dicom', '.zip'];

/** Whether an attachment's name marks a file that can become an imaging study. */
export const isImagingAttachment = (fileName: string): boolean => {
  const name = fileName.toLowerCase();
  return IMAGING_FILE_EXTENSIONS.some(extension => name.endsWith(extension));
};

/** Record types whose attachments, once imported, are linked to the record. */
export const IMAGING_LINKED_RECORD_TYPES = [
  'procedure',
  'visit',
  'encounter',
  'condition',
  'lab-result',
];

/** Standard CT window presets in Hounsfield units. */
export const CT_WINDOW_PRESETS = [
  { id: 'softTissue', label: 'Soft tissue', width: 400, center: 40 },
  { id: 'lung', label: 'Lung', width: 1500, center: -600 },
  { id: 'bone', label: 'Bone', width: 1800, center: 400 },
  { id: 'brain', label: 'Brain', width: 80, center: 40 },
] as const;

/** What a left-drag on the image can do. */
export const POINTER_TOOLS = [
  'windowLevel',
  'length',
  'angle',
  'rectangle',
] as const;

export type PointerTool = (typeof POINTER_TOOLS)[number];

export const isPointerTool = (tool: string): tool is PointerTool =>
  (POINTER_TOOLS as readonly string[]).includes(tool);

export type ViewerTool =
  | PointerTool
  | 'rotate'
  | 'flipHorizontal'
  | 'flipVertical'
  | 'invert'
  | 'play'
  | 'fullscreen'
  | 'tags';

/**
 * Keys that run each viewer tool while the image has focus, as `KeyboardEvent.key`
 * and as named in `aria-keyshortcuts`. Only a `repeatable` tool runs again while its key is held.
 */
export const VIEWER_TOOL_KEYS: Record<
  ViewerTool,
  { key: string; code: string; label: string; repeatable?: boolean }
> = {
  windowLevel: { key: 'w', code: 'KeyW', label: 'W' },
  length: { key: 'l', code: 'KeyL', label: 'L' },
  angle: { key: 'a', code: 'KeyA', label: 'A' },
  rectangle: { key: 'b', code: 'KeyB', label: 'B' },
  rotate: { key: 'r', code: 'KeyR', label: 'R', repeatable: true },
  flipHorizontal: { key: 'h', code: 'KeyH', label: 'H' },
  flipVertical: { key: 'v', code: 'KeyV', label: 'V' },
  invert: { key: 'i', code: 'KeyI', label: 'I' },
  play: { key: ' ', code: 'Space', label: 'Space' },
  fullscreen: { key: 'f', code: 'KeyF', label: 'F' },
  tags: { key: 't', code: 'KeyT', label: 'T' },
};

/** Playback speeds offered, in frames per second. */
export const FRAME_RATES = [5, 10, 15, 24, 30];
export const DEFAULT_FRAME_RATE = 15;

/** Modality filter options for the codes present in the given studies. */
export const getModalityFilterOptions = (
  studies: ImagingStudy[],
  t: TFunc
): { value: string; label: string }[] =>
  [...new Set(studies.flatMap(study => study.modalities ?? []))]
    .sort((a, b) => a.localeCompare(b))
    .map(code => ({ value: code, label: getModalityOptionLabel(code, t) }));
