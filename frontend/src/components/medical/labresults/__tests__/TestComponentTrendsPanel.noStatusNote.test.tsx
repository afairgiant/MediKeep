import type { ReactNode } from 'react';
import { describe, it, expect, vi } from 'vitest';
import { screen } from '@testing-library/react';
import render from '../../../../test-utils/render';
import TestComponentTrendsPanel from '../TestComponentTrendsPanel';
import { labTestComponentApi } from '../../../../services/api/labTestComponentApi';

// The shared mock returns the bare key, which would hide the count in the note.
// t must keep one identity, as the panel lists it in hook dependencies.
vi.mock('react-i18next', () => {
  const t = (key: string, options?: { count?: number }) =>
    options?.count === undefined ? key : `${key} ${options.count}`;
  return {
    useTranslation: () => ({ t, i18n: { language: 'en' } }),
    Trans: ({ children }: { children: ReactNode }) => children,
    initReactI18next: { type: '3rdParty', init: () => {} },
  };
});
vi.mock('../../../../services/logger', () => ({
  default: { info: vi.fn(), warn: vi.fn(), error: vi.fn(), debug: vi.fn() },
}));
vi.mock('../../../../services/api/labTestComponentApi', () => ({
  labTestComponentApi: { getTrendsByPatientAndTest: vi.fn() },
}));
vi.mock('../TestComponentTrendChart', () => ({ default: () => null }));
vi.mock('../TestComponentTrendTable', () => ({ default: () => null }));

const renderWithCounts = async (normal: number, abnormal: number) => {
  vi.mocked(labTestComponentApi.getTrendsByPatientAndTest).mockResolvedValue({
    test_name: 'Glucose',
    result_type: 'quantitative',
    data_points: [],
    statistics: {
      count: 4,
      normal_count: normal,
      abnormal_count: abnormal,
      trend_direction: 'stable',
    },
  } as never);
  render(
    <TestComponentTrendsPanel
      opened
      onClose={vi.fn()}
      testName="Glucose"
      patientId={1}
    />
  );
  await screen.findByRole('tab', { name: /dataTable|data table/i });
};

describe('TestComponentTrendsPanel readings without a status (#1428)', () => {
  it('notes readings that are neither normal nor abnormal', async () => {
    await renderWithCounts(2, 1);
    expect(
      screen.getByText('labresults:trends.noStatusNote 1')
    ).toBeInTheDocument();
  });

  it('shows no note when every reading has a status', async () => {
    await renderWithCounts(3, 1);
    expect(screen.queryByText(/noStatusNote/)).not.toBeInTheDocument();
  });
});
