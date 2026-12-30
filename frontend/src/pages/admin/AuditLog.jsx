import { useState, useEffect, useCallback, useRef } from 'react';
import { useLocation, useNavigate, useSearchParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import {
  ActionIcon,
  Badge,
  Card,
  Paper,
  Group,
  Stack,
  Text,
  Title,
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
import { notifications } from '@mantine/notifications';
import { DatePickerInput } from '@mantine/dates';
import dayjs from 'dayjs';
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
import TruncatedText from '../../components/shared/TruncatedText';
import DeviceLabel from '../../components/admin/DeviceLabel';
import AuditActionLabel from '../../components/admin/auditLog/AuditActionLabel';
import AuditRecordDialog from '../../components/admin/auditLog/AuditRecordDialog';
import {
  auditActionLabel,
  auditDescription,
  auditUserName,
  getEntityLink,
} from '../../components/admin/auditLog/auditEntry';
import { readAuditReturn } from '../../components/admin/auditLog/auditReturn';
import { adminApiService } from '../../services/api/adminApi';
import { useDateFormat } from '../../hooks/useDateFormat';
import { useFeatureFlags } from '../../hooks/useFeatureFlags';
import { downloadBlob } from '../../utils/downloadUtils';
import logger from '../../services/logger';

const DEBOUNCE_MS = 300;

// Ten characters, to hold the Action column open for that much of a badge
const ACTION_WIDTH_SAMPLE = 'DOWNLOADED';

const AuditLog = () => {
  const navigate = useNavigate();
  const { t } = useTranslation(['admin', 'common', 'shared']);
  const { formatViewerDateTime } = useDateFormat();
  const { flags, loading: flagsLoading } = useFeatureFlags();
  // A link can open the log already filtered (?user=<id>&actor=mcp)
  const [searchParams] = useSearchParams();
  const location = useLocation();
  // Where the reader left off, when coming back from a record opened from here
  const [restore] = useState(() => readAuditReturn(location.state));

  // Pagination
  const [page, setPage] = useState(restore?.page ?? 1);
  const [perPage] = useState(50);

  // Filters
  const [search, setSearch] = useState(restore?.search ?? '');
  const [debouncedSearch, setDebouncedSearch] = useState(restore?.search ?? '');
  const [dateRange, setDateRange] = useState(
    restore?.dateRange ?? [null, null]
  );
  const [actionFilter, setActionFilter] = useState(
    restore?.actionFilter ?? null
  );
  const [entityTypeFilter, setEntityTypeFilter] = useState(
    restore?.entityTypeFilter ?? null
  );
  const [userFilter, setUserFilter] = useState(() => {
    if (restore) return restore.userFilter;
    const requested = searchParams.get('user');
    return requested && /^[1-9]\d{0,9}$/.test(requested) ? requested : null;
  });
  const [actorFilter, setActorFilter] = useState(() => {
    if (restore) return restore.actorFilter;
    return searchParams.get('actor') === ACTOR_MCP ? ACTOR_MCP : null;
  });
  // The filter belongs to the feature: it does nothing, and is hidden, without it
  const activeActor = flags.mcp ? actorFilter : null;

  // Data
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [filters, setFilters] = useState(null);
  const [exporting, setExporting] = useState(false);

  // The entry stays set while the dialog closes, so it does not empty first
  const [selectedEntry, setSelectedEntry] = useState(null);
  const [dialogOpened, setDialogOpened] = useState(false);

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

  // Back to the first page when a filter is changed, but not merely because the
  // log has just opened, which would lose a restored page
  const filterKey = JSON.stringify([
    debouncedSearch,
    actionFilter,
    entityTypeFilter,
    userFilter,
    actorFilter,
    dateRange,
  ]);
  const lastFilterKey = useRef(filterKey);
  useEffect(() => {
    if (lastFilterKey.current === filterKey) return;
    lastFilterKey.current = filterKey;
    setPage(1);
  }, [filterKey]);

  // The position is used once, so that a later reload does not bring it back
  const positionCleared = useRef(false);
  useEffect(() => {
    if (!restore || positionCleared.current) return;
    positionCleared.current = true;
    navigate(location.pathname + location.search, { replace: true });
  }, [restore, location, navigate]);

  // Reopen the entry the record was opened from, unless a row has been picked
  // while it was still loading
  const rowPicked = useRef(false);
  useEffect(() => {
    if (!restore?.entryId) return undefined;
    let current = true;
    adminApiService
      .getActivityLogEntry(restore.entryId)
      .then(entry => {
        if (!current || rowPicked.current) return;
        setSelectedEntry(entry);
        setDialogOpened(true);
      })
      .catch(err => {
        if (!current || rowPicked.current) return;
        logger.error('audit_log_reopen_error', {
          message: 'Failed to reopen audit entry',
          component: 'AuditLog',
          error: err.message,
        });
        notifications.show({
          color: 'red',
          message: t(
            'auditLog.dialog.reopenError',
            'The audit record could not be reopened.'
          ),
        });
      });
    return () => {
      current = false;
    };
  }, [restore]); // eslint-disable-line react-hooks/exhaustive-deps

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
    // The picker gives days as YYYY-MM-DD. The range runs from the start of the
    // first to the end of the last in the reader's zone, as the times are shown
    if (dateRange[0]) {
      params.start_date = dayjs(dateRange[0]).startOf('day').toISOString();
    }
    if (dateRange[1]) {
      params.end_date = dayjs(dateRange[1]).endOf('day').toISOString();
    }
    return params;
  }, [
    debouncedSearch,
    actionFilter,
    entityTypeFilter,
    userFilter,
    activeActor,
    dateRange,
  ]);

  // Fetch data. Answers can arrive out of order, so only the latest one counts
  const latestRequest = useRef(0);
  const fetchData = useCallback(async () => {
    const request = ++latestRequest.current;
    setLoading(true);
    setError(null);

    try {
      const params = { page, per_page: perPage, ...buildFilterParams() };
      const response = await adminApiService.getActivityLog(params);
      if (request === latestRequest.current) setData(response);
    } catch (err) {
      if (request === latestRequest.current) {
        setError(err.message || 'Failed to load activity log');
      }
      logger.error('audit_log_fetch_error', 'Failed to fetch activity log', {
        component: 'AuditLog',
        error: err.message,
      });
    } finally {
      if (request === latestRequest.current) setLoading(false);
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

  const openEntry = entry => {
    rowPicked.current = true;
    setSelectedEntry(entry);
    setDialogOpened(true);
  };

  // With an entryId, the way back reopens that entry's dialog
  const openRecord = (link, entryId = null) => {
    const state = {
      auditReturn: {
        // A search not applied yet belongs with the first page of its results
        page: search === debouncedSearch ? page : 1,
        search,
        dateRange,
        actionFilter,
        entityTypeFilter,
        userFilter,
        actorFilter,
        entryId,
      },
    };
    // Kept on this history entry too, for the browser's own Back button
    navigate(location.pathname + location.search, { replace: true, state });
    navigate(link, { state });
  };

  const actionOptions =
    filters?.actions?.map(a => ({
      value: a.value,
      label: auditActionLabel(t, a.value, a.label),
    })) || [];
  const entityTypeOptions = filters?.entity_types || [];
  const entityTypeLabels = Object.fromEntries(
    entityTypeOptions.map(option => [option.value, option.label])
  );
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
                      {/* Never seen. A real badge, not a fixed width, so it is
                          measured at whatever size the browser draws text */}
                      <Badge
                        size="sm"
                        miw="max-content"
                        aria-hidden="true"
                        style={{
                          display: 'flex',
                          height: 0,
                          border: 0,
                          visibility: 'hidden',
                        }}
                      >
                        {ACTION_WIDTH_SAMPLE}
                      </Badge>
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
                      return (
                        <Table.Tr
                          key={entry.id}
                          style={{ cursor: 'pointer' }}
                          onClick={() => openEntry(entry)}
                          onKeyDown={e => {
                            // Keys pressed on the link icon are the icon's own
                            if (e.target !== e.currentTarget) return;
                            if (e.key === 'Enter' || e.key === ' ') {
                              e.preventDefault();
                              openEntry(entry);
                            }
                          }}
                          tabIndex={0}
                        >
                          <Table.Td style={{ whiteSpace: 'nowrap' }}>
                            <Text size="sm">
                              {entry.timestamp
                                ? formatViewerDateTime(entry.timestamp)
                                : '-'}
                            </Text>
                          </Table.Td>
                          <Table.Td style={{ maxWidth: 240 }}>
                            <Text size="sm">{auditUserName(t, entry)}</Text>
                            <AgentLabel entry={entry} />
                          </Table.Td>
                          <Table.Td>
                            <AuditActionLabel entry={entry} />
                          </Table.Td>
                          <Table.Td>
                            <Text size="sm">{entry.entity_type_display}</Text>
                          </Table.Td>
                          <Table.Td style={{ maxWidth: 300 }}>
                            <TruncatedText text={auditDescription(t, entry)} />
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
                                    openRecord(link);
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

        <AuditRecordDialog
          opened={dialogOpened}
          entry={selectedEntry}
          onClose={() => setDialogOpened(false)}
          onOpenRecord={link => openRecord(link, selectedEntry.id)}
          entityTypeLabels={entityTypeLabels}
        />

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
