import { describe, it, expect, vi, afterEach, beforeEach } from 'vitest';
import { fireEvent, screen, waitFor } from '@testing-library/react';
import render from '../../../test-utils/render';
import VitalsList from '../VitalsList';
import { vitalsService } from '../../../services/medical/vitalsService';
import { timezoneService } from '../../../services/timezoneService';

vi.mock('../../../contexts/UserPreferencesContext', async importOriginal => ({
  ...(await importOriginal<
    typeof import('../../../contexts/UserPreferencesContext')
  >()),
  useUserPreferences: () => ({ unitSystem: 'imperial' }),
}));

describe('VitalsList delete day', () => {
  const original = {
    initialized: timezoneService.initialized,
    timezone: timezoneService.timezone,
  };

  beforeEach(() => {
    timezoneService.initialized = true;
    timezoneService.timezone = 'Pacific/Kiritimati';
  });

  afterEach(() => {
    Object.assign(timezoneService, original);
    vi.restoreAllMocks();
  });

  it("deletes by the server's day, which may not be the browser's", async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    const deleteDay = vi
      .spyOn(vitalsService, 'deleteImportedDay')
      .mockResolvedValue({ deleted_count: 1 });

    // Noon UTC is already the next day at UTC+14
    render(
      <VitalsList
        patientId={1}
        vitalsData={[
          {
            id: 2,
            patient_id: 1,
            recorded_date: '2025-02-23T12:00:00Z',
            blood_glucose: 110,
            import_source: 'dexcom_clarity',
          },
        ]}
        onEdit={vi.fn()}
        onDelete={vi.fn()}
        onView={vi.fn()}
        loading={false}
      />
    );
    fireEvent.click(screen.getByTitle('Delete Day'));

    await waitFor(() =>
      expect(deleteDay).toHaveBeenCalledWith(1, 'dexcom_clarity', '2025-02-24')
    );
  });
});
