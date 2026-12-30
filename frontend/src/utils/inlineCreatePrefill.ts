import type {
  InlineCreatePrefill,
  InlineCreateType,
} from '../contexts/InlineCreateContext';

/**
 * What a new record created from another record's link tab starts with: the parent's
 * practitioner and tags, its date for pairs that are the same event, and, between a visit
 * and a treatment, the visit's treatment plan and the treatment's description. A copy made when
 * "Add" is clicked, not a live link. A date is not copied where the two records often
 * differ (a condition's onset is rarely the visit's date), because a copied required date
 * can be saved without anyone noticing it is wrong.
 */

/** Every create type; a Record so adding a type to the union fails to compile until listed. */
const CREATE_TYPES: Record<InlineCreateType, true> = {
  procedures: true,
  injuries: true,
  symptoms: true,
  conditions: true,
  medications: true,
  treatments: true,
  labResults: true,
  equipment: true,
  visits: true,
};

/** Whether a record type string (a card's `recordPath`, say) is a type values are copied from. */
export const isInlineCreateType = (value: string): value is InlineCreateType =>
  Object.prototype.hasOwnProperty.call(CREATE_TYPES, value);

/** Types whose form has no practitioner. */
const WITHOUT_PRACTITIONER: ReadonlySet<InlineCreateType> = new Set([
  'symptoms',
]);

/** Form field of the date a same-event pair shares. */
const EVENT_DATE_FIELD: Partial<Record<InlineCreateType, string>> = {
  visits: 'date',
  procedures: 'procedure_date',
  labResults: 'ordered_date',
};

/** "<parent>><child>" pairs whose dates mean the same event. */
const SAME_EVENT_DATE_PAIRS: ReadonlySet<string> = new Set([
  'visits>procedures',
  'procedures>visits',
  'visits>labResults',
  'labResults>visits',
]);

/** The text a visit and a treatment share: the visit's treatment plan, the treatment's description. */
const PLAN_TEXT_FIELD: Partial<Record<InlineCreateType, string>> = {
  visits: 'treatment_plan',
  treatments: 'description',
};

const PLAN_TEXT_PAIRS: ReadonlySet<string> = new Set([
  'visits>treatments',
  'treatments>visits',
]);

const PRACTITIONER_FIELD = 'practitioner_id';
/** Every record form has tags. */
const TAGS_FIELD = 'tags';

const hasPractitioner = (type: InlineCreateType) =>
  !WITHOUT_PRACTITIONER.has(type);

/**
 * The values to copy from a parent's current form data (read when "Add" is clicked, so
 * unsaved edits count) into a new `child` record. Blank values are left out.
 */
export const prefillFromParent = (
  parent: InlineCreateType,
  child: InlineCreateType,
  parentForm: object
): InlineCreatePrefill => {
  const values = parentForm as Record<string, unknown>;
  const prefill: InlineCreatePrefill = {};

  const practitioner = values[PRACTITIONER_FIELD];
  if (
    hasPractitioner(parent) &&
    hasPractitioner(child) &&
    practitioner !== null &&
    practitioner !== undefined &&
    practitioner !== ''
  ) {
    prefill.practitionerId = String(practitioner);
  }

  const dateField = EVENT_DATE_FIELD[parent];
  if (dateField && SAME_EVENT_DATE_PAIRS.has(`${parent}>${child}`)) {
    const date = values[dateField];
    if (typeof date === 'string' && date) prefill.date = date;
  }

  const tags = values[TAGS_FIELD];
  if (Array.isArray(tags)) {
    const copied = tags.filter(tag => typeof tag === 'string' && tag);
    if (copied.length > 0) prefill.tags = copied;
  }

  const planField = PLAN_TEXT_FIELD[parent];
  if (planField && PLAN_TEXT_PAIRS.has(`${parent}>${child}`)) {
    const text = values[planField];
    if (typeof text === 'string' && text.trim()) prefill.planText = text;
  }

  return prefill;
};

/**
 * The child's initial form data with the copied values set. Only a field the child's form
 * has is set, and nothing is touched when there is nothing to copy.
 */
export const applyPrefill = <T extends object>(
  child: InlineCreateType,
  initialData: T,
  prefill?: InlineCreatePrefill
): T => {
  if (!prefill) return initialData;
  const next = { ...initialData } as Record<string, unknown>;

  if (prefill.practitionerId && hasPractitioner(child)) {
    next[PRACTITIONER_FIELD] = prefill.practitionerId;
  }
  const dateField = EVENT_DATE_FIELD[child];
  if (prefill.date && dateField) next[dateField] = prefill.date;
  const planField = PLAN_TEXT_FIELD[child];
  if (prefill.planText && planField) next[planField] = prefill.planText;
  // A copy: the new form must not share the parent's array
  if (prefill.tags?.length) next[TAGS_FIELD] = [...prefill.tags];

  return next as T;
};
