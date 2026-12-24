import { describe, it, expect, vi } from 'vitest';
import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { notifications } from '@mantine/notifications';
import render from '../../../../test-utils/render';
import TestComponentsTab from '../TestComponentsTab';
import { labTestComponentApi } from '../../../../services/api/labTestComponentApi';

vi.mock('../../../../services/logger', () => ({
  default: { info: vi.fn(), warn: vi.fn(), error: vi.fn(), debug: vi.fn() },
}));
vi.mock('../../../../hooks/useGlobalData', () => ({
  useCurrentPatient: () => ({ patient: { id: 1 } }),
}));
vi.mock('../../../../services/api/labTestComponentApi', () => ({
  labTestComponentApi: { getByLabResult: vi.fn(), update: vi.fn() },
}));
vi.mock('../TestComponentDisplay', () => ({
  default: ({ onEdit }: { onEdit: (_component: object) => void }) => (
    <button
      onClick={() =>
        onEdit({ id: 5, lab_result_id: 1, test_name: 'Glucose', value: 110 })
      }
    >
      Edit result
    </button>
  ),
}));

describe('TestComponentsTab refused edit', () => {
  it('shows one notification with the reason and keeps the list', async () => {
    vi.mocked(labTestComponentApi.getByLabResult).mockResolvedValue({
      data: [],
    } as never);
    const reason = 'Body: Reference range maximum must be greater than minimum';
    vi.mocked(labTestComponentApi.update).mockRejectedValue(
      Object.assign(new Error(reason), { errorCode: 'VAL-422' })
    );
    const show = vi.spyOn(notifications, 'show');

    render(<TestComponentsTab labResultId={1} />);
    await userEvent.click(
      await screen.findByRole('button', { name: 'Edit result' })
    );
    await userEvent.click(await screen.findByText('Save Changes'));

    await waitFor(() => expect(show).toHaveBeenCalled());
    expect(show).toHaveBeenCalledTimes(1);
    expect(show).toHaveBeenCalledWith(
      expect.objectContaining({ message: expect.stringContaining(reason) })
    );
    // The list and the dialog stay, and nothing claims the tests failed to load
    expect(
      screen.getByRole('button', { name: 'Edit result', hidden: true })
    ).toBeInTheDocument();
    expect(screen.getByText('Save Changes')).toBeInTheDocument();
    expect(screen.queryByText(/error ?loading/i)).not.toBeInTheDocument();
  });
});
