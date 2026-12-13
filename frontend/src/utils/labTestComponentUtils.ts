/**
 * Shared utilities for lab test component operations.
 * Extracted from TestComponentTemplates for reuse in InlineTestComponentEntry.
 */

import sanitizeHtml from 'sanitize-html';
import { notifications } from '@mantine/notifications';
import {
  LabTestComponentCreate,
  LabTestComponentForStack,
  QualitativeValue,
  TrendDataPoint,
  labTestComponentApi,
} from '../services/api/labTestComponentApi';
import { ComponentCategory, ComponentStatus } from '../constants/labCategories';
import { ResultType } from '../constants/testLibraryTypes';
import logger from '../services/logger';

/**
 * Build the onEditLegacyResult/onDeleteLegacyResult callback for
 * TestComponentTrendsPanel: a legacy trend point (point.is_legacy - #1014,
 * #1025) has no LabTestComponent row of its own, so editing or deleting one
 * routes through the caller's existing "act on a legacy component" handler
 * (e.g. LabResults.jsx's handleEditComponentFromTable /
 * handleDeleteComponentFromTable, which already branch on comp.is_legacy)
 * via a shim object carrying just what those handlers read (is_legacy,
 * lab_result_id). Shared by every place that renders TestComponentTrendsPanel
 * (LabResultsComponentTable, TestComponentCatalog) so they stay in sync.
 *
 * Generic over the handler's return type and passes it through unchanged:
 * handleDeleteComponentFromTable resolves to a success boolean the panel
 * awaits (to know whether to refresh its own trend data), while
 * handleEditComponentFromTable returns nothing and the panel doesn't wait on
 * it either way.
 */
export function makeLegacyResultHandler<T>(
  handler: ((_component: LabTestComponentForStack) => T) | undefined
): ((_point: TrendDataPoint) => T) | undefined {
  if (!handler) return undefined;
  return (point: TrendDataPoint) =>
    handler({
      id: point.id,
      lab_result_id: point.lab_result.id,
      test_name: point.lab_result.test_name,
      is_legacy: true,
    } as LabTestComponentForStack);
}

/**
 * Maximum length for the alternative reference range text.
 * Must match MAX_REF_RANGE_TEXT_LENGTH in app/core/constants.py (#894).
 */
export const MAX_REF_RANGE_TEXT_LENGTH = 500;

/**
 * Maximum length for the text of a textual result.
 * Must match validate_textual_value in app/schemas/lab_test_component.py.
 */
export const MAX_TEXTUAL_VALUE_LENGTH = 5000;

let nextRowId = 1;

/** Shape of a component row used in both TestComponentTemplates and InlineTestComponentEntry. */
export interface ComponentRowData {
  _rowId: number;
  test_name: string;
  canonical_test_name?: string | null;
  abbreviation?: string;
  test_code?: string;
  value: number | '';
  unit: string;
  ref_range_min: number | '';
  ref_range_max: number | '';
  ref_range_text?: string;
  status?: string;
  category?: string;
  display_order?: number;
  notes?: string;
  result_type?: 'quantitative' | 'qualitative' | 'textual';
  qualitative_value?: string;
  textual_value?: string;
}

/** Create an empty component row with default values. */
export function createEmptyRow(
  displayOrder: number,
  resultType: ResultType = 'quantitative'
): ComponentRowData {
  return {
    _rowId: nextRowId++,
    test_name: '',
    abbreviation: '',
    test_code: '',
    value: '',
    unit: '',
    ref_range_min: '',
    ref_range_max: '',
    ref_range_text: '',
    status: '',
    display_order: displayOrder,
    notes: '',
    result_type: resultType,
    qualitative_value: '',
    textual_value: '',
  };
}

/**
 * Fields to apply to a row when its result type is changed, so a value entered
 * under the old type (and the status derived from it) doesn't carry over.
 */
export function getResultTypeSwitchFields(
  resultType: ResultType
): Partial<ComponentRowData> {
  const fields: Partial<ComponentRowData> = {
    result_type: resultType,
    status: '',
    qualitative_value: '',
    textual_value: '',
  };
  if (resultType !== 'quantitative') {
    fields.value = '';
    fields.unit = '';
    fields.ref_range_min = '';
    fields.ref_range_max = '';
    fields.ref_range_text = '';
  }
  return fields;
}

