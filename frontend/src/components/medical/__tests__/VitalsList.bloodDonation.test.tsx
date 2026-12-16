import { afterEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, screen } from '@testing-library/react';
import render from '../../../test-utils/render';
import VitalsList from '../VitalsList';

vi.mock('../../../contexts/UserPreferencesContext', async importOriginal => ({
  ...(await importOriginal<
    typeof import('../../../contexts/UserPreferencesContext')
  >()),
  useUserPreferences: () => ({ unitSystem: 'imperial' }),
}));

const donationReading = {
  id: 5,
  patient_id: 1,
  recorded_date: '2025-03-01T12:00:00',
  systolic_bp: 125,
  diastolic_bp: 80,
  temperature: 98.4,
  blood_donation_id: 7,
};

const manualReading = {
  id: 6,
  patient_id: 1,
  recorded_date: '2025-02-01T09:00:00',
  heart_rate: 70,
  blood_donation_id: null,
};

const renderList = (vitalsData: Record<string, unknown>[]) => {
  const onEdit = vi.fn();
  const onDelete = vi.fn();
  render(
    <VitalsList
      patientId={1}
      vitalsData={vitalsData}
      onEdit={onEdit}
      onDelete={onDelete}
      onView={vi.fn()}
      loading={false}
    />
  );
  return { onEdit, onDelete };
};

describe('VitalsList readings from a blood donation', () => {
  afterEach(() => {
    vi.restoreAllMocks();
    window.history.pushState({}, '', '/');
  });

  it('marks only the reading that comes from a donation', () => {
    renderList([donationReading, manualReading]);

    expect(
      screen.getAllByRole('button', { name: /open the blood donation/i })
    ).toHaveLength(1);
  });

  it('opens the donation from the mark', () => {
    renderList([donationReading]);

    fireEvent.click(
      screen.getByRole('button', { name: /open the blood donation/i })
    );

    expect(window.location.pathname).toBe('/blood-donations');
    expect(window.location.search).toBe('?view=7');
  });

  it('passes edit on, for the page to open the donation', () => {
    const { onEdit } = renderList([donationReading]);

    fireEvent.click(
      screen.getByTitle('Edit the blood donation to change this reading')
    );

    expect(onEdit).toHaveBeenCalledWith(donationReading);
  });

  it('does not offer delete', () => {
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true);
    const { onDelete } = renderList([donationReading]);

    const deleteButton = screen.getByTitle('Delete vitals');
    fireEvent.click(deleteButton);

    expect(deleteButton).toHaveAttribute('data-disabled');
    expect(deleteButton).toHaveAttribute('aria-disabled', 'true');
    expect(confirm).not.toHaveBeenCalled();
    expect(onDelete).not.toHaveBeenCalled();
  });

  it('still deletes a reading entered by hand', () => {
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    const { onDelete } = renderList([manualReading]);

    const deleteButton = screen.getByTitle('Delete vitals');
    fireEvent.click(deleteButton);

    expect(deleteButton).not.toHaveAttribute('data-disabled');
    expect(onDelete).toHaveBeenCalledWith(manualReading.id);
  });

  it('shows the blood pressure value a donation recorded alone', () => {
    renderList([{ ...donationReading, systolic_bp: 130, diastolic_bp: null }]);

    expect(screen.getAllByText('130/\u2014').length).toBeGreaterThan(0);
  });
});
