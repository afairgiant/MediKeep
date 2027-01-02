import { cloneElement } from 'react';
import { describe, it, expect, vi } from 'vitest';
import { render } from '@testing-library/react';
import { MantineProvider } from '@mantine/core';
import TestComponentTrendChart from '../TestComponentTrendChart';
import { TrendResponse } from '../../../../services/api/labTestComponentApi';

// jsdom has no layout, so give the chart a fixed size. Recharts draws the dots
// after the animation of the line, so switch that off.
vi.mock('recharts', async importOriginal => {
  const actual = await importOriginal<any>();
  actual.Line.defaultProps.isAnimationActive = false;
  return {
    ...actual,
    ResponsiveContainer: ({ children }: any) =>
      cloneElement(children, { width: 800, height: 400 }),
  };
});

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));

type Reading = {
  date: string;
  value: number | null;
  min?: number | null;
  max?: number | null;
  status?: string;
};

/** Trend data as the API sends it, with the newest reading first. */
function trend(readings: Reading[]): TrendResponse {
  return {
    test_name: 'Test',
    unit: 'mg/dL',
    result_type: 'quantitative',
    data_points: readings.map((reading, index) => ({
      id: index + 1,
      value: reading.value,
      status: reading.status ?? 'normal',
      ref_range_min: reading.min ?? null,
      ref_range_max: reading.max ?? null,
      ref_range_text: null,
      recorded_date: reading.date,
      created_at: `${reading.date}T10:00:00Z`,
      lab_result: { id: index + 1, test_name: 'Panel' },
    })),
  } as unknown as TrendResponse;
}

/** Bounding box of an SVG path that only uses absolute and h/v commands. */
function box(path: string) {
  const [, x, y, width, height] = path
    .match(/M\s*([-\d.]+),([-\d.]+)\s*h\s*([-\d.]+)\s*v\s*([-\d.]+)/)!
    .map(Number);
  return {
    left: Math.min(x, x + width),
    right: Math.max(x, x + width),
    top: Math.min(y, y + height),
    bottom: Math.max(y, y + height),
  };
}

function draw(readings: Reading[]) {
  const { container } = render(
    <MantineProvider>
      <TestComponentTrendChart trendData={trend(readings)} />
    </MantineProvider>
  );
  const all = (selector: string) => [...container.querySelectorAll(selector)];
  return {
    bands: all('.recharts-reference-area path')
      .map(el => box(el.getAttribute('d')!))
      .sort((a, b) => a.left - b.left),
    lines: all('.recharts-reference-line line'),
    labels: all('.recharts-reference-line text').map(el => el.textContent),
    dots: all('circle.recharts-dot')
      .map(el => ({
        x: Number(el.getAttribute('cx')),
        y: Number(el.getAttribute('cy')),
      }))
      .sort((a, b) => a.x - b.x),
  };
}

describe('TestComponentTrendChart reference range', () => {
  it('draws each reading against its own range', () => {
    const { bands, dots, labels } = draw([
      { date: '2026-03-01', value: 93, min: 80, max: 98 },
      { date: '2026-01-01', value: 94, min: 79, max: 92, status: 'high' },
    ]);

    expect(bands).toHaveLength(2);
    expect(dots).toHaveLength(2);
    // The older reading is high: above its band. The newer one is inside.
    expect(dots[0].x).toBeGreaterThan(bands[0].left);
    expect(dots[0].x).toBeLessThan(bands[0].right);
    expect(dots[0].y).toBeLessThan(bands[0].top);
    expect(dots[1].x).toBeGreaterThan(bands[1].left);
    expect(dots[1].x).toBeLessThan(bands[1].right);
    expect(dots[1].y).toBeGreaterThan(bands[1].top);
    expect(dots[1].y).toBeLessThan(bands[1].bottom);
    // The bands meet halfway between the readings.
    expect(bands[0].right).toBeCloseTo(bands[1].left, 1);
    expect(bands[0].right).toBeCloseTo((dots[0].x + dots[1].x) / 2, 1);
    expect([...labels].sort()).toEqual(['Max', 'Min']);
  });

  it('draws one band over the whole chart when the range does not change', () => {
    const range = { min: 80, max: 98 };
    const several = draw([
      { date: '2026-03-01', value: 93, ...range },
      { date: '2026-02-01', value: 90, ...range },
      { date: '2026-01-01', value: 94, ...range },
    ]);
    expect(several.bands).toHaveLength(1);
    expect(several.bands[0].left).toBeLessThan(several.dots[0].x);
    expect(several.bands[0].right).toBeGreaterThan(several.dots[2].x);
    expect(several.lines).toHaveLength(2);
  });

  it('shows the band of a single reading', () => {
    const { bands, dots } = draw([
      { date: '2026-03-01', value: 93, min: 80, max: 98 },
    ]);
    expect(bands).toHaveLength(1);
    expect(bands[0].left).toBeLessThan(dots[0].x);
    expect(bands[0].right).toBeGreaterThan(dots[0].x);
  });

  it('draws no band where a reading has no range', () => {
    const { bands, dots, lines } = draw([
      { date: '2026-03-01', value: 93 },
      { date: '2026-01-01', value: 94, min: 79, max: 92, status: 'high' },
    ]);
    expect(bands).toHaveLength(1);
    expect(bands[0].right).toBeLessThan(dots[1].x);
    expect(lines).toHaveLength(2);
  });

  it('ignores the range of a reading without a number', () => {
    const range = { min: 80, max: 98 };
    const { bands, dots, lines } = draw([
      { date: '2026-03-01', value: 93, ...range },
      { date: '2026-02-01', value: null },
      { date: '2026-01-01', value: 94, ...range },
    ]);
    expect(dots).toHaveLength(2);
    expect(bands).toHaveLength(1);
    expect(lines).toHaveLength(2);
  });

  it('spans the whole time axis when the last reading has no number', () => {
    const range = { min: 80, max: 98 };
    const { bands, dots } = draw([
      { date: '2026-03-01', value: null },
      { date: '2026-02-01', value: 93, ...range },
      { date: '2026-01-01', value: 94, ...range },
    ]);
    expect(bands).toHaveLength(1);
    // March is on the axis too, so February is near its middle.
    expect(dots[1].x - dots[0].x).toBeLessThan(400);
    expect(bands[0].right).toBeGreaterThan(700);
  });

  it('labels each limit once, at the last range that has it', () => {
    const { lines, labels } = draw([
      { date: '2026-03-01', value: 93, max: 100 },
      { date: '2026-01-01', value: 94, min: 79, max: 92, status: 'high' },
    ]);
    expect(lines).toHaveLength(3);
    expect([...labels].sort()).toEqual(['Max', 'Min']);
  });

  it('draws only the known limit of a one-sided range', () => {
    const { bands, lines, labels } = draw([
      { date: '2026-03-01', value: 93, max: 100 },
      { date: '2026-01-01', value: 94, max: 90, status: 'high' },
    ]);
    expect(bands).toHaveLength(0);
    expect(lines).toHaveLength(2);
    expect(labels).toEqual(['Max']);
  });
});
