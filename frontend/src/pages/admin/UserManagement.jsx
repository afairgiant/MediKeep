import { useState, useEffect, useCallback, useMemo, useRef } from 'react';
import { useTranslation } from 'react-i18next';
import { useLocation, useNavigate, useSearchParams } from 'react-router-dom';
import {
  Title,
  Text,
  Badge,
  Group,
  Stack,
  TextInput,
  Select,
  Button,
  Anchor,
  Box,
  Alert,
  Loader,
  Center,
  Avatar,
  Pagination,
  Paper,
} from '@mantine/core';
import {
  IconSearch,
  IconFilterOff,
  IconPlus,
  IconUserCog,
} from '@tabler/icons-react';
import AdminLayout from '../../components/admin/AdminLayout';
import UserDetailsDialog from '../../components/admin/UserDetailsDialog';
import {
  ROLE_COLORS,
  roleLabel,
} from '../../components/admin/userDetails/roles';
import { USER_DIALOG_TABS } from '../../components/admin/userDetails/types';
import { ResponsiveTable } from '../../components/adapters/ResponsiveTable';
import { adminApiService } from '../../services/api/adminApi';
import logger from '../../services/logger';
import { notifyError } from '../../utils/notifyTranslated';

const PER_PAGE = 20;

/** The user id in a deep link, or null when it is not one. */
const parseUserId = value =>
  /^[1-9]\d{0,9}$/.test(value || '') ? Number(value) : null;

const getInitials = name => {
  if (!name) return '?';
  const parts = name.trim().split(/\s+/);
  if (parts.length >= 2)
    return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
  return name.slice(0, 2).toUpperCase();
};