/** True when nothing has been entered in a row, whatever its result type. */
export function isPristineRow(row: ComponentRowData): boolean {
  return (
    row.test_name.trim() === '' &&
    !row.abbreviation &&
    !row.test_code &&
    !row.canonical_test_name &&
    !row.notes &&
    !row.status &&
    row.value === '' &&
    !row.unit &&
    row.ref_range_min === '' &&
    row.ref_range_max === '' &&
    !row.ref_range_text &&
    !row.qualitative_value &&
    !row.textual_value
  );
}

/**
 * Give untouched rows the result type a category defaults to. Rows with any
 * entered data keep their type. Returns the same array when nothing changes.
 */
export function applyDefaultResultTypeToPristineRows(
  rows: ComponentRowData[],
  resultType: ResultType
): ComponentRowData[] {
  const needsChange = (row: ComponentRowData) =>
    isPristineRow(row) && (row.result_type ?? 'quantitative') !== resultType;
  if (!rows.some(needsChange)) return rows;
  return rows.map(row =>
    needsChange(row) ? { ...row, result_type: resultType } : row
  );
}

function isValidNumber(value: unknown): value is number {
  return typeof value === 'number' && !isNaN(value);
}

/** Check whether a component row has a valid filled value (quantitative, qualitative, or textual). */
export function hasFilledValue(component: ComponentRowData): boolean {
  if (component.result_type === 'qualitative') {
    return !!component.qualitative_value;
  }
  if (component.result_type === 'textual') {
    return !!component.textual_value;
  }
  return isValidNumber(component.value);
}

/** Check whether a component row is complete enough to submit (has a test name). */
export function isSubmittableComponent(component: ComponentRowData): boolean {
  return component.test_name.trim() !== '';
}

/** Numeric bounds parsed from a free-text reference range. */
export interface ParsedRefRange {
  min: number | null;
  max: number | null;
  /** True when the lower bound is strict ("> N"), i.e. value === min is out of range. */
  minExclusive: boolean;
  /** True when the upper bound is strict ("< N"), i.e. value === max is out of range. */
  maxExclusive: boolean;
}

/**
 * Parse a free-text reference range into numeric bounds.
 *
 * Uses `match` (not full-string) so trailing units are tolerated
 * (e.g. "4.0-5.6 mg/dL"). Modeled on the backend Epic parser in
 * app/services/lab_parsers/epic_mychart_parser.py, though this parser accepts a
 * few more forms the backend does not ("<=", ">=", "≥", bare ">" and negatives).
 *
 * The operator's strictness is preserved so "<N" (exclusive) and "<=N"
 * (inclusive) classify a value equal to N differently.
 *
 * Supported forms:
 *   "X - Y" / "X-Y"      -> { min: X, max: Y }        (both inclusive)
 *   "< N"                -> { max: N, maxExclusive }
 *   "<= N" / "≤ N"       -> { max: N }                (inclusive)
 *   "> N"                -> { min: N, minExclusive }
 *   ">= N" / "≥ N"       -> { min: N }                (inclusive)
 *   anything else        -> { min: null, max: null }
 */
export function parseRefRangeText(
  text: string | undefined | null
): ParsedRefRange {
  const empty: ParsedRefRange = {
    min: null,
    max: null,
    minExclusive: false,
    maxExclusive: false,
  };
  if (!text) return empty;

  const trimmed = text.trim();

  // Range "X - Y": require a separating hyphen that is not the leading sign.
  const rangeMatch = trimmed.match(
    /^(-?\d+(?:\.\d+)?)\s*-\s*(-?\d+(?:\.\d+)?)/
  );
  if (rangeMatch) {
    return {
      ...empty,
      min: parseFloat(rangeMatch[1]),
      max: parseFloat(rangeMatch[2]),
    };
  }

  // Upper bound only: "< N", "<= N", "≤ N" ("<" is exclusive of N).
  const ltMatch = trimmed.match(/^(<=?|≤)\s*(-?\d+(?:\.\d+)?)/);
  if (ltMatch) {
    return {
      ...empty,
      max: parseFloat(ltMatch[2]),
      maxExclusive: ltMatch[1] === '<',
    };
  }

  // Lower bound only: "> N", ">= N", "≥ N" (">" is exclusive of N).
  const gtMatch = trimmed.match(/^(>=?|≥)\s*(-?\d+(?:\.\d+)?)/);
  if (gtMatch) {
    return {
      ...empty,
      min: parseFloat(gtMatch[2]),
      minExclusive: gtMatch[1] === '>',
    };
  }

  return empty;
}

