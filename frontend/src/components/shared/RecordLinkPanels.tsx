import { Box, Tabs } from '@mantine/core';

import {
  useLinkPanelDescription,
  type LinkPanelRecord,
} from '../../hooks/useLinkPanelDescription';
import type { RecordLinkPath } from '../../constants/recordLinkKinds';
import type { PendingByKind } from '../../utils/pendingRecordLinks';
import RecordLinkCard, {
  type RecordLinkCardKind,
  type RecordLinkCardProps,
} from './RecordLinkCard';
import type { PendingLink } from '../../types/encounterLinks';

type RecordLinkPanelsProps = {
  /** The kinds to render a tab panel for, each panel's value being its kind */
  kinds: RecordLinkCardKind[];
  recordPath: RecordLinkPath;
  /** What the panel's description calls the record */
  record: LinkPanelRecord;
  recordId?: number | null;
  activeTab: string | null;
  patientId?: number | null;
  /** The record form's current values, copied into a record created from a panel */
  parentForm?: object;
  isViewMode?: boolean;
  /** Links chosen in the Add form, by kind */
  pendingLinks?: PendingByKind;
  onPendingChange?: (_kind: RecordLinkCardKind, _next: PendingLink[]) => void;
  navigate?: RecordLinkCardProps['navigate'];
};

/**
 * One tab panel per linked-record kind of a dialog; a panel's card loads only while its
 * tab is open. Render inside <Tabs>, with the tabs from RecordLinkTabButtons.
 */
const RecordLinkPanels = ({
  kinds,
  recordPath,
  record,
  recordId,
  activeTab,
  patientId,
  parentForm,
  isViewMode = false,
  pendingLinks,
  onPendingChange,
  navigate,
}: RecordLinkPanelsProps) => {
  const linkPanelDescription = useLinkPanelDescription();

  return (
    <>
      {kinds.map(kind => (
        <Tabs.Panel key={kind} value={kind}>
          <Box mt="md">
            {activeTab === kind && (
              <RecordLinkCard
                kind={kind}
                recordPath={recordPath}
                recordId={recordId}
                patientId={patientId}
                parentForm={parentForm}
                isViewMode={isViewMode}
                description={
                  isViewMode ? undefined : linkPanelDescription(kind, record)
                }
                pendingLinks={pendingLinks?.[kind]}
                onPendingChange={
                  onPendingChange && (next => onPendingChange(kind, next))
                }
                navigate={navigate}
              />
            )}
          </Box>
        </Tabs.Panel>
      ))}
    </>
  );
};

export default RecordLinkPanels;
