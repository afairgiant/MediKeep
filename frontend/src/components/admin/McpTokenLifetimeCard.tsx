import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Alert, Button, Card, Group, NumberInput, Stack } from '@mantine/core';
import { IconAlertCircle } from '@tabler/icons-react';
import { getUserFriendlyError } from '../../constants/errorMessages';
import {
  setMcpTokenMaxDays,
  type McpAdminStatus,
} from '../../services/api/mcpAdminApi';
import logger from '../../services/logger';
import { notifySuccess } from '../../utils/notifyTranslated';

interface McpTokenLifetimeCardProps {
  status: McpAdminStatus;
  onSaved: (_status: McpAdminStatus) => void;
}

/** The longest lifetime an MCP token may have, for new and existing tokens. */
const McpTokenLifetimeCard = ({
  status,
  onSaved,
}: McpTokenLifetimeCardProps) => {
  const { t } = useTranslation('admin');
  const [days, setDays] = useState<number | string>(status.token_max_days);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const valid =
    typeof days === 'number' &&
    Number.isInteger(days) &&
    days >= 1 &&
    days <= status.token_max_days_limit;
  const canSave = valid && days !== status.token_max_days;

  const save = async () => {
    setSaving(true);
    setError(null);
    try {
      onSaved(await setMcpTokenMaxDays(Number(days)));
      notifySuccess('admin:mcp.tokenLifetime.saved');
    } catch (e) {
      logger.error('mcp_token_lifetime_save_failed', {
        component: 'McpTokenLifetimeCard',
        error: (e as Error)?.message,
      });
      setError(getUserFriendlyError(e as Error, 'save'));
    } finally {
      setSaving(false);
    }
  };

  return (
    <Card withBorder radius="md" padding="lg">
      <Stack gap="sm">
        {error && (
          <Alert color="red" icon={<IconAlertCircle size={16} />}>
            {error}
          </Alert>
        )}
        <NumberInput
          label={t('mcp.tokenLifetime.label', 'Longest token lifetime (days)')}
          description={t(
            'mcp.tokenLifetime.description',
            'From 1 to {{limit}} days. This also applies to existing tokens, so lowering it can expire some at once. An expired token cannot be restored.',
            { limit: status.token_max_days_limit }
          )}
          value={days}
          onChange={setDays}
          min={1}
          max={status.token_max_days_limit}
          allowDecimal={false}
          allowNegative={false}
          disabled={saving}
        />
        <Group justify="flex-end">
          <Button
            // Rebuilt when usable, with white text: see the token wizard's Next
            key={canSave ? 'active' : 'inactive'}
            c={canSave ? 'white' : undefined}
            disabled={!canSave}
            loading={saving}
            onClick={() => void save()}
          >
            {t('mcp.tokenLifetime.save', 'Save lifetime')}
          </Button>
        </Group>
      </Stack>
    </Card>
  );
};

export default McpTokenLifetimeCard;
