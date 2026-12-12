import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router-dom';
import {
  Alert,
  Anchor,
  Badge,
  Box,
  Button,
  Code,
  Divider,
  Group,
  Loader,
  Paper,
  SimpleGrid,
  Stack,
  Switch,
  Text,
} from '@mantine/core';
import { IconAlertCircle } from '@tabler/icons-react';
import { useDateFormat } from '../../../hooks/useDateFormat';
import {
  getMcpUser,
  revokeMcpToken,
  revokeMcpUserTokens,
  setMcpUserAllowed,
  type McpAdminToken,
  type McpAdminUserDetail,
} from '../../../services/api/mcpAdminApi';
import logger from '../../../services/logger';
import DetailRow from '../../shared/DetailRow';
import InlineConfirm from '../../shared/InlineConfirm';
import type { AdminUser, RunUserAction } from './types';

/** What is waiting to be confirmed; a number is the one token to revoke. */
type Step = 'disallow' | 'revokeAll' | number | null;

const FAILED = 'notifications:toasts.adminMcp.failed';

interface McpSectionProps {
  user: AdminUser;
  busy: boolean;
  run: RunUserAction;
  /** Changes after any action in the dialog, which may have revoked tokens. */
  revision: number;
}

/**
 * One user's AI access (MCP), as an administrator controls it. Never shows token
 * secrets, what a token may read, or patients.
 */
