import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Box, Button, Code, Group, Stack, Text } from '@mantine/core';
import { Card } from '../../ui';
import { ResponsiveModal } from '../../adapters/ResponsiveModal';
import { useDateFormat } from '../../../hooks/useDateFormat';
import {
  revokeMcpToken,
  type McpStatus,
  type McpToken,
} from '../../../services/api/mcpApi';
import logger from '../../../services/logger';
import { notifyError, notifySuccess } from '../../../utils/notifyTranslated';
import { categoryLabelKey, intersect, levelOf, sameScopes } from './mcpAccess';

export interface McpPatient {
  id: number;
  first_name: string;
  last_name: string;
  birth_date?: string | null;
}

interface McpTokenListProps {
  status: McpStatus;
  tokens: McpToken[];
  patients: McpPatient[];
  onCreate: () => void;
  onRevoked: () => void;
}

/** The user's active tokens, with what each can do now and a way to revoke it. */
const McpTokenList = ({
  status,
  tokens,
  patients,
  onCreate,
  onRevoked,
}: McpTokenListProps) => {
  const { t } = useTranslation(['settings', 'shared']);
  const { formatDate, formatDateTime } = useDateFormat();
  const [revoking, setRevoking] = useState<McpToken | null>(null);
  const [busy, setBusy] = useState(false);

  const blocked = !status.instance_enabled
    ? 'settings:mcp.tokens.needsInstance'
    : !status.allowed
      ? 'settings:mcp.tokens.needsAllowed'
      : !status.enabled
        ? 'settings:mcp.tokens.needsEnabled'
        : Object.keys(status.access).length === 0
          ? 'settings:mcp.tokens.needsAccess'
          : null;

  const patientNames = (ids: number[]) =>
    ids
      .map(id => {
        const patient = patients.find(p => p.id === id);
        return patient
          ? `${patient.first_name} ${patient.last_name}`
          : t('settings:mcp.tokens.unknownPatient');
      })
      .join(', ');

  // What the token can do now: its own scopes within today's access settings
  const accessSummary = (token: McpToken) => {
    const effective = intersect(token.scopes, status.access);
    const categories = Object.keys(effective);
    if (categories.length === 0) return t('settings:mcp.tokens.accessNothing');
    if (sameScopes(effective, status.access)) {
      return t('settings:mcp.tokens.accessSame');
    }
    return categories
      .map(
        category =>
          `${t(categoryLabelKey(category), { defaultValue: category })}: ${t(`settings:mcp.levels.${levelOf(effective, category)}`)}`
      )
      .join(', ');
  };

  const lastUse = (token: McpToken) => {
    if (!token.last_used_at) return t('settings:mcp.tokens.neverUsed');
    const date = formatDateTime(token.last_used_at);
    return token.last_client_name
      ? t('settings:mcp.tokens.lastUsedBy', {
          date,
          client: token.last_client_name,
        })
      : t('settings:mcp.tokens.lastUsed', { date });
  };

  // The server lists no expired tokens; this is for a page left open past one
  const hasExpired = (token: McpToken) =>
    new Date(token.expires_at).getTime() <= Date.now();

  const revoke = async (token: McpToken) => {
    setBusy(true);
    try {
      await revokeMcpToken(token.id);
      setRevoking(null);
      notifySuccess('notifications:toasts.mcp.tokenRevoked');
      onRevoked();
    } catch (e) {
      logger.error('mcp_token_revoke_failed', {
        component: 'McpTokenList',
        error: (e as Error)?.message,
      });
      notifyError('notifications:toasts.mcp.revokeFailed');
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card>
      <div className="settings-section">
        <h3 className="settings-section-title">
          {t('settings:mcp.tokens.title')}
        </h3>
        <Stack gap="md">
          <Text size="sm" c="dimmed">
            {t('settings:mcp.tokens.description')}
          </Text>
          {tokens.length === 0 ? (
            <Text size="sm">{t('settings:mcp.tokens.empty')}</Text>
          ) : (
            <Stack gap="sm">
              {tokens.map(token => (
                <Box
                  key={token.id}
                  data-testid={`mcp-token-${token.id}`}
                  style={{
                    borderBottom:
                      '1px solid var(--mantine-color-default-border)',
                    paddingBottom: 'var(--mantine-spacing-sm)',
                  }}
                >
                  <Group justify="space-between" align="flex-start" gap="sm">
                    <div style={{ minWidth: 0, flex: 1 }}>
                      <Group gap="xs">
                        <Text size="sm" fw={600}>
                          {token.name}
                        </Text>
                        <Code>{`mkp_${token.token_prefix}…`}</Code>
                      </Group>
                      <Text size="xs">
                        {t('settings:mcp.tokens.access', {
                          summary: accessSummary(token),
                        })}
                      </Text>
                      <Text size="xs">
                        {t('settings:mcp.tokens.patients', {
                          names: patientNames(token.patient_ids),
                        })}
                      </Text>
                      <Text
                        size="xs"
                        c={hasExpired(token) ? 'orange' : 'dimmed'}
                      >
                        {t(
                          hasExpired(token)
                            ? 'settings:mcp.tokens.expired'
                            : 'settings:mcp.tokens.expires',
                          { date: formatDate(token.expires_at) }
                        )}
                        {' · '}
                        {lastUse(token)}
                      </Text>
                    </div>
                    <Button
                      size="xs"
                      variant="light"
                      color="red"
                      onClick={() => setRevoking(token)}
                      aria-label={t('settings:mcp.tokens.revokeNamed', {
                        name: token.name,
                      })}
                    >
                      {t('settings:mcp.tokens.revoke')}
                    </Button>
                  </Group>
                </Box>
              ))}
            </Stack>
          )}
          {blocked && (
            <Text size="sm" c="dimmed">
              {t(blocked)}
            </Text>
          )}
          <Group justify="flex-end">
            <Button onClick={onCreate} disabled={blocked !== null}>
              {t('settings:mcp.tokens.create')}
            </Button>
          </Group>
        </Stack>
      </div>

      <ResponsiveModal
        opened={revoking !== null}
        onClose={() => !busy && setRevoking(null)}
        title={t('settings:mcp.tokens.revokeTitle')}
        size="sm"
      >
        <Stack gap="md">
          <Text size="sm">
            {t('settings:mcp.tokens.revokeBody', { name: revoking?.name })}
          </Text>
          <Group justify="flex-end">
            <Button
              variant="default"
              onClick={() => setRevoking(null)}
              disabled={busy}
            >
              {t('settings:security.twoFactor.cancel')}
            </Button>
            <Button
              color="red"
              loading={busy}
              onClick={() => revoking && void revoke(revoking)}
            >
              {t('settings:mcp.tokens.revoke')}
            </Button>
          </Group>
        </Stack>
      </ResponsiveModal>
    </Card>
  );
};

export default McpTokenList;
