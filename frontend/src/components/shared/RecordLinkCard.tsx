import { useMemo } from 'react';
import { useTranslation } from 'react-i18next';

import { ENCOUNTER_LINK_TYPE_BY_KEY } from '../../constants/encounterLinkTypes';
import { LAB_RESULT_LINK_PURPOSES } from '../../constants/labResultLinkPurposes';
import {
  RECORD_LINK_KIND_CONFIG,
  type RecordLinkKind,
  type RecordLinkPath,
} from '../../constants/recordLinkKinds';
import { recordLabResultsHavePurpose } from '../../constants/recordLabResultLinks';
import { recordLinkSource } from '../../constants/recordLinkSources';
import { SYMPTOM_MEDICATION_TYPES } from '../../constants/symptomMedicationTypes';
import { recordLinkCountKey } from '../../hooks/useRecordLinkCounts';
import {
  isInlineCreateType,
  prefillFromParent,
} from '../../utils/inlineCreatePrefill';
import { setLinkCount } from '../../utils/linkCountStore';
import LinkedRecordsSection from './LinkedRecordsSection';
import type { PendingLink, PurposeConfig } from '../../types/encounterLinks';

/** The kinds this card shows (visits have their own card, RecordVisitsCard). */
export type RecordLinkCardKind = Exclude<RecordLinkKind, 'visits'>;

export interface RecordLinkCardProps {
  /** Which kind of record the card links to */
  kind: RecordLinkCardKind;
  /** The record the card belongs to */
  recordPath: RecordLinkPath;
  /** Saved record id; null/undefined while a new record is being created */
  recordId?: number | null;
  patientId?: number | null;
  /** The record form's current values: what a record created from this card starts with */
  parentForm?: object;
  isViewMode?: boolean;
  /** Short line under the card title saying what the panel is for */
  description?: string;
  /** Links chosen in the Add form, saved after the record is created */
  pendingLinks?: PendingLink[];
  onPendingChange?: (_next: PendingLink[]) => void;
  navigate?: (_path: string) => void;
}

/** The purposes this kind of link has on this record's dialog, if it has any. */
const recordLinkPurposes = (
  kind: RecordLinkCardKind,
  recordPath: RecordLinkPath
): PurposeConfig | undefined => {
  if (kind === 'labResults') {
    return recordLabResultsHavePurpose(recordPath as 'medications')
      ? LAB_RESULT_LINK_PURPOSES
      : undefined;
  }
  const symptomMedication =
    (kind === 'medications' && recordPath === 'symptoms') ||
    (kind === 'symptoms' && recordPath === 'medications');
  return symptomMedication ? SYMPTOM_MEDICATION_TYPES : undefined;
};

/**
 * The card of a record's Lab Results, Medications, Conditions, Procedures or Imaging
 * Studies tab: the same card as its Visits tab, including "+ Add <type>" and "+ Link".
 * The link is the same one the other record edits, so it is seen and managed from both
 * sides.
 */
const RecordLinkCard = ({
  kind,
  recordPath,
  recordId,
  patientId,
  parentForm,
  isViewMode = false,
  description,
  pendingLinks,
  onPendingChange,
  navigate,
}: RecordLinkCardProps) => {
  const { t } = useTranslation(['shared']);
  const { icon, labelKey } = RECORD_LINK_KIND_CONFIG[kind];
  const linkType = ENCOUNTER_LINK_TYPE_BY_KEY[kind];
  const purposeConfig = recordLinkPurposes(kind, recordPath);

  const source = useMemo(
    () => recordLinkSource(kind, recordPath, recordId ?? 0, patientId),
    [kind, recordPath, recordId, patientId]
  );

  return (
    <LinkedRecordsSection
      title={t(labelKey)}
      description={description}
      source={source}
      isSaved={Boolean(recordId)}
      entityType={linkType.entityType}
      icon={icon}
      color={linkType.color}
      supportsPurpose={Boolean(purposeConfig)}
      purposeConfig={purposeConfig}
      isViewMode={isViewMode}
      hideWhenEmpty={false}
      navigate={navigate}
      pendingLinks={pendingLinks}
      onPendingChange={onPendingChange}
      onLoaded={count => {
        // Keep the tab's "(n)" current as links are added or removed
        if (recordId)
          setLinkCount(recordLinkCountKey(recordPath, recordId, kind), count);
      }}
      createType={linkType.createType}
      patientId={patientId}
      prefill={
        parentForm && linkType.createType && isInlineCreateType(recordPath)
          ? prefillFromParent(recordPath, linkType.createType, parentForm)
          : undefined
      }
      candidateLabel={linkType.candidateLabel}
    />
  );
};

export default RecordLinkCard;
