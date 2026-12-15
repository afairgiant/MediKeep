import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, screen, waitFor } from '@testing-library/react';
import { notifications } from '@mantine/notifications';

import render from '../../../../test-utils/render';
import VitalTrendsPanel from '../VitalTrendsPanel';
import { timezoneService } from '../../../../services/timezoneService';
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

vi.mock('@mantine/notifications', () => ({
  notifications: { show: vi.fn() },
}));

vi.mock('../../../../services/logger', () => ({
  default: { info: vi.fn(), debug: vi.fn(), error: vi.fn(), warn: vi.fn() },
}));

vi.mock('../../../../services/apiClient', () => ({
  apiClient: {
    get: vi.fn().mockResolvedValue({
      data: { facility_timezone: 'America/New_York' },
    }),
  },
}));

vi.mock('../../../../services/medical/vitalsService', () => ({
  vitalsService: {
    getPatientVitals: vi.fn(),
    getPatientVitalsDateRange: vi.fn(),
  },
}));

vi.mock('../VitalTrendChart', () => ({
  default: () => <div data-testid="trend-chart" />,
}));

vi.mock('../VitalTrendTable', () => ({
  default: () => <div data-testid="trend-table" />,
}));

describe('VitalTrendsPanel - a load replaced by the timezone loading', () => {
  const original = {
    initialized: timezoneService.initialized,
    timezone: timezoneService.timezone,
  };

  beforeEach(() => {
    timezoneService.initialized = false;
    vi.mocked(notifications.show).mockClear();
  });

  afterEach(() => {
    Object.assign(timezoneService, original);
  });

  it('does not report the failure of the first load once a newer one has succeeded', async () => {
    let failFirstLoad: (_error: Error) => void = () => {};
    const firstLoad = new Promise<never>((_resolve, reject) => {
      failFirstLoad = reject;
    });
    vi.mocked(vitalsService.getPatientVitals)
      .mockReturnValueOnce(firstLoad)
      .mockResolvedValue([
        { id: 1, heart_rate: 70, recorded_date: '2026-01-02T10:00:00Z' },
      ]);

    render(
      <VitalTrendsPanel
        opened
        onClose={() => {}}
        vitalType="heart_rate"
        patientId={1}
      />
    );
    await waitFor(() =>
      expect(vitalsService.getPatientVitals).toHaveBeenCalledTimes(1)
    );

    // The timezone loads while the first load is still waiting
    await act(async () => {
      await timezoneService.init();
    });
    await waitFor(() =>
      expect(vitalsService.getPatientVitals).toHaveBeenCalledTimes(2)
    );
    await waitFor(() =>
      expect(screen.queryByTestId('trend-chart')).not.toBeNull()
    );

    await act(async () => {
      failFirstLoad(new Error('first load failed'));
      await firstLoad.catch(() => {});
    });

    expect(notifications.show).not.toHaveBeenCalled();
    expect(screen.queryByText('first load failed')).toBeNull();
    expect(screen.queryByTestId('trend-chart')).not.toBeNull();
  });
});
