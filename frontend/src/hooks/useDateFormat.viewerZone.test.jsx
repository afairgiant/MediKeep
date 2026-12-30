import { afterEach, describe, expect, test, vi } from 'vitest';
import { renderHook } from '@testing-library/react';

import { useDateFormat } from './useDateFormat';
import { timezoneService } from '../services/timezoneService';

vi.mock('../contexts/UserPreferencesContext', () => ({
  useUserPreferences: () => ({ dateFormat: 'mdy' }),
}));

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ i18n: { language: 'en' }, t: key => key }),
}));

// Vitest fixes the process zone at startup, so the zones are set on the service
describe('useDateFormat in the viewer zone', () => {
  const original = {
    initialized: timezoneService.initialized,
    timezone: timezoneService.timezone,
  };

  afterEach(() => {
    Object.assign(timezoneService, original);
    vi.restoreAllMocks();
  });

  const setZones = ({ server, viewer }) => {
    timezoneService.initialized = true;
    timezoneService.timezone = server;
    vi.spyOn(timezoneService, 'getViewerTimezone').mockReturnValue(viewer);
  };

  test('formatViewerDateTime shows the viewer zone and names it, whatever the server zone', () => {
    setZones({ server: 'UTC', viewer: 'America/New_York' });
    const { result } = renderHook(() => useDateFormat());

    const text = result.current.formatViewerDateTime('2026-12-15T16:00:00Z');

    expect(text).toContain('11:00 AM');
    expect(text).toContain('EST');
    expect(text).toContain('12/15/2026');
  });

  test('takes the date from the viewer zone too, not only the time', () => {
    setZones({ server: 'America/New_York', viewer: 'Pacific/Auckland' });
    const { result } = renderHook(() => useDateFormat());

    // 03:00Z on December 16 is already the 16th at 4:00 PM in Auckland
    // and still the 15th at 10:00 PM in New York
    const text = result.current.formatViewerDateTime('2026-12-16T03:00:00Z');

    expect(text).toContain('12/16/2026');
    expect(text).toContain('4:00 PM');
  });

  test('formatDateTime still uses the server zone', () => {
    setZones({ server: 'America/New_York', viewer: 'Pacific/Auckland' });
    const { result } = renderHook(() => useDateFormat());

    const text = result.current.formatDateTime('2026-12-16T03:00:00Z');

    expect(text).toContain('12/15/2026');
    expect(text).toContain('10:00 PM');
  });
});
