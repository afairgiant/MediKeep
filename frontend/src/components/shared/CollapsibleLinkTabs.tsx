import { Tabs } from '@mantine/core';

import { useTabLabel } from '../../hooks/useTabLabel';
import {
  LinkTabMenu,
  useLinkTabVisibility,
  type LinkTabItem,
  type LinkTabNavigationProps,
} from './LinkTabMenu';

type CollapsibleLinkTabsProps = {
  /** One entry per linked type; `key` is also the tab's value */
  items: LinkTabItem[];
} & LinkTabNavigationProps;

/**
 * Link tab buttons with a count each: "Medications (2)". Render inside <Tabs.List>.
 * Only the types that have links are shown; an editable dialog also gets a "Link" menu
 * to reveal the others.
 */
const CollapsibleLinkTabs = ({
  items,
  isViewMode = false,
  activeTab,
  onSelectTab,
}: CollapsibleLinkTabsProps) => {
  const tabLabel = useTabLabel();
  const { isShown, hidden } = useLinkTabVisibility(items, activeTab);

  return (
    <>
      {items.map(item =>
        isShown(item.key) ? (
          <Tabs.Tab
            key={item.key}
            value={item.key}
            leftSection={<item.icon size={16} />}
          >
            {tabLabel(item.label, item.count)}
          </Tabs.Tab>
        ) : null
      )}
      {!isViewMode && (
        <LinkTabMenu hidden={hidden} onPick={key => onSelectTab?.(key)} />
      )}
    </>
  );
};

export default CollapsibleLinkTabs;
