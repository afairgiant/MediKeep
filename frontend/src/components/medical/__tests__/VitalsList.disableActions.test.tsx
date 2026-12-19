import { afterEach, beforeEach, describe, it, expect, vi } from 'vitest';
import { fireEvent, screen } from '@testing-library/react';
import render from '../../../test-utils/render';
import VitalsList from '../VitalsList';
import { timezoneService } from '../../../services/timezoneService';

vi.mock('../../../contexts/UserPreferencesContext', async importOriginal => ({
  ...(await importOriginal<
    typeof import('../../../contexts/UserPreferencesContext')
  >()),
  useUserPreferences: () => ({ unitSystem: 'imperial' }),
}));

const manualReading = {
  id: 1,
  patient_id: 1,
  recorded_date: '2025-03-01T09:00:00',
  heart_rate: 70,
};

const importedDay = [
  {
    id: 2,
    patient_id: 1,
    recorded_date: '2025-02-23T08:00:00',
    blood_glucose: 110,
    import_source: 'dexcom_clarity',
  },
  {
    id: 3,
    patient_id: 1,
    recorded_date: '2025-02-23T09:00:00',
    blood_glucose: 120,
    import_source: 'dexcom_clarity',
  },
];

const renderList = (
  vitalsData: Record<string, unknown>[],
  props: Record<string, unknown> = {}
) => {
  const onEdit = vi.fn();
  render(
    <VitalsList
      patientId={1}
      vitalsData={vitalsData}
      onEdit={onEdit}
      onDelete={vi.fn()}
      onView={vi.fn()}
      loading={false}
      {...props}
    />
  );
  return { onEdit };
};

describe('VitalsList disableActions', () => {
  const original = {
    initialized: timezoneService.initialized,
    timezone: timezoneService.timezone,
  };

  beforeEach(() => {
    // Imported readings are grouped by the server's day, which needs its timezone
    timezoneService.initialized = true;
  });

  afterEach(() => {
    Object.assign(timezoneService, original);
  });

  it('runs edit on a manual reading by default', () => {
    const { onEdit } = renderList([manualReading]);

    fireEvent.click(screen.getByTitle('Edit vitals'));

    expect(onEdit).toHaveBeenCalledWith(manualReading);
    expect(screen.getByTitle('Delete vitals')).not.toHaveAttribute(
      'data-disabled'
    );
  });

  it('shows edit and delete disabled, and edit does nothing', () => {
    const { onEdit } = renderList([manualReading], { disableActions: true });

    fireEvent.click(screen.getByTitle('Edit vitals'));

    expect(onEdit).not.toHaveBeenCalled();
    expect(screen.getByTitle('Edit vitals')).toHaveAttribute('data-disabled');
    expect(screen.getByTitle('Edit vitals')).toHaveAttribute(
      'aria-disabled',
      'true'
    );
    expect(screen.getByTitle('Delete vitals')).toHaveAttribute('data-disabled');
    expect(screen.getByTitle('View details')).not.toHaveAttribute(
      'data-disabled'
    );
  });

  it('shows Delete Day enabled on an imported day by default', () => {
    renderList(importedDay);

    expect(screen.getByTitle('Delete Day')).not.toHaveAttribute(
      'data-disabled'
    );
  });

  it('keeps Delete Day disabled until the server timezone has loaded', () => {
    timezoneService.initialized = false;

    renderList(importedDay);

    expect(screen.getByTitle('Delete Day')).toHaveAttribute('data-disabled');
  });

  it('shows Delete Day disabled on an imported day', () => {
    renderList(importedDay, { disableActions: true });

    expect(screen.getByTitle('Delete Day')).toHaveAttribute('data-disabled');
    expect(screen.getByTitle('Delete Day')).toHaveAttribute(
      'aria-disabled',
      'true'
    );
    expect(screen.getByTitle('View details')).not.toHaveAttribute(
      'data-disabled'
    );
  });
});
