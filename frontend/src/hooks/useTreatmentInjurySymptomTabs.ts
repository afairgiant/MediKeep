import { useTranslation } from 'react-i18next';

import { RECORD_OWNER_KINDS } from '../constants/injurySymptomLinks';
import { RECORD_LINK_KIND_CONFIG } from '../constants/recordLinkKinds';
import type { LinkTabItem } from '../components/shared/LinkTabMenu';
import type { PendingByKind } from '../utils/pendingRecordLinks';
import { useRecordLinkCounts } from './useRecordLinkCounts';

/**
 * The Injuries and Symptoms entries of a treatment dialog's tab bar, which the dialog
 * lays out itself alongside its own relationship tabs.
 */
export const useTreatmentInjurySymptomTabs = (
  treatmentId: number | null | undefined,
  pendingLinks?: PendingByKind
): LinkTabItem[] => {
  const { t } = useTranslation(['shared']);
  const counts = useRecordLinkCounts('treatments', treatmentId, pendingLinks);

  return RECORD_OWNER_KINDS.treatments.map(kind => {
    const { icon, labelKey } = RECORD_LINK_KIND_CONFIG[kind];
    return {
      key: kind,
      label: t(labelKey),
      icon,
      count: counts[kind]?.count,
      loading: counts[kind]?.loading,
    };
  });
};
