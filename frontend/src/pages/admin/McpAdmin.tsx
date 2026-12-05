import { useCallback, useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Navigate } from 'react-router-dom';
import {
  Alert,
  Badge,
  Box,
  Button,
  Card,
  Group,
  Skeleton,
  Stack,
  Switch,
  Text,
  Title,
} from '@mantine/core';
import { IconAlertCircle } from '@tabler/icons-react';
import AdminLayout from '../../components/admin/AdminLayout';
import McpTokenLifetimeCard from '../../components/admin/McpTokenLifetimeCard';
import McpUsersPanel from '../../components/admin/mcp/McpUsersPanel';
import UserDetailsDialog from '../../components/admin/UserDetailsDialog';
import { getUserFriendlyError } from '../../constants/errorMessages';
import { useFeatureFlags } from '../../hooks/useFeatureFlags';
import { useUserDialogAddress } from '../../hooks/useUserDialogAddress';
import {
  getMcpAdminStatus,
  setMcpInstanceEnabled,
  type McpAdminStatus,
} from '../../services/api/mcpAdminApi';
import logger from '../../services/logger';
import { notifySuccess } from '../../utils/notifyTranslated';

/** Admin > Tools > MCP. Only reachable while the MCP feature flag is on. */
const McpAdmin = () => {
  const { t } = useTranslation(['admin', 'shared']);
  const { flags, loading: flagsLoading } = useFeatureFlags();
  const [status, setStatus] = useState<McpAdminStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const dialog = useUserDialogAddress();
  // Counts changes made in the per-user dialog, so the list is read again
  const [revision, setRevision] = useState(0);

  const load = useCallback(async (signal?: AbortSignal) => {
    setLoading(true);
    setLoadError(null);
    try {
      setStatus(await getMcpAdminStatus(signal));
    } catch (error) {
      if ((error as Error)?.name === 'AbortError') return;
      logger.error('mcp_admin_status_load_failed', {
        component: 'McpAdmin',
        error: (error as Error)?.message,
      });
      setStatus(null);
      setLoadError(getUserFriendlyError(error as Error));
    } finally {
      if (!signal?.aborted) setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!flags.mcp) return undefined;
    const controller = new AbortController();
    void load(controller.signal);
    return () => controller.abort();
  }, [flags.mcp, load]);

  if (!flagsLoading && !flags.mcp) {
    return <Navigate to="/admin" replace />;
  }

  const handleToggle = async (enabled: boolean) => {
    setSaving(true);
    setSaveError(null);
    try {
      setStatus(await setMcpInstanceEnabled(enabled));
      notifySuccess(
        enabled ? 'admin:mcp.instance.turnedOn' : 'admin:mcp.instance.turnedOff'
      );
    } catch (error) {
      logger.error('mcp_instance_toggle_failed', {
        component: 'McpAdmin',
        error: (error as Error)?.message,
      });
      setSaveError(getUserFriendlyError(error as Error, 'save'));
    } finally {
      setSaving(false);
    }
  };

  const renderBody = () => {
    if (flagsLoading || loading) {
      return <Skeleton height={96} radius="md" />;
    }
    if (loadError || !status) {
      return (
        <Alert
          color="red"
          icon={<IconAlertCircle size={16} />}
          title={t(
            'mcp.loadFailed',
            'Could not load the AI access (MCP) settings'
          )}
        >
          <Stack gap="xs" align="flex-start">
            <Text size="sm">{loadError}</Text>
            <Button size="xs" variant="light" onClick={() => void load()}>
              {t('shared:labels.retry', 'Retry')}
            </Button>
          </Stack>
        </Alert>
      );
    }
    return (
      <Stack gap="md">
        <Card withBorder radius="md" padding="lg">
          <Stack gap="sm">
            {saveError && (
              <Alert color="red" icon={<IconAlertCircle size={16} />}>
                {saveError}
              </Alert>
            )}
            <Group justify="space-between" wrap="nowrap" align="flex-start">
              <Box>
                <Text fw={500}>
                  {t(
                    'mcp.instance.label',
                    'Allow AI access (MCP) on this instance'
                  )}
                </Text>
                <Text size="sm" c="dimmed">
                  {t(
                    'mcp.instance.description',
                    'When off, every MCP request is refused. Tokens and user settings are kept, and work again when it is turned back on.'
                  )}
                </Text>
              </Box>
              <Switch
                size="md"
                checked={status.instance_enabled}
                disabled={saving}
                onChange={event =>
                  void handleToggle(event.currentTarget.checked)
                }
                aria-label={t(
                  'mcp.instance.label',
                  'Allow AI access (MCP) on this instance'
                )}
              />
            </Group>
            <Text size="sm">
              {status.instance_enabled
                ? t('shared:labels.enabled', 'Enabled')
                : t('shared:labels.disabled', 'Disabled')}
            </Text>
          </Stack>
        </Card>
        <McpTokenLifetimeCard status={status} onSaved={setStatus} />
        <McpUsersPanel
          revision={revision}
          onManage={userId => dialog.open(userId, 'security')}
        />
      </Stack>
    );
  };

  return (
    <AdminLayout>
      <Box mb="lg">
        <Group gap="sm">
          <Title order={2}>{t('mcp.title', 'AI access (MCP)')}</Title>
          <Badge variant="light" color="orange">
            {t('mcp.preview', 'Preview')}
          </Badge>
        </Group>
        <Text c="dimmed" size="sm">
          {t(
            'mcp.subtitle',
            'Access to medical records for AI agents, through the Model Context Protocol'
          )}
        </Text>
      </Box>
      {renderBody()}
      {flags.mcp && dialog.userId !== null && (
        <UserDetailsDialog
          key={dialog.userId}
          userId={dialog.userId}
          tab={dialog.tab}
          onTabChange={dialog.changeTab}
          onClose={dialog.close}
          onChanged={() => setRevision(value => value + 1)}
        />
      )}
    </AdminLayout>
  );
};

export default McpAdmin;