const UserManagement = () => {
  const { t } = useTranslation(['admin', 'common', 'shared']);
  const navigate = useNavigate();
  const location = useLocation();
  const [searchParams, setSearchParams] = useSearchParams();

  // The dialog is opened by the address, so it can be linked to
  const dialogUserId = parseUserId(searchParams.get('user'));
  const requestedTab = searchParams.get('tab');
  const dialogTab = USER_DIALOG_TABS.includes(requestedTab)
    ? requestedTab
    : USER_DIALOG_TABS[0];

  const ROLE_OPTIONS = useMemo(
    () => [
      { value: '', label: t('users.roleFilter.all', 'All Roles') },
      { value: 'admin', label: t('shared:labels.admin', 'Admin') },
      { value: 'user', label: t('shared:labels.user', 'User') },
    ],
    [t]
  );

  const AUTH_METHOD_OPTIONS = useMemo(
    () => [
      { value: '', label: t('users.authFilter.all', 'All Auth Methods') },
      { value: 'local', label: t('users.authFilter.local', 'Local') },
      { value: 'sso', label: t('users.authFilter.sso', 'SSO') },
      { value: 'hybrid', label: t('users.authFilter.hybrid', 'Hybrid') },
    ],
    [t]
  );

  const STATUS_OPTIONS = useMemo(
    () => [
      { value: '', label: t('users.statusFilter.all', 'All Statuses') },
      { value: 'active', label: t('shared:labels.active', 'Active') },
      { value: 'inactive', label: t('shared:labels.inactive', 'Inactive') },
    ],
    [t]
  );

  // Data state
  const [users, setUsers] = useState([]);
  const [loading, setLoading] = useState(true);
  const [page, setPage] = useState(1);
  const [totalPages, setTotalPages] = useState(1);

  // Filter state
  const [search, setSearch] = useState('');
  const [roleFilter, setRoleFilter] = useState('');
  const [authMethodFilter, setAuthMethodFilter] = useState('');
  const [statusFilter, setStatusFilter] = useState('');

  // Keyed by user id; users with neither two-factor nor a lockout are absent
  const [security, setSecurity] = useState({});

  // Fetch users; "silent" keeps the table in place while it refreshes
  const fetchUsers = useCallback(
    async ({ silent = false } = {}) => {
      try {
        if (!silent) setLoading(true);
        const params = { page, per_page: PER_PAGE };
        if (search.trim()) params.search = search.trim();
        const response = await adminApiService.getUsers(params);
        const data = response?.data || response;
        const items = data?.items || data?.records || [];
        const total = data?.total || data?.total_count || items.length;
        const lastPage = Math.max(1, Math.ceil(total / PER_PAGE));
        setTotalPages(lastPage);
        // A deletion or a narrower search can leave this page past the end
        if (page > lastPage) {
          setPage(lastPage);
          return;
        }
        setUsers(items);
      } catch (error) {
        logger.error('user_management_fetch_error', 'Failed to fetch users', {
          error: error.message,
        });
        notifyError('notifications:toasts.adminUsers.loadFailed');
      } finally {
        setLoading(false);
      }
    },
    [page, search]
  );

  useEffect(() => {
    fetchUsers();
  }, [fetchUsers]);

  // Debounced search
  useEffect(() => {
    const timer = setTimeout(() => {
      setPage(1);
    }, 300);
    return () => clearTimeout(timer);
  }, [search]);

  const fetchSecurity = useCallback(async () => {
    try {
      const response = await adminApiService.getSecuritySummary();
      setSecurity(response?.data || {});
    } catch (error) {
      logger.error('user_security_summary_fetch_error', {
        component: 'UserManagement',
        error: error.message,
      });
    }
  }, []);

  useEffect(() => {
    fetchSecurity();
  }, [fetchSecurity]);

  // Client-side filtering
  const filteredUsers = users.filter(u => {
    if (roleFilter && u.role !== roleFilter) return false;
    if (authMethodFilter && u.auth_method !== authMethodFilter) return false;
    if (statusFilter === 'active' && u.is_active === false) return false;
    if (statusFilter === 'inactive' && u.is_active !== false) return false;
    return true;
  });

  const clearFilters = () => {
    setSearch('');
    setRoleFilter('');
    setAuthMethodFilter('');
    setStatusFilter('');
    setPage(1);
  };

  const hasFilters = search || roleFilter || authMethodFilter || statusFilter;

  const withDialog = (userId, tab) => previous => {
    const next = new URLSearchParams(previous);
    next.set('user', String(userId));
    next.set('tab', tab);
    return next;
  };

  // A new history entry, so that Back closes the dialog
  const openDialog = userId => {
    setSearchParams(withDialog(userId, USER_DIALOG_TABS[0]), {
      state: { userDialog: true },
    });
  };

  const changeTab = tab => {
    setSearchParams(withDialog(dialogUserId, tab), {
      replace: true,
      state: location.state,
    });
  };

  // The browser goes back a moment after being asked, so ask only once
  const closing = useRef(false);
  useEffect(() => {
    closing.current = false;
  }, [location.key]);

  const closeDialog = () => {
    if (closing.current) return;
    closing.current = true;
    // Opened from this list: take its entry off the history again
    if (location.state?.userDialog) {
      navigate(-1);
      return;
    }
    // Reached by a link: there is no entry of ours to go back to
    setSearchParams(
      previous => {
        const next = new URLSearchParams(previous);
        next.delete('user');
        next.delete('tab');
        return next;
      },
      { replace: true }
    );
  };

  const refresh = () => {
    fetchUsers({ silent: true });
    fetchSecurity();
  };

  // Cell content must stay inline: on small screens it sits inside a paragraph
  const columns = [
    {
      key: 'user',
      title: t('shared:labels.user', 'User'),
      priority: 'high',
      render: (_value, { account }) => (
        <Group gap="sm" wrap="nowrap" component="span">
          <Avatar
            component="span"
            size="sm"
            color={ROLE_COLORS[account.role] || 'blue'}
            radius="xl"
          >
            {getInitials(account.full_name || account.username)}
          </Avatar>
          <Box
            component="span"
            ta="left"
            style={{ minWidth: 0, overflowWrap: 'anywhere' }}
          >
            <Anchor
              component="button"
              type="button"
              size="sm"
              fw={500}
              ta="left"
              p={0}
              onClick={() => openDialog(account.id)}
            >
              {account.full_name || account.username}
            </Anchor>
            <Text component="span" display="block" size="xs" c="dimmed">
              {account.username}
            </Text>
            <Text component="span" display="block" size="xs" c="dimmed">
              {account.email}
            </Text>
          </Box>
        </Group>
      ),
    },
    {
      key: 'role',
      title: t('shared:labels.role', 'Role'),
      priority: 'high',
      render: (_value, { account }) => (
        <Badge
          component="span"
          color={ROLE_COLORS[account.role] || 'gray'}
          variant="light"
          size="sm"
          miw="max-content"
        >
          {roleLabel(t, account.role)}
        </Badge>
      ),
    },
    {
      key: 'status',
      title: t('shared:fields.status', 'Status'),
      priority: 'high',
      render: (_value, { account }) => (
        <Group gap={4} component="span">
          <Badge
            component="span"
            color={account.is_active === false ? 'red' : 'green'}
            variant="light"
            size="sm"
            miw="max-content"
          >
            {account.is_active === false
              ? t('shared:labels.inactive', 'Inactive')
              : t('shared:labels.active', 'Active')}
          </Badge>
          {security[account.id]?.sign_in_locked && (
            <Badge
              component="span"
              color="orange"
              variant="filled"
              size="sm"
              miw="max-content"
            >
              {t('users.twoFactor.locked')}
            </Badge>
          )}
        </Group>
      ),
    },
    {
      key: 'manage',
      title: t('shared:labels.actions', 'Actions'),
      priority: 'high',
      render: (_value, { account }) => (
        <Button
          variant="light"
          size="compact-sm"
          miw="max-content"
          leftSection={<IconUserCog size={14} />}
          aria-label={t('users.manageUser', 'Manage {{username}}', {
            username: account.username,
          })}
          onClick={() => openDialog(account.id)}
        >
          {t('users.manage')}
        </Button>
      ),
    },
  ];

  // The plain values are what a printout of the page shows
  const rows = filteredUsers.map(account => ({
    id: account.id,
    account,
    user: account.full_name
      ? `${account.full_name} (${account.username})`
      : account.username,
    role: roleLabel(t, account.role),
    // Also colours the row's edge
    status: account.is_active === false ? 'inactive' : 'active',
    manage: '',
  }));

  return (
    <AdminLayout>
      <Stack gap="lg">
        <Group justify="space-between" align="center">
          <Title order={2}>
            {t('shared:labels.userManagement', 'User Management')}
          </Title>
          <Group gap="md">
            <Text c="dimmed" size="sm">
              {t('users.userCount', {
                count: filteredUsers.length,
                defaultValue: '{{count}} users',
              })}
            </Text>
            <Button
              leftSection={<IconPlus size={16} />}
              onClick={() =>
                navigate('/admin/create-user', {
                  state: { from: '/admin/users' },
                })
              }
            >
              {t('common:buttons.addNew', 'Add New')}
            </Button>
          </Group>
        </Group>

        {/* Filters */}
        <Paper p="md" withBorder>
          <Group gap="sm" align="flex-end" wrap="wrap">
            <TextInput
              placeholder={t('users.searchPlaceholder', 'Search users...')}
              leftSection={<IconSearch size={16} />}
              value={search}
              onChange={e => setSearch(e.currentTarget.value)}
              style={{ flex: 1, minWidth: 200 }}
            />
            <Select
              data={ROLE_OPTIONS}
              value={roleFilter}
              onChange={v => setRoleFilter(v || '')}
              placeholder={t('shared:labels.role', 'Role')}
              clearable={false}
              style={{ minWidth: 130 }}
            />
            <Select
              data={AUTH_METHOD_OPTIONS}
              value={authMethodFilter}
              onChange={v => setAuthMethodFilter(v || '')}
              placeholder={t('users.tableHeaders.auth', 'Auth')}
              clearable={false}
              style={{ minWidth: 130 }}
            />
            <Select
              data={STATUS_OPTIONS}
              value={statusFilter}
              onChange={v => setStatusFilter(v || '')}
              placeholder={t('shared:fields.status', 'Status')}
              clearable={false}
              style={{ minWidth: 130 }}
            />
            {hasFilters && (
              <Button
                variant="subtle"
                leftSection={<IconFilterOff size={16} />}
                onClick={clearFilters}
                size="sm"
              >
                {t('users.clear', 'Clear')}
              </Button>
            )}
          </Group>
        </Paper>

        {/* Table */}
        {loading ? (
          <Center py="xl">
            <Loader size="lg" />
          </Center>
        ) : filteredUsers.length === 0 ? (
          <Alert
            variant="light"
            color="gray"
            title={t('users.noUsersFound', 'No users found')}
          >
            {hasFilters
              ? t(
                  'users.noUsersMatchFilters',
                  'No users match your filters. Try adjusting or clearing filters.'
                )
              : t('users.noUsersInSystem', 'No users in the system.')}
          </Alert>
        ) : (
          <ResponsiveTable
            data={rows}
            columns={columns}
            // One server page is shown, so sorting it would mislead
            sortable={false}
            pagination={false}
            allFieldsOnCards
            medicalContext="admin"
            aria-label={t('shared:labels.userManagement', 'User Management')}
          />
        )}
        {/* Also under an empty result: the filters cover only this page */}
        {!loading && totalPages > 1 && (
          <Center>
            <Pagination value={page} onChange={setPage} total={totalPages} />
          </Center>
        )}
      </Stack>

      {dialogUserId !== null && (
        <UserDetailsDialog
          key={dialogUserId}
          userId={dialogUserId}
          tab={dialogTab}
          onTabChange={changeTab}
          onClose={closeDialog}
          onChanged={refresh}
        />
      )}
    </AdminLayout>
  );
};

export default UserManagement;
