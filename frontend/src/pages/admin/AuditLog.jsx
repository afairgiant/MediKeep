import { useState, useEffect, useCallback, useRef } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import {
  ActionIcon,
  Card,
  Paper,
  Group,
  Stack,
  Text,
  Title,
  Badge,
  ThemeIcon,
  TextInput,
  Select,
  Table,
  ScrollArea,
  Pagination,
  Button,
  Alert,
  Loader,
  Center,
  Tooltip,
} from '@mantine/core';
import { DatePickerInput } from '@mantine/dates';
import {
  IconSearch,
  IconDownload,
  IconFileText,
  IconAlertCircle,
  IconFilterOff,
  IconRefresh,
  IconExternalLink,
} from '@tabler/icons-react';
import AdminLayout from '../../components/admin/AdminLayout';
import AgentLabel, { ACTOR_MCP } from '../../components/shared/AgentLabel';
import DeviceLabel from '../../components/admin/DeviceLabel';
import FailedSignInLabel from '../../components/admin/FailedSignInLabel';
import { lockoutEndText } from '../../components/admin/lockoutEndText';
import { adminApiService } from '../../services/api/adminApi';
import { useDateFormat } from '../../hooks/useDateFormat';
import { useFeatureFlags } from '../../hooks/useFeatureFlags';
import { downloadBlob } from '../../utils/downloadUtils';
import logger from '../../services/logger';

const DEBOUNCE_MS = 300;

const ACTION_COLORS = {
  created: 'green',
  updated: 'blue',
  deleted: 'red',
  viewed: 'gray',
  uploaded: 'cyan',
  downloaded: 'cyan',
  login: 'teal',
  logout: 'orange',
  two_factor_enabled: 'green',
  two_factor_disabled: 'orange',
  two_factor_reset: 'orange',
  backup_codes_regenerated: 'blue',
  sessions_revoked: 'orange',
  sign_in_lockout_cleared: 'blue',
  activated: 'green',
  deactivated: 'red',
  completed: 'green',
  cancelled: 'orange',
  backup_created: 'indigo',
  maintenance_started: 'yellow',
  maintenance_completed: 'green',
};

// Entity types that have admin model views (matches MODEL_REGISTRY keys)
const LINKABLE_ENTITY_TYPES = new Set([
  'user',
  'patient',
  'practitioner',
  'pharmacy',
  'medication',
  'lab_result',
  'lab_result_file',
  'lab_test_component',
  'vitals',
  'condition',
  'allergy',
  'immunization',
  'procedure',
  'treatment',
  'encounter',
  'emergency_contact',
  'insurance',
  'family_member',
  'family_condition',
  'entity_file',
  'injury',
  'injury_type',
  'symptom',
  'symptom_occurrence',
  'medical_equipment',
  'blood_donation',
  'patient_share',
  'invitation',
  'family_history_share',
]);

function getEntityLink(entry) {
  if (
    !entry.entity_id ||
    !LINKABLE_ENTITY_TYPES.has(entry.entity_type) ||
    entry.action === 'deleted'
  ) {
    return null;
  }
  return `/admin/models/${entry.entity_type}/${entry.entity_id}`;
}

