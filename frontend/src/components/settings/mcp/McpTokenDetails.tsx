import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  Box,
  Button,
  Code,
  Divider,
  Group,
  Modal,
  Stack,
  Tabs,
  Text,
} from '@mantine/core';
import { IconInfoCircle, IconShieldLock } from '@tabler/icons-react';
import { useDateFormat } from '../../../hooks/useDateFormat';
import { useResponsive } from '../../../hooks/useResponsive';
import {
  revokeMcpToken,
  type McpLevel,
  type McpStatus,
  type McpToken,
} from '../../../services/api/mcpApi';
import logger from '../../../services/logger';
import { notifyError, notifySuccess } from '../../../utils/notifyTranslated';
import DetailRow from '../../shared/DetailRow';
import InlineConfirm from '../../shared/InlineConfirm';
import { categoryLabelKey, levelOf, maxLevel, tokenAccess } from './mcpAccess';
import type { McpPatient } from './McpTokenList';

// Above the page's own navigation, like the record view panels
const DIALOG_Z_INDEX = 2000;

// Highest first, so what a token can change is listed before what it can only see
const LEVELS_SHOWN: McpLevel[] = ['delete', 'write', 'read'];

interface McpTokenDetailsProps {
  token: McpToken;
  status: McpStatus;
  patients: McpPatient[];
  onClose: () => void;
  onRevoked: () => void;
}

/** One token in full: its details, what it can reach, and a way to revoke it. */
const McpTokenDetails = ({
  token,
  status,
  patients,
  onClose,
  onRevoked,
}: McpTokenDetailsProps) => {
  const { t } = useTranslation(['settings', 'shared']);
  const { formatDate, formatDateTime } = useDateFormat();
  const { isMobile } = useResponsive() as { isMobile: boolean };
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);

  const access = tokenAccess(token, status.access, status.catalog);
  const expired = new Date(token.expires_at).getTime() <= Date.now();

  const typeName = (category: string) =>
    t(categoryLabelKey(category), { defaultValue: category });

  // Record types the server can grant, in display order, by what this token gets
  const grantable = status.catalog.filter(entry => maxLevel(entry) !== 'none');
  const reached = LEVELS_SHOWN.map(level => ({
    level,
    names: grantable
      .filter(entry => levelOf(access.effective, entry.category) === level)
      .map(entry => typeName(entry.category)),
  })).filter(group => group.names.length > 0);
  const unreached = grantable
    .filter(entry => levelOf(access.effective, entry.category) === 'none')
    .map(entry => typeName(entry.category));

  const revoke = async () => {
    setBusy(true);
    try {
      await revokeMcpToken(token.id);
      notifySuccess('notifications:toasts.mcp.tokenRevoked');
      onRevoked();
      onClose();
    } catch (e) {
      logger.error('mcp_token_revoke_failed', {
        component: 'McpTokenDetails',
        error: (e as Error)?.message,
      });
      notifyError('notifications:toasts.mcp.revokeFailed');
      setBusy(false);
    }
  };

  return (
    <Modal
      opened
      onClose={() => {
        if (!busy) onClose();
      }}
      closeOnEscape={!busy}
      title={token.name}
      size="xl"
      centered
      fullScreen={isMobile}
      zIndex={DIALOG_Z_INDEX}
      closeButtonProps={{ 'aria-label': t('shared:labels.close') }}
    >
      <Tabs defaultValue="overview" keepMounted={false}>
        <Tabs.List>
          <Tabs.Tab value="overview" leftSection={<IconInfoCircle size={16} />}>
            {t('settings:mcp.tokenDetails.tabs.overview')}
          </Tabs.Tab>
          <Tabs.Tab value="access" leftSection={<IconShieldLock size={16} />}>
            {t('settings:mcp.tokenDetails.tabs.access')}
          </Tabs.Tab>
        </Tabs.List>

        <Tabs.Panel value="overview" pt="md">
          <Stack gap="md">
            <DetailRow label={t('settings:mcp.tokenDetails.fields.token')}>
              <Code>{`mkp_${token.token_prefix}…`}</Code>
            </DetailRow>
            <DetailRow label={t('settings:mcp.tokenDetails.fields.created')}>
              <Text>{formatDateTime(token.created_at)}</Text>
            </DetailRow>
            <DetailRow label={t('settings:mcp.tokenDetails.fields.expires')}>
              <Text c={expired ? 'orange' : undefined}>
                {expired
                  ? t('settings:mcp.tokens.expired', {
                      date: formatDate(token.expires_at),
                    })
                  : formatDate(token.expires_at)}
              </Text>
            </DetailRow>
            <DetailRow label={t('settings:mcp.tokenDetails.fields.lastUsed')}>
              <Text>
                {token.last_used_at
                  ? formatDateTime(token.last_used_at)
                  : t('settings:mcp.tokens.neverUsed')}
              </Text>
            </DetailRow>
            {token.last_client_name && (
              <DetailRow
                label={t('settings:mcp.tokenDetails.fields.client')}
                note={t('settings:mcp.tokenDetails.clientNote')}
              >
                <Text>{token.last_client_name}</Text>
              </DetailRow>
            )}
            <DetailRow label={t('settings:mcp.tokenDetails.fields.patients')}>
              <Box>
                {token.patient_ids.map(id => {
                  const patient = patients.find(p => p.id === id);
                  return (
                    <Text key={id}>
                      {patient
                        ? `${patient.first_name} ${patient.last_name}`
                        : t('settings:mcp.tokens.unknownPatient')}
                    </Text>
                  );
                })}
              </Box>
            </DetailRow>
          </Stack>
        </Tabs.Panel>

        <Tabs.Panel value="access" pt="md">
          <Stack gap="md">
            {access.kind !== 'same' && (
              <Text size="sm" c="dimmed">
                {t(`settings:mcp.tokenDetails.intro.${access.kind}`)}
              </Text>
            )}
            {reached.map(group => (
              <DetailRow
                key={group.level}
                label={t(`settings:mcp.levels.${group.level}`)}
              >
                <Text>{group.names.join(', ')}</Text>
              </DetailRow>
            ))}
            {unreached.length > 0 && (
              <DetailRow label={t('settings:mcp.tokenDetails.noAccess')}>
                <Text c="dimmed">{unreached.join(', ')}</Text>
              </DetailRow>
            )}
            {access.blocked.length > 0 && (
              <DetailRow
                label={t('settings:mcp.tokenDetails.blocked')}
                note={t('settings:mcp.tokenDetails.blockedNote')}
              >
                <Text c="orange">
                  {access.blocked.map(typeName).join(', ')}
                </Text>
              </DetailRow>
            )}
          </Stack>
        </Tabs.Panel>
      </Tabs>

      <Divider my="md" />
      {confirming ? (
        <InlineConfirm
          title={t('settings:mcp.tokens.revokeTitle')}
          message={t('settings:mcp.tokens.revokeBody', { name: token.name })}
          confirmLabel={t('settings:mcp.tokens.revoke')}
          color="red"
          busy={busy}
          onConfirm={() => void revoke()}
          onCancel={() => setConfirming(false)}
        />
      ) : (
        <Group justify="flex-end">
          <Button
            variant="light"
            color="red"
            onClick={() => setConfirming(true)}
          >
            {t('settings:mcp.tokens.revoke')}
          </Button>
        </Group>
      )}
    </Modal>
  );
};

export default McpTokenDetails;
