import { describe, it, expect, vi } from 'vitest';
import { screen } from '@testing-library/react';
import render from '../../../../test-utils/render';
import TestComponentTrendsPanel from '../TestComponentTrendsPanel';
import { labTestComponentApi } from '../../../../services/api/labTestComponentApi';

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
      screen.getByText(/noStatusNote|no status or inconclusive/i)
    ).toBeInTheDocument();
  });

  it('shows no note when every reading has a status', async () => {
    await renderWithCounts(3, 1);
    expect(
      screen.queryByText(/noStatusNote|no status or inconclusive/i)
    ).not.toBeInTheDocument();
  });
});
