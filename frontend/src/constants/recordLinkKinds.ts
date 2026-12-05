import {
  IconBodyScan,
  IconFlask,
  IconPill,
  IconScissors,
  IconStethoscope,
  type TablerIcon,
} from '@tabler/icons-react';

/** Records whose dialogs show linked-record tabs (see RecordLinkTabButtons). */
export type RecordLinkPath =
  | 'conditions'
  | 'medications'
  | 'procedures'
  | 'injuries'
  | 'symptoms'
  | 'imaging-studies';

/** The kinds of record a record's dialog links to. */
export type RecordLinkKind =
  | 'visits'
  | 'labResults'
  | 'medications'
  | 'conditions'
  | 'procedures'
  | 'imagingStudies';

/** Which link kinds each record has, in tab order. */
export const RECORD_LINK_KINDS: Record<RecordLinkPath, RecordLinkKind[]> = {
  conditions: ['medications', 'labResults', 'visits', 'imagingStudies'],
  medications: ['conditions', 'labResults', 'visits'],
  procedures: ['visits', 'labResults', 'imagingStudies'],
  injuries: ['visits'],
  symptoms: ['visits'],
  'imaging-studies': ['visits', 'procedures', 'conditions'],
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
  imagingStudies: {
    icon: IconBodyScan,
    labelKey: 'shared:categories.imaging_studies',
  },
};
