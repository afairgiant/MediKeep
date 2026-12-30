import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, renderHook } from '@testing-library/react';

import { useTimezoneReady } from './useTimezoneReady';
import { timezoneService } from '../services/timezoneService';

vi.mock('../services/apiClient', () => ({
  apiClient: {
    get: vi.fn().mockResolvedValue({
      data: { facility_timezone: 'America/New_York' },
    }),
  },
}));

describe('useTimezoneReady', () => {
  const original = {
    initialized: timezoneService.initialized,
    timezone: timezoneService.timezone,
  };

  afterEach(() => {
    Object.assign(timezoneService, original);
  });

  it('is false until the server timezone loads, then renders again as true', async () => {
    timezoneService.initialized = false;
    const { result } = renderHook(() => useTimezoneReady());
    expect(result.current).toBe(false);

    await act(async () => {
      await timezoneService.init();
    });

    expect(result.current).toBe(true);
  });
});