const McpSection = ({ user, busy, run, revision }: McpSectionProps) => {
  const { t } = useTranslation(['admin', 'shared']);
  const { formatDateTime } = useDateFormat() as {
    formatDateTime: (_value: string, _options?: object) => string;
  };
  const [detail, setDetail] = useState<McpAdminUserDetail | null>(null);
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [step, setStep] = useState<Step>(null);

  useEffect(() => {
    let current = true;
    getMcpUser(user.id)
      .then(result => {
        if (!current) return;
        setDetail(result);
        setFailed(false);
      })
      .catch((error: Error) => {
        if (!current) return;
        logger.error('admin_mcp_user_load_failed', {
          component: 'McpSection',
          userId: user.id,
          error: error?.message,
        });
        setFailed(true);
      });
    return () => {
      current = false;
    };
  }, [user.id, revision, attempt]);

  const name = { username: user.username };
  const close = () => setStep(null);
  const when = (value: string) =>
    formatDateTime(value, { includeTimezone: true });

  const act = async (
    action: () => Promise<unknown>,
    successKey: string,
    event: string
  ) => {
    const ok = await run({
      action,
      successKey,
      errorKey: FAILED,
      event,
      interpolation: name,
    });
    if (ok) close();
  };

  const allow = (allowed: boolean) =>
    act(
      () => setMcpUserAllowed(user.id, allowed),
      allowed
        ? 'notifications:toasts.adminMcp.userAllowed'
        : 'notifications:toasts.adminMcp.userDisallowed',
      'admin_mcp_allow_change_failed'
    );

  const changed = (state: McpAdminUserDetail) => {
    if (!state.allowed_changed_at) return undefined;
    const date = when(state.allowed_changed_at);
    return state.allowed_changed_by
      ? t('mcp.userSection.changedBy', {
          admin: state.allowed_changed_by,
          date,
        })
      : t('mcp.userSection.changedOn', { date });
  };

  const token = (item: McpAdminToken) => (
    <Paper key={item.id} withBorder p="sm">
      <Stack gap="xs">
        <Group justify="space-between" align="flex-start" wrap="nowrap">
          <Box style={{ minWidth: 0, overflowWrap: 'anywhere' }}>
            <Text fw={500}>{item.name}</Text>
            {/* As the user sees it in Settings */}
            <Code>{`mkp_${item.token_prefix}…`}</Code>
          </Box>
          {step !== item.id && (
            <Button
              variant="default"
              aria-label={t('mcp.userSection.revokeNamed', 'Revoke {{name}}', {
                name: item.name,
              })}
              onClick={() => setStep(item.id)}
              disabled={busy}
              style={{ flexShrink: 0 }}
            >
              {t('mcp.userSection.revoke')}
            </Button>
          )}
        </Group>
        <SimpleGrid cols={{ base: 1, xs: 2 }} spacing="xs">
          <DetailRow label={t('mcp.userSection.created')}>
            {when(item.created_at)}
          </DetailRow>
          <DetailRow label={t('mcp.userSection.expires')}>
            {when(item.expires_at)}
          </DetailRow>
          <DetailRow label={t('mcp.userSection.lastUsed')}>
            {item.last_used_at
              ? when(item.last_used_at)
              : t('mcp.userSection.neverUsed')}
          </DetailRow>
          <DetailRow label={t('mcp.userSection.client')}>
            {item.last_client_name || t('mcp.userSection.clientUnknown')}
          </DetailRow>
        </SimpleGrid>
        {step === item.id && (
          <InlineConfirm
            title={t('mcp.userSection.revokeTitle')}
            message={t('mcp.userSection.revokeBody', {
              name: item.name,
              ...name,
            })}
            confirmLabel={t('mcp.userSection.revoke')}
            color="red"
            busy={busy}
            onConfirm={() =>
              void act(
                () => revokeMcpToken(item.id),
                'notifications:toasts.adminMcp.tokenRevoked',
                'admin_mcp_token_revoke_failed'
              )
            }
            onCancel={close}
          />
        )}
      </Stack>
    </Paper>
  );

  const body = () => {
    // Only this section fails: the rest of the Security tab still works
    if (failed) {
      return (
        <Alert color="red" icon={<IconAlertCircle size={16} />}>
          <Group justify="space-between">
            <Text>{t('mcp.userSection.loadFailed')}</Text>
            <Button
              variant="default"
              onClick={() => setAttempt(value => value + 1)}
            >
              {t('shared:labels.retry')}
            </Button>
          </Group>
        </Alert>
      );
    }
    if (!detail) return <Loader size="sm" />;
    return (
      <>
        <DetailRow
          label={t('mcp.userSection.allowedLabel')}
          note={changed(detail)}
          action={
            <Switch
              size="md"
              checked={detail.allowed}
              disabled={busy || step === 'disallow'}
              // Turning off is confirmed first; the switch moves once saved
              onChange={event => {
                if (event.currentTarget.checked) void allow(true);
                else setStep('disallow');
              }}
              aria-label={t('mcp.userSection.allowedLabel')}
            />
          }
        >
          <Badge color={detail.allowed ? 'green' : 'gray'} variant="light">
            {detail.allowed
              ? t('mcp.users.statusFilter.allowed')
              : t('mcp.users.statusFilter.not_allowed')}
          </Badge>
        </DetailRow>
        {step === 'disallow' && (
          <InlineConfirm
            title={t('mcp.userSection.disallowTitle')}
            message={t('mcp.userSection.disallowBody', name)}
            confirmLabel={t('mcp.users.actions.disallow')}
            color="red"
            busy={busy}
            onConfirm={() => void allow(false)}
            onCancel={close}
          />
        )}

        <DetailRow label={t('mcp.userSection.userSwitch')}>
          {detail.enabled ? t('mcp.userSection.on') : t('mcp.userSection.off')}
        </DetailRow>

        <DetailRow
          label={t('mcp.userSection.tokens')}
          action={
            detail.tokens.length > 0 &&
            step !== 'revokeAll' && (
              <Button
                variant="default"
                onClick={() => setStep('revokeAll')}
                disabled={busy}
              >
                {t('mcp.users.allActions.revoke')}
              </Button>
            )
          }
        >
          {detail.tokens.length === 0 && t('mcp.userSection.noTokens')}
        </DetailRow>
        {step === 'revokeAll' && (
          <InlineConfirm
            title={t('mcp.users.allActions.revoke')}
            message={t('mcp.userSection.revokeAllBody', name)}
            confirmLabel={t('mcp.users.allActions.revoke')}
            color="red"
            busy={busy}
            onConfirm={() =>
              void act(
                () => revokeMcpUserTokens(user.id),
                'notifications:toasts.adminMcp.userTokensRevoked',
                'admin_mcp_user_tokens_revoke_failed'
              )
            }
            onCancel={close}
          />
        )}
        {detail.tokens.map(token)}
        <Anchor
          component={Link}
          to={`/admin/audit-log?user=${user.id}&actor=mcp`}
          size="sm"
        >
          {t('mcp.userSection.auditLink')}
        </Anchor>
      </>
    );
  };

  return (
    <Stack gap="sm">
      <Divider
        label={
          <Text size="sm" fw={600}>
            {t('mcp.title')}
          </Text>
        }
        labelPosition="left"
      />
      {body()}
    </Stack>
  );
};

export default McpSection;
