import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  Alert,
  Badge,
  Box,
  Button,
  Card,
  Center,
  Checkbox,
  Group,
  Loader,
  Menu,
  Pagination,
  Select,
  Stack,
  Text,
  TextInput,
  Title,
} from '@mantine/core';
import { useDebouncedValue } from '@mantine/hooks';
import {
  IconAlertCircle,
  IconChevronDown,
  IconSearch,
  IconUserCog,
} from '@tabler/icons-react';
import { ResponsiveTable } from '../../adapters/ResponsiveTable';
import {
  allowMcpUsers,
  disallowMcpUsers,
  listMcpUsers,
  revokeMcpUsersTokens,
  type McpAdminUserList,
  type McpAdminUserRow,
  type McpBulkTarget,
  type McpStatusFilter,
} from '../../../services/api/mcpAdminApi';
import logger from '../../../services/logger';
import { notifyError, notifySuccess } from '../../../utils/notifyTranslated';
import McpBulkConfirm, {
  type McpBulkAction,
  type McpPendingAction,
} from './McpBulkConfirm';

const PER_PAGE = 50;

const STATUS_FILTERS: McpStatusFilter[] = [
  'all',
  'allowed',
  'not_allowed',
  'with_tokens',
];

const CALLS = {
  allow: allowMcpUsers,
  disallow: disallowMcpUsers,
  revoke: revokeMcpUsersTokens,
};

interface Query {
  search: string;
  status: McpStatusFilter;
  page: number;
}

interface McpUsersPanelProps {
  /** Changes when a user was changed elsewhere, so the list is read again. */
  revision: number;
  onManage: (_userId: number) => void;
}

