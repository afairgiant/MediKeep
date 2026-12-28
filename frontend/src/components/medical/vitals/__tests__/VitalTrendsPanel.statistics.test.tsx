import { beforeEach, describe, expect, it, vi } from 'vitest';
import { screen } from '@testing-library/react';

import render from '../../../../test-utils/render';
import VitalTrendsPanel from '../VitalTrendsPanel';
import { vitalsService } from '../../../../services/medical/vitalsService';

// One `t` for every render, as the real hook gives: the panel reloads when it changes
vi.mock('react-i18next', () => {
  const translation = {
    t: (key: string, fallback?: string) =>
      typeof fallback === 'string' ? fallback : key,
    i18n: { language: 'en' },
  };
  return { useTranslation: () => translation };
});

vi.mock('../../../../services/logger', () => ({
  default: { info: vi.fn(), debug: vi.fn(), error: vi.fn(), warn: vi.fn() },
}));

vi.mock('../../../../services/medical/vitalsService', () => ({
  vitalsService: {
    getPatientVitals: vi.fn(),
    getPatientVitalsDateRange: vi.fn(),
  },
}));

vi.mock('../VitalTrendChart', () => ({ default: () => null }));
vi.mock('../VitalTrendTable', () => ({ default: () => null }));

// The value shown under a statistic's label, with its unit
const statistic = (label: string) =>
  screen.getByText(label).parentElement?.textContent?.replace(label, '');

const renderPanel = async (
  vitalType: 'a1c' | 'blood_pressure' | 'bmi',
  readings: Record<string, unknown>[]
) => {
  vi.mocked(vitalsService.getPatientVitals).mockResolvedValue(readings);
  render(
    <VitalTrendsPanel
      opened
      onClose={() => {}}
      vitalType={vitalType}
      patientId={1}
    />
  );
  await screen.findByText('Latest');
};

describe('VitalTrendsPanel summary statistics', () => {
  beforeEach(() => {
    vi.mocked(vitalsService.getPatientVitals).mockReset();
  });

  it('keeps the decimals of A1C readings', async () => {
    await renderPanel('a1c', [
      { id: 2, a1c: 5.7, recorded_date: '2026-12-09T12:00:00Z' },
      { id: 1, a1c: 6, recorded_date: '2026-06-03T12:00:00Z' },
    ]);

    expect(statistic('Latest')).toBe('5.7%');
    expect(statistic('Average')).toBe('5.9%');
    expect(statistic('Range')).toBe('5.7 - 6%');
  });

  it('shows blood pressure in whole numbers', async () => {
    await renderPanel('blood_pressure', [
      {
        id: 2,
        systolic_bp: 121,
        diastolic_bp: 80,
        recorded_date: '2026-01-02T12:00:00Z',
      },
      {
        id: 1,
        systolic_bp: 124,
        diastolic_bp: 81,
        recorded_date: '2026-01-01T12:00:00Z',
      },
    ]);

    expect(statistic('Latest')).toBe('121/80mmHg');
    expect(statistic('Average')).toBe('123/81mmHg');
    expect(statistic('Range')).toBe('121/80 - 124/81mmHg');
  });

  // #1482: every point used to be worked out from the current profile height
  it("works out BMI from each reading's own height", async () => {
    await renderPanel('bmi', [
      {
        id: 2,
        weight: 180,
        height: 71,
        bmi: 25.1,
        bmi_height: 71,
        recorded_date: '2026-01-02T12:00:00Z',
      },
      {
        id: 1,
        weight: 50,
        height: null,
        bmi: null,
        bmi_height: 48,
        recorded_date: '2005-01-01T12:00:00Z',
      },
    ]);

    expect(statistic('Latest')).toBe('25.1');
    expect(statistic('Range')).toBe('15.3 - 25.1');
  });

  it('shows the BMIs it has when another reading has no height to use', async () => {
    await renderPanel('bmi', [
      {
        id: 2,
        weight: 180,
        bmi_height: 71,
        recorded_date: '2026-01-02T12:00:00Z',
      },
      {
        id: 1,
        weight: 50,
        bmi_height: null,
        recorded_date: '2005-01-01T12:00:00Z',
      },
    ]);

    expect(statistic('Latest')).toBe('25.1');
    expect(
      screen.queryByText(/patient height is required/i)
    ).not.toBeInTheDocument();
  });

  it('asks for a height only when no reading has one to use', async () => {
    vi.mocked(vitalsService.getPatientVitals).mockResolvedValue([
      {
        id: 1,
        weight: 50,
        bmi_height: null,
        recorded_date: '2005-01-01T12:00:00Z',
      },
    ]);
    render(
      <VitalTrendsPanel
        opened
        onClose={() => {}}
        vitalType="bmi"
        patientId={1}
      />
    );

    expect(
      await screen.findByText(/patient height is required/i)
    ).toBeInTheDocument();
  });
});
