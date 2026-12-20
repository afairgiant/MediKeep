import { useMemo } from 'react';
import { useTranslation } from 'react-i18next';
import { Box, Tabs } from '@mantine/core';

import {
  ENCOUNTER_LINK_TYPES,
  visitLinkSource,
} from '../../../constants/encounterLinkTypes';
import { apiService } from '../../../services/api';
import {
  linkCountKey,
  setLinkCount,
  useLinkCounts,
  useLoadLinkCounts,
  type LinkCountState,
} from '../../../utils/linkCountStore';
import { useLinkPanelDescription } from '../../../hooks/useLinkPanelDescription';
import { prefillFromParent } from '../../../utils/inlineCreatePrefill';
import { useTabLabel } from '../../../hooks/useTabLabel';
import LinkedRecordsSection from '../../shared/LinkedRecordsSection';
import {
  LinkTabMenu,
  useLinkTabVisibility,
  type LinkTabNavigationProps,
} from '../../shared/LinkTabMenu';
import type {
  EncounterLinkTypeConfig,
  PendingLink,
  PendingLinks,
} from '../../../types/encounterLinks';

/** Tab value for a linked type, e.g. "link-procedures". */
export const linkTabValue = (config: EncounterLinkTypeConfig) =>
  `link-${config.key}`;

interface VisitLinkPanelsProps {
  /** The tab that is currently open; a panel loads its data only while active */
  activeTab: string;
  /** Saved visit id; null/undefined while a new visit is being created */
  visitId?: number | null;
  patientId?: number | null;
  /** The visit form's current values: the practitioner and date a new linked record starts with */
  visitForm?: object;
  isViewMode?: boolean;
  /** Links chosen in the Add form, saved after the visit is created */
  pendingLinks?: PendingLinks;
  onPendingChange?: (_next: PendingLinks) => void;
  navigate?: (_path: string) => void;
}

const visitCountKey = (
  visitId: number | null | undefined,
  config: EncounterLinkTypeConfig
) => linkCountKey('visit', visitId, config.key);

type LinkTabButtonsProps = {
  /** Saved visit id; null/undefined while a new visit is being created */
  visitId?: number | null;
  /** Links chosen in the Add form: their number is the count until the visit is saved */
  pendingLinks?: PendingLinks;
} & LinkTabNavigationProps;

const LinkTabButton = ({
  config,
  count,
}: {
  config: EncounterLinkTypeConfig;
  count: number | undefined;
}) => {
  const { t } = useTranslation(['shared']);
  const tabLabel = useTabLabel();
  return (
    <Tabs.Tab
      value={linkTabValue(config)}
      leftSection={<config.icon size={16} />}
    >
      {tabLabel(t(`shared:categories.${config.categoryKey}`), count)}
    </Tabs.Tab>
  );
};

/**
 * A tab button per linked record type, with its count: "Procedures (3)".
 * Types without links stay out of the tab bar to keep it short. When editing or adding a
 * visit, a "Link" menu reveals the others; a type opened from it stays while it is open,
 * and once the user leaves it with no links it goes back into the menu. Render inside
 * <Tabs.List>. For a saved visit the counts are loaded up front (the panels only load when
 * their tab is opened) and the panels keep them current.
 */
export const VisitLinkTabButtons = ({
  visitId,
  pendingLinks,
  isViewMode = false,
  activeTab,
  onSelectTab,
}: LinkTabButtonsProps) => {
  const { t } = useTranslation(['common', 'shared']);

  useLoadLinkCounts(
    ENCOUNTER_LINK_TYPES.map(config => ({
      key: visitCountKey(visitId, config),
      load: async signal => {
        const rows: unknown = await apiService.getEncounterLinks(
          visitId,
          config.apiPath,
          signal
        );
        return Array.isArray(rows) ? rows.length : 0;
      },
    })),
    Boolean(visitId)
  );

  const storedCounts = useLinkCounts(
    ENCOUNTER_LINK_TYPES.map(config => visitCountKey(visitId, config)),
    Boolean(visitId)
  );
  const counts: LinkCountState[] = ENCOUNTER_LINK_TYPES.map((config, index) =>
    visitId
      ? storedCounts[index]
      : { count: pendingLinks?.[config.key]?.length ?? 0, loading: false }
  );

  const { isShown, hidden } = useLinkTabVisibility(
    ENCOUNTER_LINK_TYPES.map((config, index) => ({
      key: config.key,
      label: t(`shared:categories.${config.categoryKey}`),
      icon: config.icon,
      count: counts[index].count,
      loading: counts[index].loading,
      tabValue: linkTabValue(config),
    })),
    activeTab
  );

  return (
    <>
      {ENCOUNTER_LINK_TYPES.map((config, index) =>
        isShown(config.key) ? (
          <LinkTabButton
            key={config.key}
            config={config}
            count={counts[index].count}
          />
        ) : null
      )}
      {!isViewMode && (
        <LinkTabMenu
          hidden={hidden}
          onPick={key => {
            const config = ENCOUNTER_LINK_TYPES.find(c => c.key === key);
            if (config) onSelectTab?.(linkTabValue(config));
          }}
        />
      )}
    </>
  );
};

const LinkTypePanel = ({
  config,
  visitId,
  patientId,
  visitForm,
  isViewMode = false,
  pendingLinks,
  onPendingChange,
  navigate,
}: Omit<VisitLinkPanelsProps, 'activeTab'> & {
  config: EncounterLinkTypeConfig;
}) => {
  const { t } = useTranslation(['common', 'shared']);
  const linkPanelDescription = useLinkPanelDescription();

  const source = useMemo(
    () => visitLinkSource(config, visitId ?? 0, patientId),
    [config, visitId, patientId]
  );

  const handlePending = (next: PendingLink[]) =>
    onPendingChange?.({ ...pendingLinks, [config.key]: next });

  return (
    <>
      <LinkedRecordsSection
        title={t(`shared:categories.${config.categoryKey}`)}
        description={
          isViewMode ? undefined : linkPanelDescription(config.key, 'visit')
        }
        source={source}
        isSaved={Boolean(visitId)}
        entityType={config.entityType}
        icon={config.icon}
        color={config.color}
        supportsPurpose={config.supportsPurpose}
        isViewMode={isViewMode}
        hideWhenEmpty={false}
        navigate={navigate}
        pendingLinks={pendingLinks?.[config.key]}
        onPendingChange={handlePending}
        createType={config.createType}
        patientId={patientId}
        prefill={
          config.createType && visitForm
            ? prefillFromParent('visits', config.createType, visitForm)
            : undefined
        }
        candidateLabel={config.candidateLabel}
        onLoaded={count => {
          // Keep the tab's "(n)" current as links are added or removed
          if (visitId) setLinkCount(visitCountKey(visitId, config), count);
        }}
      />
    </>
  );
};

/**
 * One panel per linked record type. Render inside <Tabs>.
 * - Saved visit, edit mode: links are created/edited/removed immediately.
 * - Saved visit, view mode: read-only.
 * - New visit: links are held as pending and saved after the visit is created.
 * A panel mounts its content only while its tab is open, so record lists are
 * fetched on demand.
 */
export const VisitLinkTabPanels = ({
  activeTab,
  ...rest
}: VisitLinkPanelsProps) => (
  <>
    {ENCOUNTER_LINK_TYPES.map(config => (
      <Tabs.Panel key={config.key} value={linkTabValue(config)}>
        <Box mt="md">
          {activeTab === linkTabValue(config) && (
            <LinkTypePanel config={config} {...rest} />
          )}
        </Box>
      </Tabs.Panel>
    ))}
  </>
);
