import {
  endBeforeStartMessage,
  patientNotAvailableMessage,
  requiredMessage,
} from './formCheckMessages';

/** Form state of the Add/Edit Treatment dialog. */
export interface TreatmentFormData {
  treatment_name: string;
  treatment_type: string;
  description: string;
  start_date: string;
  end_date: string;
  status: string;
  dosage: string;
  frequency: string;
  /** Inpatient or outpatient care: the API's `treatment_category`, not `treatment_type` */
  treatment_category: string;
  outcome: string;
  location: string;
  mode: string;
  notes: string;
  condition_id: number | string;
  practitioner_id: number | string;
  tags: string[];
}

export const INITIAL_TREATMENT_FORM_DATA: TreatmentFormData = {
  treatment_name: '',
  treatment_type: '',
  description: '',
  start_date: '',
  end_date: '',
  status: 'planned',
  dosage: '',
  frequency: '',
  treatment_category: '',
  outcome: '',
  location: '',
  mode: 'simple',
  notes: '',
  condition_id: '',
  practitioner_id: '',
  tags: [],
};

/** A saved treatment as the API returns it: unset fields come back as null. */
type SavedTreatment = {
  [K in keyof TreatmentFormData]?: TreatmentFormData[K] | null;
};

/**
 * Form state for editing a saved treatment. Every field `buildTreatmentPayload` sends must be
 * loaded here, or saving the edit would clear what the form never showed.
 */
export const treatmentToFormData = (
  treatment: SavedTreatment
): TreatmentFormData => ({
  treatment_name: treatment.treatment_name || '',
  treatment_type: treatment.treatment_type || '',
  description: treatment.description || '',
  start_date: treatment.start_date || '',
  end_date: treatment.end_date || '',
  status: treatment.status || 'planned',
  dosage: treatment.dosage || '',
  frequency: treatment.frequency || '',
  treatment_category: treatment.treatment_category || '',
  outcome: treatment.outcome || '',
  location: treatment.location || '',
  mode: treatment.mode || 'simple',
  notes: treatment.notes || '',
  condition_id: treatment.condition_id ? String(treatment.condition_id) : '',
  practitioner_id: treatment.practitioner_id
    ? String(treatment.practitioner_id)
    : '',
  tags: treatment.tags || [],
});

/** Error message to show, or null when the form can be submitted. */
export const validateTreatmentForm = (
  form: TreatmentFormData,
  patientId?: number | null
): string | null => {
  if (!form.treatment_name.trim())
    return requiredMessage('shared:fields.treatmentName', 'Treatment Name');
  if (
    form.end_date &&
    form.start_date &&
    new Date(form.end_date) < new Date(form.start_date)
  ) {
    return endBeforeStartMessage();
  }
  if (!patientId) return patientNotAvailableMessage();
  return null;
};

/**
 * Request body for creating or updating a treatment. Fields are listed explicitly so
 * form-only state (such as pending links) is never sent to the API.
 */
export const buildTreatmentPayload = (
  form: TreatmentFormData,
  patientId: number
) => ({
  treatment_name: form.treatment_name,
  treatment_type: form.treatment_type || null,
  description: form.description || null,
  start_date: form.start_date || null,
  end_date: form.end_date || null,
  status: form.status,
  dosage: form.dosage || null,
  frequency: form.frequency || null,
  treatment_category: form.treatment_category || null,
  outcome: form.outcome || null,
  location: form.location || null,
  mode: form.mode || 'simple',
  notes: form.notes || null,
  tags: form.tags || [],
  patient_id: patientId,
  condition_id: form.condition_id || null,
  practitioner_id: form.practitioner_id || null,
});
