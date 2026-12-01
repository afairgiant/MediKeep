import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  Alert,
  Box,
  Button,
  Center,
  Code,
  Group,
  Loader,
  Pagination,
  Paper,
  Stack,
  Table,
  Text,
} from '@mantine/core';
import { IconAlertCircle } from '@tabler/icons-react';
import { useResponsive } from '../../../hooks/useResponsive';
import { adminApiService } from '../../../services/api/adminApi';
import logger from '../../../services/logger';
import DeviceLabel from '../DeviceLabel';
import FailedSignInLabel from '../FailedSignInLabel';
import { lockoutEndText } from '../lockoutEndText';
import { formatUtcDateTime } from './formatUtcDateTime';

const PER_PAGE = 20;

interface LoginEntry {
  id: number;
  action?: string;
  failure_reason?: string | null;
  timestamp: string | null;
  ip_address: string | null;
  user_agent: string | null;
  description: string | null;
  lockout_end_cause?: string | null;
  lockout_username?: string | null;
}

interface History {
  status: 'loading' | 'ready' | 'error';
  items: LoginEntry[];
  total: number;
}

/** A user's sign-ins and failed sign-ins, newest first. */
const LoginHistoryTab = ({ userId }: { userId: number }) => {
  const { t } = useTranslation(['admin', 'shared', 'common']);
  const { isMobile } = useResponsive() as { isMobile: boolean };
  const [page, setPage] = useState(1);
  const [attempt, setAttempt] = useState(0);
  const [history, setHistory] = useState<History>({
    status: 'loading',
    items: [],
    total: 0,
  });

  useEffect(() => {
    // A slow earlier page must not overwrite a later one
    let current = true;
    setHistory(previous => ({ ...previous, status: 'loading' }));
    adminApiService
      .getUserLoginHistory(userId, page, PER_PAGE)
      .then((response: any) => {
        if (!current) return;
        const data = response?.data || response;
        setHistory({
          status: 'ready',
          items: data?.items || [],
          total: data?.total || 0,
        });
      })
      .catch((error: Error) => {
        if (!current) return;
        logger.error('admin_login_history_load_failed', {
          component: 'LoginHistoryTab',
          userId,
          error: error?.message,
        });
        setHistory({ status: 'error', items: [], total: 0 });
      });
    return () => {
      current = false;
    };
  }, [userId, page, attempt]);

  if (history.status === 'loading') {
    return (
      <Center py="xl">
        <Loader />
      </Center>
    );
  }

  if (history.status === 'error') {
    return (
      <Alert color="red" icon={<IconAlertCircle size={16} />}>
        <Group justify="space-between">
          <Text>{t('users.loginHistoryModal.loadFailed')}</Text>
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

  if (history.items.length === 0) {
    return (
      <Text c="dimmed" ta="center" py="md">
        {t('users.loginHistoryModal.noHistory')}
      </Text>
    );
  }

  const when = (entry: LoginEntry) =>
    entry.timestamp ? formatUtcDateTime(entry.timestamp) : '-';
  const address = (entry: LoginEntry) => (
    <Code>{entry.ip_address || t('users.loginHistoryModal.notAvailable')}</Code>
  );
  const details = (entry: LoginEntry) =>
    entry.action === 'login_failed' ? (
      <FailedSignInLabel reason={entry.failure_reason} wrap />
    ) : (
      lockoutEndText(t, entry) || entry.description || '-'
    );

  // Four columns would scroll sideways on a phone, hiding the details
  const entries = () =>
    history.items.map(entry => (
      <Paper key={entry.id} withBorder p="xs">
        <Stack gap={4}>
          <Text fw={500}>{when(entry)}</Text>
          <Box>{details(entry)}</Box>
          <Group gap="xs">
            {address(entry)}
            <DeviceLabel userAgent={entry.user_agent} />
          </Group>
        </Stack>
      </Paper>
    ));

  // Sizes are set per cell: the admin stylesheet shrinks the table's own text
  const table = () => (
    <Table.ScrollContainer minWidth={480}>
      <Table>
        <Table.Thead>
          <Table.Tr>
            <Table.Th fz="sm">{t('users.loginHistoryModal.dateTime')}</Table.Th>
            <Table.Th fz="sm">
              {t('users.loginHistoryModal.ipAddress')}
            </Table.Th>
            <Table.Th fz="sm">{t('users.loginHistoryModal.device')}</Table.Th>
            <Table.Th fz="sm">{t('shared:tabs.details')}</Table.Th>
          </Table.Tr>
        </Table.Thead>
        <Table.Tbody>
          {history.items.map(entry => (
            <Table.Tr key={entry.id}>
              <Table.Td fz="sm">{when(entry)}</Table.Td>
              <Table.Td fz="sm">{address(entry)}</Table.Td>
              <Table.Td fz="sm">
                <DeviceLabel userAgent={entry.user_agent} />
              </Table.Td>
              <Table.Td fz="sm">{details(entry)}</Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
    </Table.ScrollContainer>
  );

  return (
    <Stack>
      {isMobile ? entries() : table()}
      {history.total > PER_PAGE && (
        <Center>
          <Pagination
            value={page}
            onChange={setPage}
            total={Math.ceil(history.total / PER_PAGE)}
          />
        </Center>
      )}
    </Stack>
  );
};

export default LoginHistoryTab;
