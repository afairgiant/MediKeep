import type { KeyboardEvent } from 'react';
import { useTranslation } from 'react-i18next';
import { SegmentedControl, Stack, Text, Title } from '@mantine/core';
import type {
  McpCatalogEntry,
  McpLevel,
  McpScopes,
} from '../../../services/api/mcpApi';
import {
  CATEGORY_GROUPS,
  LEVELS,
  categoryLabelKey,
  groupOf,
  levelOf,
  maxLevel,
  rank,
} from './mcpAccess';
import './McpAccessRows.css';

// These never go above read, whatever the server comes to offer elsewhere
const READ_ONLY = new Set(['documents', 'directory']);

// Browsers change the choice on all four arrow keys. Here up and down move to the
// row above or below instead, leaving every level as it is.
const moveBetweenRows = (event: KeyboardEvent<HTMLDivElement>) => {
  const step = { ArrowUp: -1, ArrowDown: 1 }[event.key];
  const row = (event.target as HTMLElement).closest('.mcp-access-row');
  if (!step || !row) return;
  event.preventDefault();
  const chosen = Array.from(
    event.currentTarget.querySelectorAll<HTMLInputElement>(
      'input[type="radio"]:checked:not(:disabled)'
    )
  );
  const current = chosen.findIndex(input => row.contains(input));
  chosen[current + step]?.focus();
};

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
  /** The saved levels: rows that differ from them are marked. */
  baseline?: McpScopes;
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
  baseline,
}: McpAccessRowsProps) => {
  const { t } = useTranslation(['settings', 'shared']);
  const entries = ceiling
    ? catalog.filter(entry => levelOf(ceiling, entry.category) !== 'none')
    : catalog;

  return (
    <Stack gap="md" onKeyDown={moveBetweenRows}>
      {CATEGORY_GROUPS.map(group => {
        const rows = entries.filter(entry => groupOf(entry.category) === group);
        if (rows.length === 0) return null;
        return (
          <Stack gap={0} key={group}>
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
              const changed =
                baseline !== undefined &&
                levelOf(baseline, category) !== levelOf(value, category);
              let note = null;
              if (changed) {
                note = t('settings:mcp.matrix.savedLevel', {
                  level: t(
                    `settings:mcp.levels.${levelOf(baseline, category)}`
                  ),
                });
              } else if (locked[category]) {
                note = locked[category];
              } else if (available && READ_ONLY.has(category)) {
                note = t('settings:mcp.matrix.readOnly');
              }
              return (
                <div
                  key={category}
                  className={`mcp-access-row${changed ? ' mcp-access-row--changed' : ''}`}
                  data-testid={`mcp-row-${category}`}
                >
                  <div className="mcp-access-row__name">
                    <Text size="sm">{label}</Text>
                    {note && (
                      <Text size="xs" c={changed ? undefined : 'dimmed'}>
                        {note}
                      </Text>
                    )}
                  </div>
                  <div className="mcp-access-row__control">
                    {available ? (
                      <SegmentedControl
                        size="xs"
                        fullWidth
                        w={`${(levels.length / LEVELS.length) * 100}%`}
                        classNames={{ label: 'mcp-access-row__level' }}
                        aria-label={label}
                        value={levelOf(value, category)}
                        onChange={level =>
                          onChange(category, level as McpLevel)
                        }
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
                  </div>
                </div>
              );
            })}
          </Stack>
        );
      })}
    </Stack>
  );
};

export default McpAccessRows;
