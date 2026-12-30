/**
 * TestComponentTrendsPanel component
 * Slide-out panel that displays historical trend data for a specific lab test component
 * Shows chart, statistics, and historical data table
 */

import React, { useState, useEffect, useCallback } from 'react';
import {
  Drawer,
  Stack,
  Group,
  Text,
  Title,
  Tabs,
  Alert,
  Paper,
  Badge,
  LoadingOverlay,
  Divider,
  Box,
  Skeleton,
  ActionIcon,
  Tooltip,
  Select,
} from '@mantine/core';
import {
  IconTrendingUp,
  IconTrendingDown,
  IconMinus,
  IconChartLine,
  IconTable,
  IconAlertCircle,
  IconDownload,
  IconCalendar,
  IconRefresh,
  IconFilter,
} from '@tabler/icons-react';
import { notifications } from '@mantine/notifications';
import { useTranslation } from 'react-i18next';
import {
  labTestComponentApi,
  TrendResponse,
  TrendDataPoint,
  LabTestComponent,
} from '../../../services/api/labTestComponentApi';
import { getQualitativeDisplayName } from '../../../constants/labCategories';
import logger from '../../../services/logger';
import { getUserFriendlyError } from '../../../constants/errorMessages';
import { timezoneService } from '../../../services/timezoneService';
import {
  formatDateInputChange,
  parseDateInput,
} from '../../../utils/dateUtils';
import { useDateFormat } from '../../../hooks/useDateFormat';
import TestComponentTrendChart from './TestComponentTrendChart';
import TestComponentTrendTable from './TestComponentTrendTable';
import TestComponentEditModal from './TestComponentEditModal';

interface TestComponentTrendsPanelProps {
  opened: boolean;
  onClose: () => void;
  testName: string | null;
  // `null` falls through to the backend's legacy merged-across-units path.
  unit?: string | null;
  patientId: number;
  // Called after a successful edit or delete so the owning component list
  // (which this panel doesn't itself hold) can refresh — otherwise the
  // parent view keeps showing the old value/row until manually refreshed.
  onMutate?: () => void;
  // When true, the caller has no edit access to this patient's records
  // (view-only share, or an explicit view-only display mode) — hide the
  // Edit/Delete actions entirely rather than relying on the backend alone.
  readOnly?: boolean;
  // Legacy points (point.is_legacy - #1014, #1025) have no LabTestComponent
  // row of their own to act on - the data is on the parent LabResult
  // (test_name, dates, value, labs_result, notes, ...). Editing routes to the
  // caller's existing full edit flow (LabResultFormWrapper, opened the same
  // way Labs mode opens it for a legacy component via
  // handleEditComponentFromTable); deleting routes to the caller's existing
  // delete flow (handleDeleteComponentFromTable), which owns the confirm,
  // the actual delete, and refreshing everything that needs to know about it
  // (patientComponents, labResults, file counts) - this panel only refreshes
  // its own trend data and patientComponents via onMutate, so it can't safely
  // do a legacy delete on its own. Edit/Delete are hidden for legacy points
  // when the matching callback isn't provided, rather than falling back to a
  // second, smaller editor/deleter that only knows about one field.
  onEditLegacyResult?: (_point: TrendDataPoint) => void;
  // Resolves to whether the delete actually happened (false for a cancelled
  // confirm or a failed request), so this panel knows whether to reload its
  // own trend data - otherwise a successfully deleted legacy point would
  // keep showing in the chart/table until the drawer is closed and reopened.
  onDeleteLegacyResult?: (
    _point: TrendDataPoint
  ) => boolean | Promise<boolean>;
}

