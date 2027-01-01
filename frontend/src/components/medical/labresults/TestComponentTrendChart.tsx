/**
 * TestComponentTrendChart component
 * Displays historical trend data as a line chart with reference ranges
 * Uses Recharts for visualization
 */

import React, { useMemo } from 'react';
import {
  LineChart,
  Line,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  Legend,
  ResponsiveContainer,
  ReferenceLine,
  ReferenceArea,
  Dot,
  ScatterChart,
  Scatter,
  Cell,
} from 'recharts';
import { Paper, Stack, Text, Badge, Group } from '@mantine/core';
import { useTranslation } from 'react-i18next';
import { TrendResponse } from '../../../services/api/labTestComponentApi';
import { generateYAxisConfig } from '../../../utils/chartAxisUtils';
import { getReferenceRangeSegments } from '../../../utils/referenceRangeSegments';
import { timezoneService } from '../../../services/timezoneService';
import {
  getQualitativeDisplayName,
  getQualitativeColor,
  getStatusChartColor,
  getStatusBadgeColor,
  STATUS_SEVERITY_ORDER,
} from '../../../constants/labCategories';

/** Space left and right of the readings on the time axis. */
const ONE_DAY_MS = 86400000;

interface TestComponentTrendChartProps {
  trendData: TrendResponse;
}

function capitalize(value: string): string {
  return value.charAt(0).toUpperCase() + value.slice(1);
}

/** Short, translated label for a lab result status - "Normal", "Abnormal",
 * etc. - as opposed to the long descriptive labresults:result.* strings
 * ("Normal - Within reference range") which are meant for the create/edit
 * form, not a chart axis or legend chip. Falls back to a capitalized raw
 * value for anything outside the translated set (e.g. a future status). */
function shortStatusLabel(
  t: (_key: string, _fallback: string) => string,
  status: string
): string {
  return t(`medical:componentCatalog.status.${status}`, capitalize(status));
}

/**
 * Binary two-value scatter chart for real qualitative component results
 * (positive/negative, detected/undetected).
 */
const QualitativeChart: React.FC<{ trendData: TrendResponse }> = ({
  trendData,
}) => {
  const { t } = useTranslation(['medical', 'shared']);
  const chartData = useMemo(() => {
    return trendData.data_points
      .map(point => {
        const dateStr = point.recorded_date || timezoneService.getDateKey(point.created_at);
        if (!dateStr) return null;
        const dateOnly = dateStr.split('T')[0];
        const qv = point.qualitative_value || 'unknown';
        // Map to binary: positive/detected = 1, negative/undetected = 0
        const numericValue = qv === 'positive' || qv === 'detected' ? 1 : 0;

        return {
          date: dateStr,
          timestamp: dateOnly ? new Date(dateOnly + 'T00:00:00').getTime() : 0,
          value: numericValue,
          qualitativeValue: qv,
          status: point.status,
          testName: point.lab_result.test_name,
          id: point.id,
        };
      })
      .filter((p): p is NonNullable<typeof p> => p !== null)
      .reverse();
  }, [trendData.data_points]);

  const CustomTooltip = ({ active, payload }: any) => {
    if (!active || !payload || !payload.length) return null;
    const data = payload[0].payload;
    return (
      <Paper
        withBorder
        p="sm"
        shadow="md"
        radius="md"
        bg="var(--mantine-color-body)"
      >
        <Stack gap="xs">
          <Text size="sm" fw={600}>
            {data.date}
          </Text>
          <Badge
            size="lg"
            variant="filled"
            color={getQualitativeColor(data.qualitativeValue)}
          >
            {getQualitativeDisplayName(data.qualitativeValue)}
          </Badge>
          <Text size="xs" c="dimmed">
            {t('labresults:trendChart.labLabel', { name: data.testName })}
          </Text>
        </Stack>
      </Paper>
    );
  };

  if (chartData.length === 0) {
    return (
      <Paper withBorder p="xl" radius="md" bg="var(--color-bg-secondary)">
        <Text size="sm" c="dimmed" ta="center">
          {t('labresults:trendChart.noDataPoints')}
        </Text>
      </Paper>
    );
  }

  return (
    <Stack gap="md">
      <Paper withBorder p="md" radius="md">
        <ResponsiveContainer width="100%" height={300}>
          <ScatterChart margin={{ top: 20, right: 30, left: 20, bottom: 20 }}>
            <CartesianGrid
              strokeDasharray="3 3"
              stroke="#dee2e6"
            />
            <XAxis
              dataKey="timestamp"
              type="number"
              scale="time"
              domain={[
                (dataMin: number) => dataMin - 86400000,
                (dataMax: number) => dataMax + 86400000,
              ]}
              tick={{ fontSize: 12, fill: '#495057' }}
              angle={-45}
              textAnchor="end"
              height={80}
              stroke="#6c757d"
              tickLine={{ stroke: '#6c757d' }}
              tickFormatter={(ts: number) =>
                new Date(ts).toLocaleDateString(undefined, {
                  month: 'short',
                  day: 'numeric',
                  year: '2-digit',
                })
              }
            />
            <YAxis
              dataKey="value"
              type="number"
              domain={[-0.5, 1.5]}
              ticks={[0, 1]}
              tickFormatter={(val: number) =>
                val === 1 ? 'Positive / Detected' : 'Negative / Undetected'
              }
              tick={{ fontSize: 12, fill: '#495057' }}
              stroke="#6c757d"
              tickLine={{ stroke: '#6c757d' }}
              width={80}
            />
            <Tooltip content={<CustomTooltip />} />
            <Scatter name={trendData.test_name} data={chartData} r={8} fill="#228be6">
              {chartData.map((entry, index) => (
                <Cell
                  key={`cell-${index}`}
                  fill={entry.value === 1 ? '#e03131' : '#2f9e44'}
                />
              ))}
            </Scatter>
          </ScatterChart>
        </ResponsiveContainer>
      </Paper>
      <Group gap="sm" justify="center">
        <Badge size="sm" variant="filled" color="red">
          {t('labresults:trendChart.positiveDetected')}
        </Badge>
        <Badge size="sm" variant="filled" color="green">
          {t('labresults:trendChart.negativeUndetected')}
        </Badge>
      </Group>
    </Stack>
  );
};