/** Which users may use AI access (MCP), with actions on several or all of them. */
const McpUsersPanel = ({ revision, onManage }: McpUsersPanelProps) => {
  const { t } = useTranslation(['admin', 'shared']);
  const [searchText, setSearchText] = useState('');
  // Each list request is written to the security log, so not one per keystroke
  const [search] = useDebouncedValue(searchText.trim(), 300);
  const [query, setQuery] = useState<Query>({
    search: '',
    status: 'all',
    page: 1,
  });
  // The answer is kept with the question it answers
  const [data, setData] = useState<{
    query: Query;
    list: McpAdminUserList;
  } | null>(null);
  const [failed, setFailed] = useState(false);
  const [reload, setReload] = useState(0);
  const [selected, setSelected] = useState<number[]>([]);
  const [pending, setPending] = useState<McpPendingAction | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    setQuery(previous =>
      previous.search === search ? previous : { ...previous, search, page: 1 }
    );
  }, [search]);

  // A bulk action must never reach users who are no longer on screen
  useEffect(() => {
    setSelected([]);
  }, [query]);

  useEffect(() => {
    let current = true;
    listMcpUsers({ ...query, perPage: PER_PAGE })
      .then(list => {
        if (!current) return;
        const lastPage = Math.max(1, Math.ceil(list.total / PER_PAGE));
        if (query.page > lastPage) {
          setQuery(previous => ({ ...previous, page: lastPage }));
          return;
        }
        setData({ query, list });
        setFailed(false);
      })
      .catch((error: Error) => {
        if (!current) return;
        logger.error('admin_mcp_users_load_failed', {
          component: 'McpUsersPanel',
          error: error?.message,
        });
        setFailed(true);
      });
    return () => {
      current = false;
    };
  }, [query, revision, reload]);

  // Rows for an earlier search or page are not shown, so they cannot be ticked
  const list = data?.query === query ? data.list : null;
  const items = list?.items ?? [];
  const chosen = items.filter(u => selected.includes(u.id)).map(u => u.id);
  const allChosen = items.length > 0 && chosen.length === items.length;

  const apply = async (action: McpBulkAction, target: McpBulkTarget) => {
    setBusy(true);
    try {
      const result = await CALLS[action](target);
      notifySuccess(`notifications:toasts.adminMcp.bulk.${action}`, {
        interpolation: {
          users: result.users,
          tokens: result.tokens_revoked,
        },
      });
      setSelected([]);
    } catch (error) {
      logger.error('admin_mcp_bulk_action_failed', {
        component: 'McpUsersPanel',
        action,
        error: (error as Error)?.message,
      });
      notifyError('notifications:toasts.adminMcp.failed');
    }
    setPending(null);
    setReload(value => value + 1);
    setBusy(false);
  };

  const toggle = (userId: number, checked: boolean) =>
    setSelected(previous =>
      checked ? [...previous, userId] : previous.filter(id => id !== userId)
    );

  const statusBadge = (account: McpAdminUserRow) => {
    const count = account.active_tokens;
    let label = t('mcp.users.badge.notAllowed');
    let color = 'gray';
    if (account.allowed && account.enabled) {
      label = t('mcp.users.badge.on', { count });
      color = 'green';
    } else if (account.allowed) {
      // Switching off keeps the tokens, so their number still matters
      label =
        count > 0
          ? t('mcp.users.badge.offWithTokens', { count })
          : t('mcp.users.badge.off');
      color = 'yellow';
    }
    return (
      <Badge component="span" variant="light" color={color} miw="max-content">
        {label}
      </Badge>
    );
  };

  type Row = { account: McpAdminUserRow };
  const columns = [
    {
      key: 'user',
      title: t('shared:labels.user'),
      priority: 'high',
      // The checkbox shares this column: one of its own would push Manage off
      // the side of a tablet in the longer languages
      render: (_value: unknown, { account }: Row) => (
        <Group gap="sm" wrap="nowrap">
          <Checkbox
            aria-label={t('mcp.users.selectUser', 'Select {{username}}', {
              username: account.username,
            })}
            checked={selected.includes(account.id)}
            onChange={event => toggle(account.id, event.currentTarget.checked)}
          />
          <Box ta="left" style={{ minWidth: 0, overflowWrap: 'anywhere' }}>
            <Text size="sm" fw={500}>
              {account.full_name || account.username}
            </Text>
            <Text size="xs" c="dimmed">
              {account.username}
            </Text>
          </Box>
        </Group>
      ),
    },
    {
      key: 'access',
      title: t('shared:fields.status'),
      priority: 'high',
      render: (_value: unknown, { account }: Row) => statusBadge(account),
    },
    {
      key: 'manage',
      title: t('shared:labels.actions'),
      priority: 'high',
      render: (_value: unknown, { account }: Row) => (
        <Button
          variant="light"
          size="compact-sm"
          miw="max-content"
          leftSection={<IconUserCog size={14} />}
          aria-label={t('users.manageUser', 'Manage {{username}}', {
            username: account.username,
          })}
          onClick={() => onManage(account.id)}
        >
          {t('users.manage')}
        </Button>
      ),
    },
  ];

  // The plain values are what a printout of the page shows
  const rows = items.map(account => ({
    id: account.id,
    account,
    user: account.username,
    access: '',
    manage: '',
  }));

  const body = () => {
    if (failed) {
      return (
        <Alert color="red" icon={<IconAlertCircle size={16} />}>
          <Group justify="space-between">
            <Text>{t('mcp.users.loadFailed')}</Text>
            <Button
              variant="default"
              onClick={() => setReload(value => value + 1)}
            >
              {t('shared:labels.retry')}
            </Button>
          </Group>
        </Alert>
      );
    }
    if (!list) {
      return (
        <Center py="lg">
          <Loader />
        </Center>
      );
    }
    if (items.length === 0) {
      return <Text c="dimmed">{t('mcp.users.empty')}</Text>;
    }
    return (
      <Stack gap="sm">
        <Group justify="space-between" wrap="wrap">
          <Checkbox
            label={t('mcp.users.selectPage')}
            checked={allChosen}
            indeterminate={chosen.length > 0 && !allChosen}
            onChange={event =>
              setSelected(
                event.currentTarget.checked ? items.map(u => u.id) : []
              )
            }
          />
          {chosen.length > 0 && (
            <Group gap="xs">
              <Text size="sm">
                {t('mcp.users.selected', { count: chosen.length })}
              </Text>
              <Button
                variant="default"
                disabled={busy}
                onClick={() => void apply('allow', { user_ids: chosen })}
              >
                {t('mcp.users.actions.allow')}
              </Button>
              {(['disallow', 'revoke'] as const).map(action => (
                <Button
                  key={action}
                  variant="light"
                  color="red"
                  disabled={busy}
                  onClick={() =>
                    setPending({ action, target: { user_ids: chosen } })
                  }
                >
                  {t(`mcp.users.actions.${action}`)}
                </Button>
              ))}
            </Group>
          )}
        </Group>
        <ResponsiveTable
          data={rows}
          columns={columns}
          // One server page is shown, so sorting it would mislead
          sortable={false}
          pagination={false}
          allFieldsOnCards
          aria-label={t('mcp.users.title')}
        />
      </Stack>
    );
  };

  const total = data?.list.total ?? 0;

  return (
    <Card withBorder radius="md" padding="lg">
      <Stack gap="sm">
        <Group justify="space-between" wrap="wrap">
          <Title order={4}>{t('mcp.users.title')}</Title>
          <Menu position="bottom-end">
            <Menu.Target>
              <Button
                variant="default"
                rightSection={<IconChevronDown size={16} />}
                disabled={busy}
              >
                {t('mcp.users.allUsersMenu')}
              </Button>
            </Menu.Target>
            <Menu.Dropdown>
              {(['allow', 'disallow', 'revoke'] as const).map(action => (
                <Menu.Item
                  key={action}
                  color={action === 'allow' ? undefined : 'red'}
                  // Confirmed even for allowing: it opens access to everyone
                  onClick={() => setPending({ action, target: { all: true } })}
                >
                  {t(`mcp.users.allActions.${action}`)}
                </Menu.Item>
              ))}
            </Menu.Dropdown>
          </Menu>
        </Group>

        <Group gap="sm" wrap="wrap">
          <TextInput
            aria-label={t('mcp.users.search')}
            placeholder={t('mcp.users.search')}
            leftSection={<IconSearch size={16} />}
            value={searchText}
            maxLength={100}
            onChange={event => setSearchText(event.currentTarget.value)}
            style={{ flex: 1, minWidth: 200 }}
          />
          <Select
            aria-label={t('mcp.users.statusFilter.label')}
            data={STATUS_FILTERS.map(value => ({
              value,
              label: t(`mcp.users.statusFilter.${value}`),
            }))}
            value={query.status}
            allowDeselect={false}
            onChange={value =>
              setQuery(previous => ({
                ...previous,
                status: (value ?? 'all') as McpStatusFilter,
                page: 1,
              }))
            }
          />
        </Group>

        {body()}

        {total > PER_PAGE && (
          <Center>
            <Pagination
              value={query.page}
              onChange={page => setQuery(previous => ({ ...previous, page }))}
              total={Math.ceil(total / PER_PAGE)}
            />
          </Center>
        )}
      </Stack>
      {pending && (
        <McpBulkConfirm
          pending={pending}
          busy={busy}
          onConfirm={() => void apply(pending.action, pending.target)}
          onCancel={() => setPending(null)}
        />
      )}
    </Card>
  );
};

export default McpUsersPanel;
