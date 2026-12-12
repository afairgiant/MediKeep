import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Alert, Badge, Group, Stack, Switch } from '@mantine/core';
import { Card } from '../../ui';
import { useDateFormat } from '../../../hooks/useDateFormat';
import { setMcpEnabled, type McpStatus } from '../../../services/api/mcpApi';
import logger from '../../../services/logger';
import { notifyError, notifySuccess } from '../../../utils/notifyTranslated';
import { mcpErrorText } from './mcpErrors';

interface McpAccessStatusProps {
  status: McpStatus;
  onChange: (_status: McpStatus) => void;
}

/** The user's own MCP switch, why it may be unavailable, and recent revocations. */
const McpAccessStatus = ({ status, onChange }: McpAccessStatusProps) => {
  const { t } = useTranslation('settings');
  const { t: tAuth } = useTranslation('auth');
  const { formatDate } = useDateFormat();
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');

  const unavailable = !status.instance_enabled || !status.allowed;
  // Turning off always works; turning on needs the instance and the admin
  const switchDisabled = saving || (!status.enabled && unavailable);
  // Once allowed again, "an administrator turned this off" is out of date
  const notice =
    status.notice === 'admin_disallowed' && status.allowed
      ? null
      : status.notice;

  const toggle = async (enabled: boolean) => {
    setSaving(true);
    setError('');
    try {
      onChange(await setMcpEnabled(enabled));
      notifySuccess(
        enabled
          ? 'notifications:toasts.mcp.turnedOn'
          : 'notifications:toasts.mcp.turnedOff'
      );
    } catch (e) {
      logger.error('mcp_toggle_failed', {
        component: 'McpAccessStatus',
        error: (e as Error)?.message,
      });
      setError(mcpErrorText(t, tAuth, e, t('mcp.saveFailed')));
      notifyError('notifications:toasts.mcp.saveFailed');
    } finally {
      setSaving(false);
    }
  };

  return (
    <Card>
      <div className="settings-section">
        <Group gap="xs" mb="sm">
          <h3 className="settings-section-title" style={{ marginBottom: 0 }}>
            {t('mcp.status.title')}
          </h3>
          <Badge variant="light" color="orange">
            {t('mcp.preview')}
          </Badge>
        </Group>
        <Stack gap="sm">
          {notice && (
            <Alert color="orange" data-testid="mcp-notice">
              {t(`mcp.notice.${notice}`, {
                date: status.notice_at ? formatDate(status.notice_at) : '',
              })}
            </Alert>
          )}
          {!status.instance_enabled && (
            <Alert color="blue">{t('mcp.status.instanceOff')}</Alert>
          )}
          {status.instance_enabled && !status.allowed && (
            <Alert color="blue">{t('mcp.status.notAllowed')}</Alert>
          )}
          {error && <Alert color="red">{error}</Alert>}
          <div className="settings-option">
            <div className="settings-option-info">
              <div className="settings-option-title">
                {t('mcp.status.switchLabel')}
              </div>
              <div className="settings-option-description">
                {t('mcp.status.switchDescription')}
              </div>
            </div>
            <div className="settings-option-control">
              <Switch
                aria-label={t('mcp.status.switchLabel')}
                checked={status.enabled}
                disabled={switchDisabled}
                onChange={e => void toggle(e.currentTarget.checked)}
              />
            </div>
          </div>
        </Stack>
      </div>
    </Card>
  );
};

export default McpAccessStatus;