/**
 * Auto-calculate status based on value and reference range.
 * Returns 'normal', 'high', 'low', or undefined.
 *
 * Numeric refMin/refMax take priority. When neither is a valid number, the
 * optional free-text reference range (e.g. "70-100", "<200") is parsed and used
 * as a fallback, so a range typed only in the Ref Text field still drives status.
 */
export function calculateStatus(
  value: number | '' | null | undefined,
  refMin: number | '' | null | undefined,
  refMax: number | '' | null | undefined,
  refText?: string | null
): ComponentStatus | undefined {
  if (!isValidNumber(value)) return undefined;

  let min: number | null = isValidNumber(refMin) ? refMin : null;
  let max: number | null = isValidNumber(refMax) ? refMax : null;
  // Numeric bounds from the Min/Max inputs are treated as inclusive.
  let minExclusive = false;
  let maxExclusive = false;

  if (min === null && max === null) {
    const parsed = parseRefRangeText(refText);
    min = parsed.min;
    max = parsed.max;
    minExclusive = parsed.minExclusive;
    maxExclusive = parsed.maxExclusive;
  }

  if (min === null && max === null) return undefined;

  if (min !== null && (minExclusive ? value <= min : value < min)) return 'low';
  if (max !== null && (maxExclusive ? value >= max : value > max)) return 'high';
  return 'normal';
}

/** Minimal shape of a trend data point needed to pick a previous reference range. */
export interface ReferenceRangeSource {
  unit?: string | null;
  ref_range_min?: number | null;
  ref_range_max?: number | null;
  ref_range_text?: string | null;
  recorded_date?: string | null;
  created_at?: string | null;
  lab_result?: { completed_date?: string | null } | null;
}

export interface PreviousReferenceRange {
  ref_range_min: number | '';
  ref_range_max: number | '';
  ref_range_text: string;
}

/** Trim and lower-case a unit so comparisons ignore whitespace and case. */
export function normalizeUnit(unit?: string | null): string {
  return (unit || '').trim().toLowerCase();
}

function pointTimestamp(point: ReferenceRangeSource): number {
  const raw =
    point.lab_result?.completed_date ||
    point.recorded_date ||
    point.created_at ||
    '';
  const time = Date.parse(raw);
  return isNaN(time) ? -Infinity : time;
}

/**
 * Pick the reference range from the most recent previous result that has one.
 * Points recorded in a different unit are skipped because a range in another
 * unit would be wrong for the new result. A blank unit only matches points
 * that also have no unit. Returns null when nothing usable exists.
 */
export function pickPreviousReferenceRange(
  points: ReferenceRangeSource[],
  unit?: string | null
): PreviousReferenceRange | null {
  const wantedUnit = normalizeUnit(unit);
  const sorted = [...points].sort(
    (a, b) => pointTimestamp(b) - pointTimestamp(a)
  );

  for (const point of sorted) {
    if (normalizeUnit(point.unit) !== wantedUnit) continue;

    const min = isValidNumber(point.ref_range_min) ? point.ref_range_min : '';
    const max = isValidNumber(point.ref_range_max) ? point.ref_range_max : '';
    const text = (point.ref_range_text || '').trim();
    if (min === '' && max === '' && !text) continue;

    return { ref_range_min: min, ref_range_max: max, ref_range_text: text };
  }
  return null;
}

/** Capitalize first letter of a status string for display. */
export function capitalizeStatus(status: string | undefined): string {
  if (!status) return '';
  return status.charAt(0).toUpperCase() + status.slice(1);
}