/**
 * Multi-tier categorical scatter chart for "status_only" legacy results (#1025):
 * component-less LabResults that only ever recorded a normal/abnormal/critical/...
 * interpretation, with no numeric value to plot. Each distinct status present in
 * the data gets its own row on the Y axis (worst at top), instead of collapsing
 * everything to a normal/abnormal binary.
 */
const StatusChart: React.FC<{ trendData: TrendResponse }> = ({
  trendData,
}) => {
  const { t } = useTranslation(['medical', 'shared']);

  // Points with neither date can't be plotted at all (see chartData below) -
  // exclude them here too, otherwise a status that only appears on an
  // undated point gets its own Y-axis tier and legend badge with nothing
  // ever plotted on it.
  const datedPoints = useMemo(
    () => trendData.data_points.filter(p => p.recorded_date || p.created_at),
    [trendData.data_points]
  );

  const statusOrder = useMemo(() => {
    const present = new Set(
      datedPoints.map(p => (p.status || 'unknown').toLowerCase())
    );
    const known = STATUS_SEVERITY_ORDER.filter(s => present.has(s));
    const other = [...present]
      .filter(s => !(STATUS_SEVERITY_ORDER as string[]).includes(s))
      .sort();
    return [...known, ...other];
  }, [datedPoints]);

  const statusIndex = useMemo(
    () => new Map(statusOrder.map((s, i) => [s, i])),
    [statusOrder]
  );

  const chartData = useMemo(() => {
    return datedPoints
      .map(point => {
        const dateStr = point.recorded_date || timezoneService.getDateKey(point.created_at);
        if (!dateStr) return null;
        const dateOnly = dateStr.split('T')[0];
        const status = (point.status || 'unknown').toLowerCase();

        return {
          date: dateStr,
          timestamp: dateOnly ? new Date(dateOnly + 'T00:00:00').getTime() : 0,
          value: statusIndex.get(status) ?? 0,
          status,
          testName: point.lab_result.test_name,
          id: point.id,
        };
      })
      .filter((p): p is NonNullable<typeof p> => p !== null)
      .reverse();
  }, [datedPoints, statusIndex]);

  const CustomTooltip = ({ active, payload }: any) => {
    if (!active || !payload || !payload.length) return null;
    const data = payload[0].payload;
    const resultKey = `labresults:result.${data.status}`;
    const label = t(resultKey, { defaultValue: capitalize(data.status) });
    return (
      <Paper
        withBorder
        p="sm"
        shadow="md"
        radius="md"
        bg="var(--mantine-color-body)"
      >
        <Stack gap="xs">
          <Text size="sm" fw={600}>
            {data.date}
          </Text>
          <Badge size="lg" variant="filled" color={getStatusBadgeColor(data.status)}>
            {label}
          </Badge>
          <Text size="xs" c="dimmed">
            {t('labresults:trendChart.labLabel', { name: data.testName })}
          </Text>
        </Stack>
      </Paper>
    );
  };

  if (chartData.length === 0) {
    return (
      <Paper withBorder p="xl" radius="md" bg="var(--color-bg-secondary)">
        <Text size="sm" c="dimmed" ta="center">
          {t('labresults:trendChart.noDataPoints')}
        </Text>
      </Paper>
    );
  }

  const tierCount = statusOrder.length;

  return (
    <Stack gap="md">
      <Paper withBorder p="md" radius="md">
        <ResponsiveContainer width="100%" height={Math.max(300, tierCount * 60)}>
          <ScatterChart margin={{ top: 20, right: 30, left: 20, bottom: 20 }}>
            <CartesianGrid
              strokeDasharray="3 3"
              stroke="#dee2e6"
            />
            <XAxis
              dataKey="timestamp"
              type="number"
              scale="time"
              domain={[
                (dataMin: number) => dataMin - 86400000,
                (dataMax: number) => dataMax + 86400000,
              ]}
              tick={{ fontSize: 12, fill: '#495057' }}
              angle={-45}
              textAnchor="end"
              height={80}
              stroke="#6c757d"
              tickLine={{ stroke: '#6c757d' }}
              tickFormatter={(ts: number) =>
                new Date(ts).toLocaleDateString(undefined, {
                  month: 'short',
                  day: 'numeric',
                  year: '2-digit',
                })
              }
            />
            <YAxis
              dataKey="value"
              type="number"
              domain={[-0.5, tierCount - 0.5]}
              ticks={statusOrder.map((_, i) => i)}
              tickFormatter={(val: number) => shortStatusLabel(t, statusOrder[val] ?? '')}
              tick={{ fontSize: 12, fill: '#495057' }}
              stroke="#6c757d"
              tickLine={{ stroke: '#6c757d' }}
              width={90}
            />
            <Tooltip content={<CustomTooltip />} />
            <Scatter name={trendData.test_name} data={chartData} r={8} fill="#228be6">
              {chartData.map((entry, index) => (
                <Cell key={`cell-${index}`} fill={getStatusChartColor(entry.status)} />
              ))}
            </Scatter>
          </ScatterChart>
        </ResponsiveContainer>
      </Paper>
      <Group gap="sm" justify="center">
        {statusOrder.map(status => (
          <Badge key={status} size="sm" variant="filled" color={getStatusBadgeColor(status)}>
            {shortStatusLabel(t, status)}
          </Badge>
        ))}
      </Group>
    </Stack>
  );
};

