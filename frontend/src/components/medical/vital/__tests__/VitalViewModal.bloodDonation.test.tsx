import { describe, expect, it, vi } from 'vitest';
import { fireEvent, screen } from '@testing-library/react';
import render from '../../../../test-utils/render';
import VitalViewModal from '../VitalViewModal';

vi.mock(
  '../../../../contexts/UserPreferencesContext',
  async importOriginal => ({
    ...(await importOriginal<
      typeof import('../../../../contexts/UserPreferencesContext')
    >()),
    useUserPreferences: () => ({ unitSystem: 'imperial' }),
  })
);

const reading = {
  id: 5,
  patient_id: 1,
  recorded_date: '2025-03-01T12:00:00',
  systolic_bp: 125,
  diastolic_bp: 80,
};

const renderModal = (vital: Record<string, unknown>) => {
  const onEdit = vi.fn();
  const onClose = vi.fn();
  render(
    <VitalViewModal
      isOpen
      onClose={onClose}
      vital={vital}
      onEdit={onEdit}
      practitioners={[]}
      navigate={vi.fn()}
      disableEditTooltip={undefined}
    />
  );
  return { onEdit, onClose };
};

describe('VitalViewModal readings from a blood donation', () => {
  it('says the reading comes from a donation and links to it', () => {
    renderModal({ ...reading, blood_donation_id: 7 });

    expect(
      screen.getByRole('button', { name: /open the blood donation/i })
    ).toBeInTheDocument();
    expect(
      screen.getByText(/this reading comes from a blood donation/i)
    ).toBeInTheDocument();
  });

  it('shows no donation mark on a reading entered by hand', () => {
    renderModal({ ...reading, blood_donation_id: null });

    expect(
      screen.queryByRole('button', { name: /open the blood donation/i })
    ).not.toBeInTheDocument();
  });

  it('edits a hand-entered reading, then closes', () => {
    const { onEdit, onClose } = renderModal({
      ...reading,
      blood_donation_id: null,
    });

    fireEvent.click(screen.getByRole('button', { name: /edit/i }));

    expect(onEdit).toHaveBeenCalled();
    expect(onClose).toHaveBeenCalled();
  });

  it('leaves the modal open when edit goes to the donation', () => {
    // Closing would send the page back to the vitals it just left
    const { onEdit, onClose } = renderModal({
      ...reading,
      blood_donation_id: 7,
    });

    fireEvent.click(screen.getByRole('button', { name: /edit/i }));

    expect(onEdit).toHaveBeenCalled();
    expect(onClose).not.toHaveBeenCalled();
  });

  it('shows the blood pressure value a donation recorded alone', () => {
    renderModal({
      ...reading,
      systolic_bp: 130,
      diastolic_bp: null,
      blood_donation_id: 7,
    });

    expect(screen.getAllByText(/130\/\u2014/)).toHaveLength(2);
  });
});
