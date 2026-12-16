import { useTranslation } from 'react-i18next';
import { Group, SegmentedControl, Stack, Text, Title } from '@mantine/core';
import type {
  McpCatalogEntry,
  McpLevel,
  McpScopes,
} from '../../../services/api/mcpApi';
import {
  CATEGORY_GROUPS,
  categoryLabelKey,
  groupOf,
  levelOf,
  maxLevel,
  rank,
} from './mcpAccess';

// These never go above read, whatever the server comes to offer elsewhere
const READ_ONLY = new Set(['patient', 'documents', 'directory']);

interface McpAccessRowsProps {
  catalog: McpCatalogEntry[];
  value: McpScopes;
  onChange: (_category: string, _level: McpLevel) => void;
  /** Show only record types it grants, and never offer more than it does. */
  ceiling?: McpScopes;
  /** Levels above this cannot be chosen (access can only be narrowed). */
  narrowFrom?: McpScopes;
  /** Record types fixed at their current level, with the reason. */
  locked?: Record<string, string>;
  disabled?: boolean;
}

/** One row per record type, grouped, each with a control built from the catalog. */
const McpAccessRows = ({
  catalog,
  value,
  onChange,
  ceiling,
  narrowFrom,
  locked = {},
  disabled = false,
}: McpAccessRowsProps) => {
  const { t } = useTranslation(['settings', 'shared']);
  const entries = ceiling
    ? catalog.filter(entry => levelOf(ceiling, entry.category) !== 'none')
    : catalog;

  return (
    <Stack gap="md">
      {CATEGORY_GROUPS.map(group => {
        const rows = entries.filter(entry => groupOf(entry.category) === group);
        if (rows.length === 0) return null;
        return (
          <Stack gap="xs" key={group}>
            <Title order={5}>{t(`settings:mcp.groups.${group}`)}</Title>
            {rows.map(entry => {
              const { category } = entry;
              const label = t(categoryLabelKey(category), {
                defaultValue: category,
              });
              const highest = ceiling
                ? levelOf(ceiling, category)
                : maxLevel(entry);
              const levels = entry.levels.filter(
                level => rank(level) <= rank(highest)
              );
              const available = levels.length > 1;
              const note = locked[category]
                ? locked[category]
                : available && READ_ONLY.has(category)
                  ? t('settings:mcp.matrix.readOnly')
                  : null;
              return (
                <Group
                  key={category}
                  justify="space-between"
                  gap="sm"
                  data-testid={`mcp-row-${category}`}
                >
                  <div>
                    <Text size="sm">{label}</Text>
                    {note && (
                      <Text size="xs" c="dimmed">
                        {note}
                      </Text>
                    )}
                  </div>
                  {available ? (
                    <SegmentedControl
                      size="xs"
                      aria-label={label}
                      value={levelOf(value, category)}
                      onChange={level => onChange(category, level as McpLevel)}
                      disabled={disabled || Boolean(locked[category])}
                      data={levels.map(level => ({
                        value: level,
                        label: t(`settings:mcp.levels.${level}`),
                        disabled:
                          narrowFrom !== undefined &&
                          rank(level) > rank(levelOf(narrowFrom, category)),
                      }))}
                    />
                  ) : (
                    <Text size="xs" c="dimmed">
                      {t('settings:mcp.matrix.notAvailable')}
                    </Text>
                  )}
                </Group>
              );
            })}
          </Stack>
        );
      })}
    </Stack>
  );
};

export default McpAccessRows;