/** Map status to a color for the read-only status input. */
export function getStatusInputColor(status: string | undefined): string {
  if (!status) return '#868e96';
  switch (status) {
    case 'high':
    case 'critical':
      return '#fa5252';
    case 'low':
      return '#fd7e14';
    case 'abnormal':
      return '#fd7e14';
    case 'normal':
      return '#51cf66';
    default:
      return '#868e96';
  }
}

/** Sanitize a string input to prevent XSS using sanitize-html. */
function sanitizeInput(input: string | undefined): string | null {
  if (!input) return null;
  const sanitized = sanitizeHtml(input, {
    allowedTags: [],
    allowedAttributes: {},
  }).trim();
  return sanitized || null;
}

/** Sanitize a ComponentRowData and convert it to a LabTestComponentCreate for the API. */
export function sanitizeComponentForApi(
  component: ComponentRowData,
  labResultId: number
): LabTestComponentCreate {
  const rt = component.result_type || 'quantitative';
  const isQualitative = rt === 'qualitative';
  const isTextual = rt === 'textual';
  const isNumeric = !isQualitative && !isTextual;
  return {
    lab_result_id: labResultId,
    test_name: sanitizeInput(component.test_name) || '',
    canonical_test_name: sanitizeInput(component.canonical_test_name ?? undefined) || null,
    abbreviation: sanitizeInput(component.abbreviation),
    test_code: sanitizeInput(component.test_code),
    value: isNumeric
      ? isValidNumber(component.value)
        ? component.value
        : null
      : null,
    unit: isNumeric ? sanitizeInput(component.unit) || '' : null,
    ref_range_min: isNumeric
      ? component.ref_range_min === ''
        ? null
        : (component.ref_range_min as number)
      : null,
    ref_range_max: isNumeric
      ? component.ref_range_max === ''
        ? null
        : (component.ref_range_max as number)
      : null,
    ref_range_text: isNumeric ? sanitizeInput(component.ref_range_text) : null,
    status: (component.status as ComponentStatus | null) || null,
    category: (component.category as ComponentCategory | null) || null,
    display_order: component.display_order ?? null,
    notes: sanitizeInput(component.notes),
    result_type: rt,
    qualitative_value: isQualitative
      ? (component.qualitative_value as QualitativeValue) || null
      : null,
    textual_value: isTextual ? sanitizeInput(component.textual_value) : null,
  };
}

/**
 * Bulk-create staged component rows against a lab result that already exists,
 * logging and notifying on partial/total failure. Shared by every "create a lab
 * result, then attach its pending test components" flow (advanced create form,
 * simple-mode panel dialog) so they don't each reimplement the same error handling.
 */
export async function submitPendingTestComponents(
  labResultId: number,
  pendingComponents: ComponentRowData[],
  patientId: number | null | undefined,
  source: string,
  t: (_key: string, _fallback: string) => string
): Promise<void> {
  if (pendingComponents.length === 0) return;

  const apiComponents = pendingComponents.map(row =>
    sanitizeComponentForApi(row, labResultId)
  );

  try {
    const bulkResult = await labTestComponentApi.createBulkForLabResult(
      labResultId,
      apiComponents,
      patientId
    );

    if (bulkResult.errors?.length > 0) {
      logger.error('test_component_partial_save_failure', {
        message: 'Some test components failed to save',
        labResultId,
        errors: bulkResult.errors,
        component: source,
      });
      notifications.show({
        title: t(
          'medical:labResults.addPanel.componentPartialSaveTitle',
          'Some components not saved'
        ),
        message: t(
          'medical:labResults.addPanel.componentPartialSaveMessage',
          'The panel was created but some test components failed to save. Edit the panel to review.'
        ),
        color: 'yellow',
        autoClose: 8000,
      });
    }
  } catch (err: unknown) {
    logger.error('test_component_bulk_save_failure', {
      message: 'Bulk component creation failed after lab result was created',
      labResultId,
      error: err instanceof Error ? err.message : String(err),
      component: source,
    });
    notifications.show({
      title: t(
        'medical:labResults.addPanel.componentSaveFailedTitle',
        'Test components not saved'
      ),
      message: t(
        'medical:labResults.addPanel.componentSaveFailedMessage',
        'The panel was created but test components could not be saved. Edit the panel to add them.'
      ),
      color: 'red',
      autoClose: 8000,
    });
  }
}
