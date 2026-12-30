import { describe, it, expect, vi } from 'vitest';
import { screen, fireEvent, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { notifications } from '@mantine/notifications';
import render from '../../../../test-utils/render';
import TestComponentTrendsPanel from '../TestComponentTrendsPanel';
import { labTestComponentApi } from '../../../../services/api/labTestComponentApi';

vi.mock('../../../../services/logger', () => ({
  default: { info: vi.fn(), warn: vi.fn(), error: vi.fn(), debug: vi.fn() },
}));
vi.mock('../../../../services/api/labTestComponentApi', () => ({
  labTestComponentApi: {
    getTrendsByPatientAndTest: vi.fn(),
    getComponent: vi.fn(),
    update: vi.fn(),
  },
}));
vi.mock('../TestComponentTrendChart', () => ({ default: () => null }));
vi.mock('../TestComponentTrendTable', () => ({
  default: ({ onEdit }: { onEdit: (_point: { id: number }) => void }) => (
    <button onClick={() => onEdit({ id: 5 })}>Edit point</button>
  ),
}));

describe('TestComponentTrendsPanel refused edit (#1470)', () => {
  it('shows why the server refused the change and keeps the entered values', async () => {
    vi.mocked(labTestComponentApi.getTrendsByPatientAndTest).mockResolvedValue({
      test_name: 'Glucose',
      result_type: 'quantitative',
      data_points: [],
      statistics: { count: 0 },
    } as never);
    vi.mocked(labTestComponentApi.getComponent).mockResolvedValue({
      id: 5,
      lab_result_id: 1,
      test_name: 'Glucose',
      value: 110,
      unit: 'mg/dL',
      ref_range_min: 70,
      ref_range_max: 99,
      result_type: 'quantitative',
    });
    const reason = 'Body: Reference range maximum must be greater than minimum';
    vi.mocked(labTestComponentApi.update).mockRejectedValue(
      Object.assign(new Error(reason), { errorCode: 'VAL-422' })
    );
    const show = vi.spyOn(notifications, 'show');

    render(
      <TestComponentTrendsPanel
        opened
        onClose={vi.fn()}
        testName="Glucose"
        patientId={1}
      />
    );
    await userEvent.click(
      await screen.findByRole('tab', { name: /dataTable|data table/i })
    );
    await userEvent.click(screen.getByRole('button', { name: 'Edit point' }));
    const minimum = await screen.findByLabelText(/minimum/i);
    fireEvent.change(minimum, { target: { value: '100' } });
    const dialog = minimum.closest('[role="dialog"]') as HTMLElement;
    await userEvent.click(
      within(dialog).getByRole('button', { name: /save changes/i })
    );

    await waitFor(() =>
      expect(show).toHaveBeenCalledWith(
        expect.objectContaining({
          message: expect.stringContaining(reason),
          color: 'red',
        })
      )
    );
    expect(minimum).toBeInTheDocument();
    expect(minimum).toHaveValue('100');
  });
});