const TestComponentTrendChart: React.FC<TestComponentTrendChartProps> = ({
  trendData,
}) => {
  const { t } = useTranslation(['medical', 'shared']);
  const chartData = useMemo(() => {
    return trendData.data_points
      .map(point => {
        const dateStr = point.recorded_date || timezoneService.getDateKey(point.created_at);
        if (!dateStr) return null;
        const dateOnly = dateStr.split('T')[0];

        return {
          date: dateStr,
          timestamp: dateOnly ? new Date(dateOnly + 'T00:00:00').getTime() : 0,
          value: point.value,
          refMin: point.ref_range_min,
          refMax: point.ref_range_max,
          status: point.status,
          testName: point.lab_result.test_name,
          id: point.id,
        };
      })
      .filter((p): p is NonNullable<typeof p> => p !== null)
      .reverse(); // Reverse to show oldest first (left to right)
  }, [trendData.data_points]);

  // Get the most recent reference range for the text above the chart
  const referenceRange = useMemo(() => {
    const latest = trendData.data_points[0]; // Already sorted most recent first
    if (!latest) return null;

    return {
      min: latest.ref_range_min,
      max: latest.ref_range_max,
      text: latest.ref_range_text,
    };
  }, [trendData.data_points]);

  // The chart shades the range of each reading, as labs use different ranges
  const rangeSegments = useMemo(() => {
    const timestamps = chartData.map(d => d.timestamp);
    return getReferenceRangeSegments(
      // A reading without a number has no dot, so its range is not shaded
      chartData.filter(d => d.value != null),
      Math.min(...timestamps) - ONE_DAY_MS,
      Math.max(...timestamps) + ONE_DAY_MS
    );
  }, [chartData]);

  const lastMinEnd = rangeSegments.filter(s => s.min !== null).pop()?.end;
  const lastMaxEnd = rangeSegments.filter(s => s.max !== null).pop()?.end;

  // Calculate Y-axis configuration with nice, rounded tick values
  const yAxisConfig = useMemo(() => {
    const values = chartData
      .map(d => d.value)
      .filter((v): v is number => v != null);
    const refMins = chartData
      .map(d => d.refMin)
      .filter((v): v is number => v != null);
    const refMaxs = chartData
      .map(d => d.refMax)
      .filter((v): v is number => v != null);

    return generateYAxisConfig([...values, ...refMins, ...refMaxs]);
  }, [chartData]);

  // Custom dot to show status colors
  const CustomDot = (props: any) => {
    const { cx, cy, payload } = props;
    const fill = payload.status ? getStatusChartColor(payload.status) : '#1971c2';

    return (
      <Dot cx={cx} cy={cy} r={6} fill={fill} stroke="#fff" strokeWidth={2} />
    );
  };

  // Custom tooltip
  const CustomTooltip = ({ active, payload }: any) => {
    if (!active || !payload || !payload.length) return null;

    const data = payload[0].payload;

    return (
      <Paper
        withBorder
        p="sm"
        shadow="md"
        radius="md"
        bg="var(--mantine-color-body)"
      >
        <Stack gap="xs">
          <Text size="sm" fw={600}>
            {data.date}
          </Text>
          <Group gap="xs" align="baseline">
            <Text size="lg" fw={700} c="blue">
              {data.value}
            </Text>
            <Text size="sm" c="dimmed">
              {trendData.unit}
            </Text>
          </Group>

          {data.status && (
            <Badge size="sm" variant="light">
              {data.status}
            </Badge>
          )}

          {(data.refMin !== null || data.refMax !== null) && (
            <Text size="xs" c="dimmed">
              {t('labresults:trendChart.referenceValue', {
                min: data.refMin ?? '?',
                max: data.refMax ?? '?',
              })}{' '}
              {trendData.unit}
            </Text>
          )}

          <Text size="xs" c="dimmed">
            {t('labresults:trendChart.labLabel', { name: data.testName })}
          </Text>
        </Stack>
      </Paper>
    );
  };

  if (trendData.result_type === 'qualitative') {
    return <QualitativeChart trendData={trendData} />;
  }

  if (trendData.result_type === 'status_only') {
    return <StatusChart trendData={trendData} />;
  }

  if (trendData.result_type === 'textual') {
    return (
      <Paper withBorder p="xl" radius="md" bg="var(--color-bg-secondary)">
        <Text size="sm" c="dimmed" ta="center">
          {t('labresults:trendChart.notAvailableForTextual', 'Trend charts are not available for textual results.')}
        </Text>
      </Paper>
    );
  }

  if (chartData.length === 0) {
    return (
      <Paper withBorder p="xl" radius="md" bg="var(--color-bg-secondary)">
        <Text size="sm" c="dimmed" ta="center">
          {t('labresults:trendChart.noDataPoints')}
        </Text>
      </Paper>
    );
  }

  return (
    <Stack gap="md">
      {/* Reference Range Legend */}
      {referenceRange &&
        (referenceRange.min !== null ||
          referenceRange.max !== null ||
          referenceRange.text) && (
          <Paper withBorder p="xs" radius="md" bg="var(--color-bg-secondary)">
            <Group gap="xs">
              <Text size="xs" fw={600}>
                {t('labresults:trendChart.referenceRange')}
              </Text>
              <Text size="xs">
                {referenceRange.text
                  ? `${referenceRange.text} ${trendData.unit}`
                  : `${referenceRange.min ?? '?'} - ${referenceRange.max ?? '?'} ${trendData.unit}`}
              </Text>
            </Group>
          </Paper>
        )}

      {/* Chart */}
      <Paper withBorder p="md" radius="md">
        <ResponsiveContainer width="100%" height={400}>
          <LineChart
            data={chartData}
            margin={{ top: 5, right: 30, left: 20, bottom: 5 }}
          >
            <CartesianGrid
              strokeDasharray="3 3"
              stroke="#dee2e6"
            />

            <XAxis
              dataKey="timestamp"
              type="number"
              scale="time"
              domain={[
                (dataMin: number) => dataMin - ONE_DAY_MS,
                (dataMax: number) => dataMax + ONE_DAY_MS,
              ]}
              tick={{ fontSize: 12, fill: '#495057' }}
              tickLine={{ stroke: '#6c757d' }}
              stroke="#6c757d"
              angle={-45}
              textAnchor="end"
              height={80}
              tickFormatter={(ts: number) =>
                new Date(ts).toLocaleDateString(undefined, {
                  month: 'short',
                  day: 'numeric',
                  year: '2-digit',
                })
              }
            />

            <YAxis
              domain={yAxisConfig.domain}
              ticks={yAxisConfig.ticks}
              tick={{ fontSize: 12, fill: '#495057' }}
              tickLine={{ stroke: '#6c757d' }}
              stroke="#6c757d"
              label={{
                value: trendData.unit,
                angle: -90,
                position: 'insideLeft',
                style: { fontSize: 12, fill: '#495057' },
              }}
              allowDataOverflow={false}
            />

            <Tooltip content={<CustomTooltip />} />

            <Legend
              wrapperStyle={{ fontSize: 12, paddingTop: 10 }}
              iconType="line"
            />

            {/* Reference range areas */}
            {rangeSegments.map(
              ({ start, end, min, max }) =>
                min !== null &&
                max !== null && (
                  <ReferenceArea
                    key={`range-${start}`}
                    x1={start}
                    x2={end}
                    y1={min}
                    y2={max}
                    fill="#2f9e44"
                    fillOpacity={0.12}
                    label=""
                  />
                )
            )}

            {/* Reference range lines, each limit labelled where it ends */}
            {rangeSegments.flatMap(({ start, end, min, max }) =>
              [
                { name: 'Min', limit: min, lastEnd: lastMinEnd },
                { name: 'Max', limit: max, lastEnd: lastMaxEnd },
              ].map(
                ({ name, limit, lastEnd }) =>
                  limit !== null && (
                    <ReferenceLine
                      key={`${name}-${start}`}
                      segment={[
                        { x: start, y: limit },
                        { x: end, y: limit },
                      ]}
                      stroke="#2f9e44"
                      strokeWidth={2}
                      strokeDasharray="5 3"
                      label={
                        end === lastEnd
                          ? {
                              value: name,
                              position: 'right',
                              fontSize: 11,
                              fill: '#2f9e44',
                              fontWeight: 600,
                            }
                          : undefined
                      }
                    />
                  )
              )
            )}

            {/* Value line */}
            <Line
              type="monotone"
              dataKey="value"
              stroke="#1971c2"
              strokeWidth={3}
              dot={<CustomDot />}
              name={trendData.test_name}
              connectNulls
            />
          </LineChart>
        </ResponsiveContainer>
      </Paper>

      {/* Status Legend */}
      <Group gap="sm" justify="center">
        <Badge size="sm" variant="filled" color="green">
          {t('labresults:stats.normal')}
        </Badge>
        <Badge size="sm" variant="filled" color="orange">
          {t('labresults:trendChart.highLow')}
        </Badge>
        <Badge size="sm" variant="filled" color="red">
          {t('labresults:stats.critical')}
        </Badge>
        <Badge size="sm" variant="filled" color="yellow">
          {t('labresults:stats.abnormal')}
        </Badge>
      </Group>
    </Stack>
  );
};

export default TestComponentTrendChart;
