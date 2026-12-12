export const SETTINGS_TABS = [
  'general',
  'documents',
  'notifications',
  // Only shown while the MCP preview feature is on
  'mcp',
  'about',
] as const;

export type SettingsTab = (typeof SETTINGS_TABS)[number];

/** Path that opens the Settings page on the given tab. */
export const settingsTabPath = (tab: SettingsTab): string =>
  `/settings?tab=${tab}`;
