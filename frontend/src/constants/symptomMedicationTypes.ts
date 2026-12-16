import type { PurposeConfig } from '../types/encounterLinks';

/**
 * How a medication relates to a symptom, shown on both sides of the link. The values
 * are the ones the backend accepts (VALID_RELATIONSHIP_TYPES).
 */
export const SYMPTOM_MEDICATION_TYPES: PurposeConfig = {
  fieldLabelKey: 'shared:linkPurposes.relationshipType',
  options: [
    { value: 'related_to', labelKey: 'shared:linkPurposes.relatedTo' },
    { value: 'side_effect', labelKey: 'shared:linkPurposes.sideEffect' },
    { value: 'helped_by', labelKey: 'shared:linkPurposes.helpedByMedication' },
  ],
  getColor: type => {
    if (type === 'side_effect') return 'red';
    return type === 'helped_by' ? 'green' : 'gray';
  },
};