const AuditLog = () => {
  const navigate = useNavigate();
  const { t } = useTranslation(['admin', 'common', 'shared']);
  const { formatViewerDateTime } = useDateFormat();
  const { flags, loading: flagsLoading } = useFeatureFlags();
  // A link can open the log already filtered (?user=<id>&actor=mcp)
  const [searchParams] = useSearchParams();

  // Pagination
  const [page, setPage] = useState(1);
  const [perPage] = useState(50);

  // Filters
  const [search, setSearch] = useState('');
  const [debouncedSearch, setDebouncedSearch] = useState('');
  const [dateRange, setDateRange] = useState([null, null]);
  const [actionFilter, setActionFilter] = useState(null);
  const [entityTypeFilter, setEntityTypeFilter] = useState(null);
  const [userFilter, setUserFilter] = useState(() => {
    const requested = searchParams.get('user');
    return requested && /^[1-9]\d{0,9}$/.test(requested) ? requested : null;
  });
  const [actorFilter, setActorFilter] = useState(() =>
    searchParams.get('actor') === ACTOR_MCP ? ACTOR_MCP : null
  );
  // The filter belongs to the feature: it does nothing, and is hidden, without it
  const activeActor = flags.mcp ? actorFilter : null;

  // Data
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [filters, setFilters] = useState(null);
  const [exporting, setExporting] = useState(false);

  const searchTimerRef = useRef(null);

  // Debounced search
  useEffect(() => {
    if (searchTimerRef.current) {
      clearTimeout(searchTimerRef.current);
    }
    searchTimerRef.current = setTimeout(() => {
      setDebouncedSearch(search);
    }, DEBOUNCE_MS);

    return () => {
      if (searchTimerRef.current) {
        clearTimeout(searchTimerRef.current);
      }
    };
  }, [search]);

  // Reset page when filters change
  useEffect(() => {
    setPage(1);
  }, [
    debouncedSearch,
    actionFilter,
    entityTypeFilter,
    userFilter,
    activeActor,
    dateRange,
  ]);

  // Fetch filters on mount
  useEffect(() => {
    const fetchFilters = async () => {
      try {
        const response = await adminApiService.getActivityLogFilters();
        setFilters(response);
      } catch (err) {
        logger.error('audit_log_filters_error', 'Failed to load filters', {
          component: 'AuditLog',
          error: err.message,
        });
      }
    };
    fetchFilters();
  }, []);

  const buildFilterParams = useCallback(() => {
    const params = {};
    if (debouncedSearch) params.search = debouncedSearch;
    if (actionFilter) params.action = actionFilter;
    if (entityTypeFilter) params.entity_type = entityTypeFilter;
    if (userFilter) params.user_id = userFilter;
    if (activeActor) params.actor_type = activeActor;
    if (dateRange[0]) params.start_date = dateRange[0].toISOString();
    if (dateRange[1]) params.end_date = dateRange[1].toISOString();
    return params;
  }, [
    debouncedSearch,
    actionFilter,
    entityTypeFilter,
    userFilter,
    activeActor,
    dateRange,
  ]);

  // Fetch data
  const fetchData = useCallback(async () => {
    setLoading(true);
    setError(null);

    try {
      const params = { page, per_page: perPage, ...buildFilterParams() };
      const response = await adminApiService.getActivityLog(params);
      setData(response);
    } catch (err) {
      setError(err.message || 'Failed to load activity log');
      logger.error('audit_log_fetch_error', 'Failed to fetch activity log', {
        component: 'AuditLog',
        error: err.message,
      });
    } finally {
      setLoading(false);
    }
  }, [page, perPage, buildFilterParams]);

  // Not before the flags are known, or a filtered link would first show everything
  useEffect(() => {
    if (!flagsLoading) fetchData();
  }, [fetchData, flagsLoading]);

  const handleExport = async () => {
    setExporting(true);
    try {
      const blob = await adminApiService.exportActivityLog(buildFilterParams());
      downloadBlob(blob, 'audit_log_export.csv');
    } catch (err) {
      logger.error('audit_log_export_error', 'Failed to export activity log', {
        component: 'AuditLog',
        error: err.message,
      });
    } finally {
      setExporting(false);
    }
  };

  const handleClearFilters = () => {
    setSearch('');
    setDebouncedSearch('');
    setActionFilter(null);
    setEntityTypeFilter(null);
    setUserFilter(null);
    setActorFilter(null);
    setDateRange([null, null]);
    setPage(1);
  };

  const hasActiveFilters =
    debouncedSearch ||
    actionFilter ||
    entityTypeFilter ||
    userFilter ||
    activeActor ||
    dateRange[0] ||
    dateRange[1];

  const actionLabel = (action, fallback = action) =>
    t(`auditLog.actions.${action}`, { defaultValue: fallback });
  const actionOptions =
    filters?.actions?.map(a => ({
      value: a.value,
      label: actionLabel(a.value, a.label),
    })) || [];
  const entityTypeOptions = filters?.entity_types || [];
  const userOptions =
    filters?.users?.map(u => ({
      value: String(u.value),
      label: u.label,
    })) || [];

  return (
    <AdminLayout>
      <Stack gap="lg">
        {/* Header */}
        <Card shadow="sm" p="xl" withBorder>
          <Group justify="space-between" align="flex-start">
            <div>
              <Group align="center" mb="xs">
                <ThemeIcon
                  size="xl"
                  variant="light"
                  color="blue"
                  aria-hidden="true"
                >
                  <IconFileText size={24} />
                </ThemeIcon>
                <Title order={2}>
                  {t('shared:labels.auditLog', 'Audit Log')}
                </Title>
              </Group>
              <Text c="dimmed" size="md">
                {t(
                  'auditLog.subtitle',
                  'Complete activity trail for compliance and auditing'
                )}
              </Text>
            </div>
            <Group>
              <Button
                leftSection={<IconRefresh size={16} />}
                variant="light"
                onClick={fetchData}
                loading={loading}
              >
                {t('common:buttons.refresh', 'Refresh')}
              </Button>
              <Button
                leftSection={<IconDownload size={16} />}
                onClick={handleExport}
                loading={exporting}
              >
                {t('shared:labels.exportCsv', 'Export CSV')}
              </Button>
            </Group>
          </Group>
        </Card>

        {/* Filters */}
        <Paper shadow="xs" p="md" withBorder>
          <Stack gap="sm">
            <Group grow align="flex-end">
              <TextInput
                placeholder={t(
                  'auditLog.searchPlaceholder',
                  'Search descriptions...'
                )}
                leftSection={<IconSearch size={16} />}
                value={search}
                onChange={e => setSearch(e.currentTarget.value)}
                aria-label={t(
                  'auditLog.searchAriaLabel',
                  'Search activity log'
                )}
              />
              <DatePickerInput
                type="range"
                placeholder={t('auditLog.dateRange', 'Date range')}
                value={dateRange}
                onChange={setDateRange}
                clearable
                aria-label={t(
                  'auditLog.filterByDateRange',
                  'Filter by date range'
                )}
              />
            </Group>
            <Group grow align="flex-end">
              <Select
                placeholder={t('auditLog.actionFilter', 'Action')}
                data={actionOptions}
                value={actionFilter}
                onChange={setActionFilter}
                clearable
                searchable
                aria-label={t('auditLog.filterByAction', 'Filter by action')}
              />
              <Select
                placeholder={t('auditLog.entityTypeFilter', 'Entity Type')}
                data={entityTypeOptions}
                value={entityTypeFilter}
                onChange={setEntityTypeFilter}
                clearable
                searchable
                aria-label={t(
                  'auditLog.filterByEntityType',
                  'Filter by entity type'
                )}
              />
              <Select
                placeholder={t('shared:labels.user', 'User')}
                data={userOptions}
                value={userFilter}
                onChange={setUserFilter}
                clearable
                searchable
                aria-label={t('auditLog.filterByUser', 'Filter by user')}
              />
              {flags.mcp && (
                <Select
                  placeholder={t('auditLog.actorFilter', 'Who acted')}
                  data={[
                    {
                      value: ACTOR_MCP,
                      label: t('auditLog.actorMcp', 'AI agents only (MCP)'),
                    },
                  ]}
                  value={actorFilter}
                  onChange={setActorFilter}
                  clearable
                  aria-label={t(
                    'auditLog.filterByActor',
                    'Filter by who acted'
                  )}
                />
              )}
              {hasActiveFilters && (
                <Button
                  variant="subtle"
                  color="gray"
                  leftSection={<IconFilterOff size={16} />}
                  onClick={handleClearFilters}
                >
                  {t('shared:labels.clearFilters', 'Clear Filters')}
                </Button>
              )}
            </Group>
          </Stack>
        </Paper>

        {/* Results Info */}
        {data && !loading && (
          <Text size="sm" c="dimmed">
            {t(
              'auditLog.showingResults',
              'Showing {{shown}} of {{total}} results',
              { shown: data.items?.length || 0, total: data.total || 0 }
            )}
            {data.total_pages > 1 &&
              ` (${t('auditLog.pageInfo', 'page {{page}} of {{totalPages}}', { page: data.page, totalPages: data.total_pages })})`}
          </Text>
        )}

        {/* Error State */}
        {error && (
          <Alert
            icon={<IconAlertCircle size={16} />}
            title={t('auditLog.errorLoading', 'Error loading audit log')}
            color="red"
          >
            {error}
            <Button variant="subtle" size="xs" mt="xs" onClick={fetchData}>
              {t('shared:labels.retry', 'Retry')}
            </Button>
          </Alert>
        )}

        {/* Loading State */}
        {loading && !data && (
          <Center py="xl">
            <Stack align="center">
              <Loader size="lg" />
              <Text c="dimmed">
                {t('auditLog.loading', 'Loading audit log...')}
              </Text>
            </Stack>
          </Center>
        )}

        {/* Data Table */}
        {data && (
          <Paper shadow="xs" withBorder style={{ position: 'relative' }}>
            {loading && data && (
              <Center
                style={{
                  position: 'absolute',
                  top: 0,
                  left: 0,
                  right: 0,
                  bottom: 0,
                  background: 'rgba(255,255,255,0.7)',
                  zIndex: 10,
                }}
              >
                <Loader size="sm" />
              </Center>
            )}
            <ScrollArea>
              <Table striped highlightOnHover aria-label="Activity log entries">
                <Table.Thead>
                  <Table.Tr>
                    <Table.Th>
                      {t('auditLog.tableHeaders.timestamp', 'Timestamp')}
                    </Table.Th>
                    <Table.Th>{t('shared:labels.user', 'User')}</Table.Th>
                    <Table.Th>
                      {t('auditLog.tableHeaders.action', 'Action')}
                    </Table.Th>
                    <Table.Th>
                      {t('auditLog.tableHeaders.entityType', 'Entity Type')}
                    </Table.Th>
                    <Table.Th>
                      {t('shared:labels.description', 'Description')}
                    </Table.Th>
                    <Table.Th>
                      {t('auditLog.tableHeaders.device', 'Device')}
                    </Table.Th>
                    <Table.Th>
                      {t('auditLog.tableHeaders.recordId', 'Record ID')}
                    </Table.Th>
                  </Table.Tr>
                </Table.Thead>
                <Table.Tbody>
                  {data.items?.length > 0 ? (
                    data.items.map(entry => {
                      const link = getEntityLink(entry);
                      const description =
                        lockoutEndText(t, entry) ?? entry.description;
                      return (
                        <Table.Tr
                          key={entry.id}
                          style={link ? { cursor: 'pointer' } : undefined}
                          onClick={link ? () => navigate(link) : undefined}
                          onKeyDown={
                            link
                              ? e => {
                                  if (e.key === 'Enter') {
                                    e.preventDefault();
                                    navigate(link);
                                  }
                                }
                              : undefined
                          }
                          tabIndex={link ? 0 : undefined}
                        >
                          <Table.Td style={{ whiteSpace: 'nowrap' }}>
                            <Text size="sm">
                              {entry.timestamp
                                ? formatViewerDateTime(entry.timestamp)
                                : '-'}
                            </Text>
                          </Table.Td>
                          <Table.Td style={{ maxWidth: 240 }}>
                            <Text size="sm">
                              {entry.action === 'login_failed' && !entry.user_id
                                ? t('auditLog.unknownUser')
                                : entry.username ||
                                  t('auditLog.system', 'System')}
                            </Text>
                            <AgentLabel entry={entry} />
                          </Table.Td>
                          <Table.Td>
                            {entry.action === 'login_failed' ? (
                              <FailedSignInLabel
                                reason={entry.failure_reason}
                              />
                            ) : (
                              <Badge
                                variant="light"
                                color={ACTION_COLORS[entry.action] || 'gray'}
                                size="sm"
                              >
                                {actionLabel(entry.action)}
                              </Badge>
                            )}
                          </Table.Td>
                          <Table.Td>
                            <Text size="sm">{entry.entity_type_display}</Text>
                          </Table.Td>
                          <Table.Td style={{ maxWidth: 300 }}>
                            <Tooltip
                              label={description}
                              disabled={description.length <= 60}
                              multiline
                              w={300}
                            >
                              <Text size="sm" lineClamp={1}>
                                {description}
                              </Text>
                            </Tooltip>
                          </Table.Td>
                          <Table.Td>
                            <DeviceLabel
                              userAgent={entry.user_agent}
                              agent={entry.actor_type === ACTOR_MCP}
                            />
                          </Table.Td>
                          <Table.Td>
                            {link ? (
                              <Tooltip
                                label={t(
                                  'auditLog.viewRecord',
                                  'View {{type}} record',
                                  { type: entry.entity_type_display }
                                )}
                              >
                                <ActionIcon
                                  variant="subtle"
                                  size="sm"
                                  color="blue"
                                  onClick={e => {
                                    e.stopPropagation();
                                    navigate(link);
                                  }}
                                  aria-label={t(
                                    'auditLog.viewRecordAriaLabel',
                                    'View {{type}} #{{id}}',
                                    {
                                      type: entry.entity_type_display,
                                      id: entry.entity_id,
                                    }
                                  )}
                                >
                                  <IconExternalLink size={14} />
                                </ActionIcon>
                              </Tooltip>
                            ) : (
                              <Text size="sm" c="dimmed">
                                {entry.entity_id || '-'}
                              </Text>
                            )}
                          </Table.Td>
                        </Table.Tr>
                      );
                    })
                  ) : (
                    <Table.Tr>
                      <Table.Td colSpan={7}>
                        <Center py="xl">
                          <Stack align="center">
                            <ThemeIcon size="xl" variant="light" color="gray">
                              <IconFileText size={24} />
                            </ThemeIcon>
                            <Text c="dimmed" size="sm">
                              {t('auditLog.noLogs', 'No activity logs found')}
                            </Text>
                          </Stack>
                        </Center>
                      </Table.Td>
                    </Table.Tr>
                  )}
                </Table.Tbody>
              </Table>
            </ScrollArea>
          </Paper>
        )}

        {/* Pagination */}
        {data && data.total_pages > 1 && (
          <Center>
            <Pagination
              value={page}
              onChange={setPage}
              total={data.total_pages}
              siblings={1}
              boundaries={1}
            />
          </Center>
        )}
      </Stack>
    </AdminLayout>
  );
};

export default AuditLog;
