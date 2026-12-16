import { useCallback } from 'react';
import { useSearchParams } from 'react-router-dom';
import { SETTINGS_TABS, type SettingsTab } from '../constants/settingsTabs';
import { useFeatureFlags } from './useFeatureFlags';

const isSettingsTab = (value: string | null): value is SettingsTab =>
  SETTINGS_TABS.includes(value as SettingsTab);

/** Active Settings tab, kept in the `?tab=` query so reloads and links open the same tab. */
export function useSettingsTab(): [SettingsTab, (_tab: SettingsTab) => void] {
  const [searchParams, setSearchParams] = useSearchParams();
  const requested = searchParams.get('tab');
  const { flags, loading } = useFeatureFlags();
  // The MCP tab exists only with the feature on; keep a link to it while that loads
  const available = requested !== 'mcp' || flags.mcp || loading;
  const activeTab: SettingsTab =
    isSettingsTab(requested) && available ? requested : 'general';

  const selectTab = useCallback(
    (tab: SettingsTab) => {
      setSearchParams(
        params => {
          const next = new URLSearchParams(params);
          next.set('tab', tab);
          return next;
        },
        { replace: true }
      );
    },
    [setSearchParams]
  );

  return [activeTab, selectTab];
}
