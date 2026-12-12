import { useCallback } from 'react';
import { useTranslation } from 'react-i18next';
import { describeUserAgent } from '../utils/describeUserAgent';

/**
 * A function naming the browser and system in a user agent, such as "Firefox on
 * Windows". For an entry an agent made it says so instead: an MCP client is not a
 * browser, whatever user agent it sends.
 */
export function useDeviceName() {
  const { t } = useTranslation('common');
  return useCallback(
    (userAgent: string | null | undefined, agent = false) => {
      if (agent) return t('device.mcpClient');
      const { browser, os } = describeUserAgent(userAgent);
      if (browser && os) return t('device.name', { browser, os });
      return browser || os || t('device.unknown');
    },
    [t]
  );
}
