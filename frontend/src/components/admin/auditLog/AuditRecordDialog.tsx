import { useEffect, useState } from 'react';
import {
  Alert,
  Button,
  Divider,
  Group,
  Loader,
  Modal,
  SimpleGrid,
  Stack,
  Text,
} from '@mantine/core';
import { IconAlertCircle, IconExternalLink } from '@tabler/icons-react';
import { useTranslation } from 'react-i18next';
import { useDateFormat } from '../../../hooks/useDateFormat';
import { adminApiService } from '../../../services/api/adminApi';
import logger from '../../../services/logger';
import AgentLabel, { ACTOR_MCP } from '../../shared/AgentLabel';
import DeviceLabel from '../DeviceLabel';
import { ADMIN_DIALOG_Z_INDEX } from '../zIndex';
import AuditActionLabel from './AuditActionLabel';
import AuditField from './AuditField';
import { detailKeys, detailRows, type AuditDetails } from './auditDetails';
import {
  auditDescription,
  auditUserName,
  getEntityLink,
  type AuditEntry,
} from './auditEntry';

interface AuditRecordDialogProps {
  opened: boolean;
  /** The entry to show; kept while the dialog closes. */
  entry: AuditEntry | null;
  onClose: () => void;
  onOpenRecord: (_link: string) => void;
  /** Display names of record types, for counts stored by type. */
  entityTypeLabels: Record<string, string>;
}

interface LoadedDetails {
  id: number;
  details: AuditDetails | null;
  failed: boolean;
}

/** Everything about one audit log entry. */
const AuditRecordDialog = ({
  opened,
  entry,
  onClose,
  onOpenRecord,
  entityTypeLabels,
}: AuditRecordDialogProps) => {
  const { t } = useTranslation(['admin', 'shared', 'common']);
  const { formatViewerDateTime } = useDateFormat() as {
    formatViewerDateTime: (_value: string) => string;
  };
  const [loaded, setLoaded] = useState<LoadedDetails | null>(null);
  const [attempt, setAttempt] = useState(0);

  const keys = entry ? detailKeys(entry) : [];
  const entryId = entry?.id;
  const wantsDetails = opened && keys.length > 0;

  useEffect(() => {
    if (!wantsDetails || entryId === undefined) return undefined;
    // An answer that arrives after another entry was opened is dropped
    let current = true;
    setLoaded(null);
    adminApiService
      .getActivityLogEntry(entryId)
      .then((response: { details?: AuditDetails | null }) => {
        if (!current) return;
        setLoaded({
          id: entryId,
          details: response.details ?? null,
          failed: false,
        });
      })
      .catch((error: Error) => {
        if (!current) return;
        logger.error('audit_log_entry_error', {
          message: 'Failed to load audit entry',
          component: 'AuditRecordDialog',
          error: error.message,
        });
        setLoaded({ id: entryId, details: null, failed: true });
      });
    return () => {
      current = false;
    };
  }, [wantsDetails, entryId, attempt]);

  if (!entry) return null;

  const link = getEntityLink(entry);
  const fetched = loaded?.id === entry.id ? loaded : null;
  const rows = fetched?.details
    ? detailRows(keys, fetched.details, {
        t,
        formatDateTime: formatViewerDateTime,
        entityTypeLabel: type =>
          entityTypeLabels[type] || type.replace(/_/g, ' '),
      })
    : [];
  // No section for an entry that turns out to have nothing to add
  const showDetails =
    keys.length > 0 && (!fetched || fetched.failed || rows.length > 0);

  return (
    <Modal
      opened={opened}
      onClose={onClose}
      title={t('admin:auditLog.dialog.title', 'Audit record')}
      size="xl"
      centered
      zIndex={ADMIN_DIALOG_Z_INDEX}
      closeButtonProps={{
        'aria-label': t('shared:labels.close', 'Close'),
      }}
    >
      {/* The app colours the dialog header, so the first field needs room */}
      <Stack gap="md" pt="md">
        <SimpleGrid cols={{ base: 1, sm: 2 }}>
          <AuditField label={t('shared:labels.time', 'Time')}>
            <Text>
              {entry.timestamp ? formatViewerDateTime(entry.timestamp) : '-'}
            </Text>
          </AuditField>
          <AuditField label={t('shared:labels.user', 'User')}>
            <Text style={{ wordBreak: 'break-word' }}>
              {auditUserName(t, entry)}
            </Text>
            <AgentLabel entry={entry} size="sm" full />
          </AuditField>
          <AuditField label={t('admin:auditLog.tableHeaders.action', 'Action')}>
            <Group mt={4}>
              <AuditActionLabel entry={entry} />
            </Group>
          </AuditField>
          <AuditField
            label={t('admin:auditLog.dialog.ipAddress', 'IP address')}
          >
            <Text style={{ wordBreak: 'break-all' }}>
              {entry.ip_address || '-'}
            </Text>
          </AuditField>
        </SimpleGrid>

        <AuditField
          label={t('admin:auditLog.dialog.affectedRecord', 'Affected record')}
        >
          <Group justify="space-between">
            <Text>
              {entry.entity_type_display}
              {entry.entity_id ? ` #${entry.entity_id}` : ''}
            </Text>
            {link && (
              <Button
                variant="light"
                leftSection={<IconExternalLink size={16} />}
                onClick={() => onOpenRecord(link)}
              >
                {t('admin:auditLog.dialog.openRecord', 'Open record')}
              </Button>
            )}
          </Group>
        </AuditField>

        <AuditField label={t('admin:auditLog.dialog.message', 'Message')}>
          <Text style={{ whiteSpace: 'pre-wrap', wordBreak: 'break-word' }}>
            {auditDescription(t, entry)}
          </Text>
        </AuditField>

        <AuditField label={t('admin:auditLog.tableHeaders.device', 'Device')}>
          <DeviceLabel
            userAgent={entry.user_agent}
            agent={entry.actor_type === ACTOR_MCP}
          />
          {entry.user_agent && (
            <Text size="sm" c="dimmed" style={{ wordBreak: 'break-all' }}>
              {entry.user_agent}
            </Text>
          )}
        </AuditField>

        {showDetails && (
          <>
            <Divider label={t('admin:auditLog.dialog.details', 'Details')} />
            {!fetched && (
              <Loader
                size="sm"
                aria-label={t('common:labels.loading', 'Loading...')}
              />
            )}
            {fetched?.failed && (
              <Alert color="red" icon={<IconAlertCircle size={16} />}>
                <Group justify="space-between">
                  <Text size="sm">
                    {t(
                      'admin:auditLog.dialog.detailsError',
                      'The details could not be loaded.'
                    )}
                  </Text>
                  <Button
                    variant="subtle"
                    size="xs"
                    onClick={() => setAttempt(value => value + 1)}
                  >
                    {t('shared:labels.retry', 'Retry')}
                  </Button>
                </Group>
              </Alert>
            )}
            {rows.length > 0 && (
              <SimpleGrid cols={{ base: 1, sm: 2 }}>
                {rows.map(row => (
                  <AuditField key={row.key} label={row.label}>
                    <Text style={{ wordBreak: 'break-word' }}>{row.value}</Text>
                  </AuditField>
                ))}
              </SimpleGrid>
            )}
          </>
        )}
      </Stack>
    </Modal>
  );
};

export default AuditRecordDialog;