const TestComponentTrendsPanel: React.FC<TestComponentTrendsPanelProps> = ({
  opened,
  onClose,
  testName,
  unit = null,
  patientId,
  onMutate,
  readOnly = false,
  onEditLegacyResult,
  onDeleteLegacyResult,
}) => {
  const { t } = useTranslation(['medical', 'shared']);
  const [trendData, setTrendData] = useState<TrendResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<string>('chart');
  const [timeRange, setTimeRange] = useState<string>('all');
  const [actionLoadingId, setActionLoadingId] = useState<number | null>(null);
  const [editingComponent, setEditingComponent] =
    useState<LabTestComponent | null>(null);
  const [editModalOpen, setEditModalOpen] = useState(false);
  const { formatDate: formatPreferredDate } = useDateFormat();

  const getDateRangeFromSelection = (
    range: string
  ): { dateFrom?: string; dateTo?: string } => {
    const today = parseDateInput(timezoneService.getTodayKey()) as Date;
    const formatDate = (date: Date) => formatDateInputChange(date);

    if (range === 'all') {
      return {};
    }

    const dateTo = formatDate(today);
    let dateFrom: Date;

    switch (range) {
      case '3months':
        dateFrom = new Date(today);
        dateFrom.setMonth(today.getMonth() - 3);
        return { dateFrom: formatDate(dateFrom), dateTo };
      case '6months':
        dateFrom = new Date(today);
        dateFrom.setMonth(today.getMonth() - 6);
        return { dateFrom: formatDate(dateFrom), dateTo };
      case 'year':
        dateFrom = new Date(today);
        dateFrom.setFullYear(today.getFullYear() - 1);
        return { dateFrom: formatDate(dateFrom), dateTo };
      case '2years':
        dateFrom = new Date(today);
        dateFrom.setFullYear(today.getFullYear() - 2);
        return { dateFrom: formatDate(dateFrom), dateTo };
      case '5years':
        dateFrom = new Date(today);
        dateFrom.setFullYear(today.getFullYear() - 5);
        return { dateFrom: formatDate(dateFrom), dateTo };
      default:
        return {};
    }
  };

  const loadTrendData = useCallback(async () => {
    if (!testName || !patientId) return;

    setLoading(true);
    setError(null);

    try {
      const dateRange = getDateRangeFromSelection(timeRange);

      const response = await labTestComponentApi.getTrendsByPatientAndTest(
        patientId,
        testName,
        {
          dateFrom: dateRange.dateFrom,
          dateTo: dateRange.dateTo,
          limit: 100,
          unit,
        }
      );

      setTrendData(response);

      logger.info('test_component_trends_loaded', {
        message: 'Test component trends loaded successfully',
        testName,
        patientId,
        timeRange,
        dataPointCount: response.data_points.length,
        component: 'TestComponentTrendsPanel',
      });
    } catch (error: any) {
      const errorMessage = error?.message || 'Failed to load trend data';
      setError(errorMessage);

      logger.error('test_component_trends_error', {
        message: 'Error loading test component trends',
        testName,
        patientId,
        error: errorMessage,
        component: 'TestComponentTrendsPanel',
      });

      notifications.show({
        title: 'Error Loading Trends',
        message: errorMessage,
        color: 'red',
        autoClose: 5000,
      });
    } finally {
      setLoading(false);
    }
  }, [testName, unit, patientId, timeRange]);

  useEffect(() => {
    if (opened && testName) {
      // Defer data loading slightly to allow drawer to render first
      // This prevents the main thread from being blocked during the drawer animation
      const timeoutId = setTimeout(() => {
        loadTrendData();
      }, 100);

      return () => clearTimeout(timeoutId);
    }
  }, [opened, testName, loadTrendData]);

  const handleEditPoint = useCallback(async (point: TrendDataPoint) => {
    // Legacy points (any result_type - #1014, #1025) have no underlying
    // LabTestComponent row - the data lives on the parent LabResult, so
    // editing means opening the full lab result edit form rather than the
    // component editor. The caller supplies that, the same way Labs mode
    // already does for a legacy component. Close this drawer first: the full
    // edit form is a separate flow this panel has no visibility into, so it
    // can't reload trendData when that save completes - better to close than
    // to risk showing stale data behind/under the edit modal.
    if (point.is_legacy) {
      onClose();
      onEditLegacyResult?.(point);
      return;
    }
    setActionLoadingId(point.id);
    try {
      const fullComponent = await labTestComponentApi.getComponent(point.id);
      setEditingComponent(fullComponent);
      setEditModalOpen(true);
    } catch (error: any) {
      notifications.show({
        title: t('shared:labels.error', 'Error'),
        message: t('labresults:testComponents.errorLoading', 'Error loading tests'),
        color: 'red',
      });
      logger.error('test_component_trend_edit_load_error', {
        message: 'Error loading test component for edit',
        componentId: point.id,
        error: error?.message,
        component: 'TestComponentTrendsPanel',
      });
    } finally {
      setActionLoadingId(null);
    }
  }, [t, onEditLegacyResult, onClose]);

  const handleEditSubmit = useCallback(
    async (updatedData: Partial<LabTestComponent>) => {
      if (!editingComponent?.id) return;
      try {
        await labTestComponentApi.update(
          editingComponent.id,
          updatedData,
          patientId
        );
        notifications.show({
          title: t('shared:labels.success', 'Success'),
          message: t('common:messages.updateSuccess', 'Updated successfully'),
          color: 'green',
        });
        setEditModalOpen(false);
        setEditingComponent(null);
        loadTrendData();
        onMutate?.();
      } catch (error: any) {
        notifications.show({
          title: t('shared:labels.updateFailed', 'Update Failed'),
          message: getUserFriendlyError(error, 'save'),
          color: 'red',
        });
        logger.error('test_component_trend_edit_save_error', {
          message: 'Error updating test component from trend panel',
          componentId: editingComponent.id,
          error: error?.message,
          component: 'TestComponentTrendsPanel',
        });
      }
    },
    [editingComponent, patientId, loadTrendData, onMutate, t]
  );

  const handleDeletePoint = useCallback(async (point: TrendDataPoint) => {
    // Legacy points (#1014, #1025) have no underlying LabTestComponent row -
    // the whole LabResult IS the data point. Deleting it needs to refresh
    // more than this panel can see (patientComponents, labResults, file
    // counts - see the prop doc above), so it's fully delegated to the
    // caller's own delete flow, confirm included, rather than confirming
    // here and only partially cleaning up.
    if (point.is_legacy) {
      const deleted = await onDeleteLegacyResult?.(point);
      if (deleted) {
        loadTrendData();
        onMutate?.();
      }
      return;
    }
    if (
      !window.confirm(
        t(
          'labresults:testComponents.confirmDelete',
          'Are you sure you want to delete this test result? This action cannot be undone.'
        )
      )
    ) {
      return;
    }
    setActionLoadingId(point.id);
    try {
      await labTestComponentApi.delete(point.id, patientId);
      notifications.show({
        title: t('shared:labels.success', 'Success'),
        message: t('labresults:testComponents.notifications.componentDeleted', 'Component deleted'),
        color: 'green',
      });
      loadTrendData();
      onMutate?.();
    } catch (error: any) {
      notifications.show({
        title: t('shared:labels.error', 'Error'),
        message: t('shared:labels.deleteFailed', 'Delete Failed'),
        color: 'red',
      });
      logger.error('test_component_trend_delete_error', {
        message: 'Error deleting test component from trend panel',
        componentId: point.id,
        error: error?.message,
        component: 'TestComponentTrendsPanel',
      });
    } finally {
      setActionLoadingId(null);
    }
  }, [patientId, loadTrendData, onMutate, t, onDeleteLegacyResult]);

  // Readings the server counts as neither normal nor abnormal: no status, or
  // an inconclusive one.
  const noStatusCount = trendData
    ? trendData.statistics.count -
      trendData.statistics.normal_count -
      trendData.statistics.abnormal_count
    : 0;

  const getTrendIcon = () => {
    if (!trendData) return <IconMinus size={18} />;

    switch (trendData.statistics.trend_direction) {
      case 'increasing':
      case 'worsening':
        return <IconTrendingUp size={18} />;
      case 'decreasing':
      case 'improving':
        return <IconTrendingDown size={18} />;
      default:
        return <IconMinus size={18} />;
    }
  };

  const getTrendColor = () => {
    if (!trendData) return 'gray';

    switch (trendData.statistics.trend_direction) {
      case 'increasing':
        return 'blue';
      case 'decreasing':
        return 'orange';
      case 'worsening':
        return 'red';
      case 'improving':
        return 'green';
      default:
        return 'gray';
    }
  };

  const getTrendLabel = () => {
    if (!trendData) return 'Stable';

    switch (trendData.statistics.trend_direction) {
      case 'increasing':
        return 'Increasing';
      case 'decreasing':
        return 'Decreasing';
      case 'worsening':
        return 'Worsening';
      case 'improving':
        return 'Improving';
      default:
        return 'Stable';
    }
  };

  const getTimeRangeLabel = (range: string): string => {
    switch (range) {
      case 'all':
        return 'All Dates';
      case '3months':
        return 'Past 3 Months';
      case '6months':
        return 'Past 6 Months';
      case 'year':
        return 'Past Year';
      case '2years':
        return 'Past 2 Years';
      case '5years':
        return 'Past 5 Years';
      default:
        return 'All Dates';
    }
  };

  const handleExport = () => {
    if (!trendData) return;

    try {
      // Create CSV content
      const isQualitative = trendData.result_type === 'qualitative';
      const isTextual = trendData.result_type === 'textual';
      const isStatusOnly = trendData.result_type === 'status_only';
      const headers = isQualitative || isStatusOnly
        ? ['Date', 'Result', 'Status', 'Lab Result']
        : isTextual
          ? ['Date', 'Result Text', 'Status', 'Lab Result']
          : ['Date', 'Value', 'Unit', 'Status', 'Reference Range', 'Lab Result'];
      const rows = trendData.data_points.map(point => {
        const date =
          point.recorded_date || timezoneService.getDateKey(point.created_at);

        if (isQualitative || isStatusOnly) {
          return [
            date,
            (isStatusOnly ? point.status : point.qualitative_value) || '',
            point.status || '',
            point.lab_result.test_name,
          ];
        }

        if (isTextual) {
          return [
            date,
            point.textual_value || '',
            point.status || '',
            point.lab_result.test_name,
          ];
        }

        const refRange =
          point.ref_range_text ||
          (point.ref_range_min !== null && point.ref_range_max !== null
            ? `${point.ref_range_min} - ${point.ref_range_max}`
            : 'Not specified');

        return [
          date,
          String(point.value ?? ''),
          point.unit || '',
          point.status || '',
          refRange,
          point.lab_result.test_name,
        ];
      });

      // Build CSV string
      const titleLabel = unit
        ? `${trendData.test_name} (${unit})`
        : trendData.test_name;
      const csvContent = [
        // Title row
        [`Test Component Trend Data: ${titleLabel}`],
        [`Export Date: ${formatPreferredDate(new Date())}`],
        [''],
        // Statistics
        ['Summary Statistics'],
        ['Count', trendData.statistics.count.toString()],
        ...((isQualitative || isStatusOnly) && trendData.statistics.qualitative_summary
          ? Object.entries(trendData.statistics.qualitative_summary).map(
              ([val, cnt]) => [val, String(cnt)]
            )
          : isTextual
            ? []
            : [
                ['Latest', trendData.statistics.latest?.toFixed(2) || 'N/A'],
                ['Average', trendData.statistics.average?.toFixed(2) || 'N/A'],
                ['Min', trendData.statistics.min?.toFixed(2) || 'N/A'],
                ['Max', trendData.statistics.max?.toFixed(2) || 'N/A'],
                ['Std Dev', trendData.statistics.std_dev?.toFixed(2) || 'N/A'],
              ]),
        ['Trend Direction', trendData.statistics.trend_direction],
        ['Normal Count', trendData.statistics.normal_count.toString()],
        ['Abnormal Count', trendData.statistics.abnormal_count.toString()],
        [''],
        // Data table
        headers,
        ...rows,
      ]
        .map(row => row.map(cell => `"${cell}"`).join(','))
        .join('\n');

      // Create blob and download
      const blob = new Blob([csvContent], { type: 'text/csv;charset=utf-8;' });
      const link = document.createElement('a');
      const url = URL.createObjectURL(blob);

      link.setAttribute('href', url);
      // Include unit in the filename so same-named tests in different units
      // (e.g. Calcium mg/L vs mmol/L) don't collide on export.
      const unitSlug = unit
        ? `_${unit.replace(/[^A-Za-z0-9]+/g, '_').replace(/^_+|_+$/g, '')}`
        : '';
      const datePart = timezoneService.getTodayKey();
      link.setAttribute(
        'download',
        `trend_${trendData.test_name.replace(/\s+/g, '_')}${unitSlug}_${datePart}.csv`
      );
      link.style.visibility = 'hidden';

      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);

      logger.info('test_component_trends_exported', {
        message: 'Trend data exported to CSV',
        testName,
        patientId,
        dataPointCount: trendData.data_points.length,
        component: 'TestComponentTrendsPanel',
      });

      notifications.show({
        title: 'Export Successful',
        message: `Exported ${trendData.data_points.length} data points to CSV`,
        color: 'green',
        autoClose: 3000,
      });
    } catch (error: any) {
      logger.error('test_component_trends_export_error', {
        message: 'Error exporting trend data',
        testName,
        patientId,
        error: error.message,
        component: 'TestComponentTrendsPanel',
      });

      notifications.show({
        title: 'Export Failed',
        message: 'Failed to export data. Please try again.',
        color: 'red',
        autoClose: 5000,
      });
    }
  };

  return (
    <>
    <Drawer
      opened={opened}
      onClose={onClose}
      position="right"
      size="xl"
      title={
        <Group gap="sm">
          <IconChartLine size={24} />
          <div>
            <Text fw={600} size="lg">
              {t('labresults:trends.title')}
            </Text>
            {testName && (
              <Text size="sm" c="dimmed">
                {unit ? `${testName} (${unit})` : testName}
              </Text>
            )}
          </div>
        </Group>
      }
      overlayProps={{ opacity: 0.5, blur: 4 }}
      zIndex={2500}
    >
      <Stack gap="md" style={{ position: 'relative', minHeight: '100%' }}>
        <LoadingOverlay visible={loading} overlayProps={{ blur: 2 }} />

        {/* Error State */}
        {error && (
          <Alert
            icon={<IconAlertCircle size={16} />}
            title="Error"
            color="red"
            withCloseButton
            onClose={() => setError(null)}
          >
            {error}
          </Alert>
        )}

        {/* Time Range Filter */}
        {!loading && (
          <Paper withBorder p="md" radius="md" bg="var(--color-bg-secondary)">
            <Stack gap="md">
              <Group justify="space-between" align="center">
                <Group gap="xs">
                  <IconFilter size={16} />
                  <Text fw={600} size="sm">
                    {t('labresults:trends.timeRange')}
                  </Text>
                </Group>
              </Group>

              <Select
                label="Select Time Range"
                placeholder="Choose time range"
                value={timeRange}
                onChange={value => setTimeRange(value || 'all')}
                data={[
                  { value: 'all', label: 'All Dates' },
                  { value: '3months', label: 'Past 3 Months' },
                  { value: '6months', label: 'Past 6 Months' },
                  { value: 'year', label: 'Past Year' },
                  { value: '2years', label: 'Past 2 Years' },
                  { value: '5years', label: 'Past 5 Years' },
                ]}
                leftSection={<IconCalendar size={16} />}
                size="md"
                allowDeselect={false}
                comboboxProps={{ withinPortal: true, zIndex: 3000 }}
              />

              {/* Show selected time range */}
              {timeRange !== 'all' && (
                <Paper withBorder p="sm" radius="sm" bg="blue.0">
                  <Group gap="xs" justify="center">
                    <Text size="sm" fw={600}>
                      {t('labresults:trends.showing')}
                    </Text>
                    <Badge size="lg" variant="filled">
                      {getTimeRangeLabel(timeRange)}
                    </Badge>
                  </Group>
                </Paper>
              )}
            </Stack>
          </Paper>
        )}

        {/* Statistics Summary */}
        {trendData && !loading && (
          <Paper withBorder p="md" radius="md">
            <Stack gap="md">
              <Group justify="space-between" align="center">
                <Text fw={600} size="sm">
                  {t('labresults:trends.summaryStatistics')}
                </Text>
                <Group gap="xs">
                  <Tooltip label="Refresh data">
                    <ActionIcon
                      variant="subtle"
                      onClick={loadTrendData}
                      size="sm"
                    >
                      <IconRefresh size={16} />
                    </ActionIcon>
                  </Tooltip>
                  <Tooltip label="Export to CSV">
                    <ActionIcon
                      variant="subtle"
                      onClick={handleExport}
                      size="sm"
                    >
                      <IconDownload size={16} />
                    </ActionIcon>
                  </Tooltip>
                </Group>
              </Group>

              <Divider />

              {trendData.result_type === 'textual' ? (
                <Group gap="xl">
                  <Box>
                    <Text size="xs" c="dimmed">
                      {t('labresults:trends.total')}
                    </Text>
                    <Text fw={700} size="xl">
                      {trendData.statistics.count}
                    </Text>
                  </Box>
                  <Text size="sm" c="dimmed">
                    {t('labresults:trends.textualNoStats', 'Numeric statistics are not available for textual results.')}
                  </Text>
                </Group>
              ) : (trendData.result_type === 'qualitative' ||
                  trendData.result_type === 'status_only') &&
              trendData.statistics.qualitative_summary ? (
                <Group gap="xl">
                  {Object.entries(trendData.statistics.qualitative_summary).map(
                    ([value, count]) => (
                      <Box key={value}>
                        <Text size="xs" c="dimmed">
                          {getQualitativeDisplayName(value)}
                        </Text>
                        <Text fw={700} size="xl">
                          {count as number}
                        </Text>
                      </Box>
                    )
                  )}
                  <Box>
                    <Text size="xs" c="dimmed">
                      {t('labresults:trends.total')}
                    </Text>
                    <Text fw={700} size="xl">
                      {trendData.statistics.count}
                    </Text>
                  </Box>
                </Group>
              ) : (
                <Group gap="xl">
                  <Box>
                    <Text size="xs" c="dimmed">
                      {t('labresults:trends.latest')}
                    </Text>
                    <Group gap="xs" align="baseline">
                      <Text fw={700} size="xl">
                        {trendData.statistics.latest?.toFixed(2) ?? 'N/A'}
                      </Text>
                      <Text size="sm" c="dimmed">
                        {trendData.unit}
                      </Text>
                    </Group>
                  </Box>

                  <Box>
                    <Text size="xs" c="dimmed">
                      {t('labresults:trends.average')}
                    </Text>
                    <Group gap="xs" align="baseline">
                      <Text fw={600} size="lg">
                        {trendData.statistics.average?.toFixed(2) ?? 'N/A'}
                      </Text>
                      <Text size="sm" c="dimmed">
                        {trendData.unit}
                      </Text>
                    </Group>
                  </Box>

                  <Box>
                    <Text size="xs" c="dimmed">
                      {t('labresults:trends.range')}
                    </Text>
                    <Group gap="xs" align="baseline">
                      <Text fw={600} size="sm">
                        {trendData.statistics.min?.toFixed(2)} -{' '}
                        {trendData.statistics.max?.toFixed(2)}
                      </Text>
                      <Text size="xs" c="dimmed">
                        {trendData.unit}
                      </Text>
                    </Group>
                  </Box>
                </Group>
              )}

              <Group gap="md">
                <Badge
                  leftSection={getTrendIcon()}
                  color={getTrendColor()}
                  variant="light"
                  size="lg"
                >
                  {getTrendLabel()}
                </Badge>

                <Badge variant="light" color="blue" size="lg">
                  {t('labresults:trends.dataPoints', {
                    count: trendData.statistics.count,
                  })}
                </Badge>

                {trendData.statistics.time_in_range_percent !== null &&
                  trendData.statistics.time_in_range_percent !== undefined && (
                    <Badge variant="light" color="green" size="lg">
                      {t('labresults:trends.inRange', {
                        percent:
                          trendData.statistics.time_in_range_percent.toFixed(1),
                      })}
                    </Badge>
                  )}
              </Group>

              <Group gap="sm">
                <Text size="xs" c="dimmed">
                  {t('labresults:trends.normalLabel')}{' '}
                  <Text span fw={600}>
                    {trendData.statistics.normal_count}
                  </Text>
                </Text>
                <Text size="xs" c="dimmed">
                  {'\u2022'}
                </Text>
                <Text size="xs" c="dimmed">
                  {t('labresults:trends.abnormalLabel')}{' '}
                  <Text span fw={600}>
                    {trendData.statistics.abnormal_count}
                  </Text>
                </Text>
                {trendData.result_type !== 'qualitative' &&
                  trendData.statistics.std_dev !== null &&
                  trendData.statistics.std_dev !== undefined && (
                    <>
                      <Text size="xs" c="dimmed">
                        {'\u2022'}
                      </Text>
                      <Text size="xs" c="dimmed">
                        {t('labresults:trends.stdDevLabel')}{' '}
                        <Text span fw={600}>
                          {trendData.statistics.std_dev.toFixed(2)}
                        </Text>
                      </Text>
                    </>
                  )}
              </Group>

              {noStatusCount > 0 && (
                <Text size="xs" c="dimmed">
                  {t('labresults:trends.noStatusNote', {
                    count: noStatusCount,
                  })}
                </Text>
              )}
            </Stack>
          </Paper>
        )}

        {/* Tabs for Chart and Table Views */}
        {trendData && !loading && (
          <Tabs
            value={activeTab}
            onChange={value => setActiveTab(value || 'chart')}
          >
            <Tabs.List>
              <Tabs.Tab value="chart" leftSection={<IconChartLine size={16} />}>
                {t('labresults:trends.chart')}
              </Tabs.Tab>
              <Tabs.Tab value="table" leftSection={<IconTable size={16} />}>
                {t('labresults:trends.dataTable')}
              </Tabs.Tab>
            </Tabs.List>

            <Tabs.Panel value="chart" pt="md">
              <TestComponentTrendChart trendData={trendData} />
            </Tabs.Panel>

            <Tabs.Panel value="table" pt="md">
              <TestComponentTrendTable
                trendData={trendData}
                onEdit={readOnly ? undefined : handleEditPoint}
                onDelete={readOnly ? undefined : handleDeletePoint}
                actionLoadingId={actionLoadingId}
                canEditLegacy={Boolean(onEditLegacyResult)}
                canDeleteLegacy={Boolean(onDeleteLegacyResult)}
              />
            </Tabs.Panel>
          </Tabs>
        )}

        {/* Empty State */}
        {trendData && trendData.data_points.length === 0 && !loading && (
          <Paper withBorder p="xl" radius="md" bg="var(--color-bg-secondary)">
            <Stack align="center" gap="md">
              <IconChartLine size={48} color="var(--mantine-color-gray-5)" />
              <Title order={3} c="dimmed">
                {t('labresults:trends.noData')}
              </Title>
              <Text size="sm" c="dimmed" ta="center">
                {t('labresults:trends.noDataDescription')}
              </Text>
            </Stack>
          </Paper>
        )}

        {/* Loading Skeleton */}
        {loading && !trendData && (
          <Stack gap="md">
            <Skeleton height={150} radius="md" />
            <Skeleton height={300} radius="md" />
          </Stack>
        )}
      </Stack>
    </Drawer>

    <TestComponentEditModal
      component={editingComponent}
      opened={editModalOpen}
      onClose={() => {
        setEditModalOpen(false);
        setEditingComponent(null);
      }}
      onSubmit={handleEditSubmit}
    />
    </>
  );
};

export default TestComponentTrendsPanel;
