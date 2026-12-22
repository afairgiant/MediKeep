import {
  IconBandage,
  IconBodyScan,
  IconFlask,
  IconHeartbeat,
  IconPill,
  IconScissors,
  IconStethoscope,
  IconThermometer,
  type TablerIcon,
} from '@tabler/icons-react';

/** Records whose dialogs show linked-record tabs (see RecordLinkTabButtons). */
export type RecordLinkPath =
  | 'conditions'
  | 'medications'
  | 'procedures'
  | 'injuries'
  | 'symptoms'
  | 'treatments'
  | 'imaging-studies'
  | 'lab-results';

/** The kinds of record a record's dialog links to. */
export type RecordLinkKind =
  | 'visits'
  | 'labResults'
  | 'medications'
  | 'conditions'
  | 'procedures'
  | 'treatments'
  | 'injuries'
  | 'symptoms'
  | 'imagingStudies';

/** Which link kinds each record has, in tab order. */
export const RECORD_LINK_KINDS: Record<RecordLinkPath, RecordLinkKind[]> = {
  conditions: [
    'medications',
    'labResults',
    'visits',
    'imagingStudies',
    'injuries',
    'symptoms',
  ],
  medications: ['conditions', 'labResults', 'visits', 'injuries', 'symptoms'],
  procedures: ['visits', 'labResults', 'imagingStudies', 'injuries'],
  injuries: ['conditions', 'medications', 'procedures', 'treatments', 'visits'],
  symptoms: ['conditions', 'medications', 'treatments', 'visits'],
  // A treatment's other links are on its own relationship tabs
  treatments: ['injuries', 'symptoms'],
  'imaging-studies': ['visits', 'procedures', 'conditions', 'labResults'],
  // A lab result's other links are on its own tabs (LabResultLinkTabs)
  'lab-results': ['imagingStudies'],
};

export interface RecordLinkKindConfig {
  icon: TablerIcon;
  /** Translation key of the tab and card title */
  labelKey:
    | 'shared:tabs.visits'
    | 'shared:tabs.labResults'
    | 'shared:categories.medications'
    | 'shared:categories.conditions'
    | 'shared:categories.procedures'
    | 'shared:categories.treatments'
    | 'shared:categories.injuries'
    | 'shared:categories.symptoms'
    | 'shared:categories.imaging_studies';
  /** Shown when the translation is missing */
  defaultLabel?: string;
}

export const RECORD_LINK_KIND_CONFIG: Record<
  RecordLinkKind,
  RecordLinkKindConfig
> = {
  visits: {
    icon: IconStethoscope,
    labelKey: 'shared:tabs.visits',
    defaultLabel: 'Visits',
  },
  labResults: {
    icon: IconFlask,
    labelKey: 'shared:tabs.labResults',
  },
  medications: {
    icon: IconPill,
    labelKey: 'shared:categories.medications',
  },
  conditions: {
    icon: IconStethoscope,
    labelKey: 'shared:categories.conditions',
  },
  procedures: {
    icon: IconScissors,
    labelKey: 'shared:categories.procedures',
  },
  treatments: {
    icon: IconHeartbeat,
    labelKey: 'shared:categories.treatments',
  },
  injuries: {
    icon: IconBandage,
    labelKey: 'shared:categories.injuries',
  },
  symptoms: {
    icon: IconThermometer,
    labelKey: 'shared:categories.symptoms',
  },
  imagingStudies: {
    icon: IconBodyScan,
    labelKey: 'shared:categories.imaging_studies',
  },
};
