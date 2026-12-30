import { afterEach, describe, it, expect, vi } from 'vitest';
import { fireEvent, screen } from '@testing-library/react';
import render from '../../../test-utils/render';
import VitalsList from '../VitalsList';

vi.mock('../../../contexts/UserPreferencesContext', async importOriginal => ({
  ...(await importOriginal<
    typeof import('../../../contexts/UserPreferencesContext')
  >()),
  useUserPreferences: () => ({ unitSystem: 'imperial' }),
}));

const reading = {
  id: 1,
  patient_id: 1,
  recorded_date: '2025-03-01T09:00:00',
  heart_rate: 70,
};

describe('VitalsList delete', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  // The page's handler confirms, so a prompt here would be a second one (#1493)
  it('hands a delete to the parent without asking first', () => {
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true);
    const onDelete = vi.fn();
    render(
      <VitalsList
        patientId={1}
        vitalsData={[reading]}
        onDelete={onDelete}
        onView={vi.fn()}
        loading={false}
      />
    );

    fireEvent.click(screen.getByTitle('Delete vitals'));

    expect(onDelete).toHaveBeenCalledWith(1);
    expect(confirm).not.toHaveBeenCalled();
  });
});
