import { vi, describe, it, expect, beforeEach, afterEach } from 'vitest';

// Must be before any component imports so ResizeObserver is available
vi.hoisted(() => {
  global.ResizeObserver = class ResizeObserver {
    observe() {}
    unobserve() {}
    disconnect() {}
  };
});

import { render, screen, waitFor, fireEvent } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { MantineProvider } from '@mantine/core';

vi.mock('../../../components/admin/AdminLayout', () => ({
  default: ({ children }) => <div>{children}</div>,
}));
vi.mock('../../../services/logger', () => ({
  default: { info: vi.fn(), error: vi.fn(), warn: vi.fn(), debug: vi.fn() },
}));
vi.mock('../../../hooks/useDateFormat', () => ({
  useDateFormat: () => ({ formatViewerDateTime: d => d }),
}));
vi.mock('../../../hooks/useFeatureFlags', () => ({
  useFeatureFlags: () => ({ flags: { mcp: false }, loading: false }),
}));

const api = vi.hoisted(() => ({
  getActivityLog: vi.fn(),
  getActivityLogFilters: vi.fn(),
  exportActivityLog: vi.fn(),
}));
vi.mock('../../../services/api/adminApi', () => ({ adminApiService: api }));

import AuditLog from '../AuditLog';

// The real date picker, so that the page is given what it really hands over
describe('AuditLog date range', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    // Away from UTC, where a day's start and a UTC midnight are not the same
    vi.stubEnv('TZ', 'America/New_York');
    vi.useFakeTimers({ toFake: ['Date'] });
    vi.setSystemTime(new Date('2026-12-20T17:00:00Z'));
    api.getActivityLog.mockResolvedValue({ items: [], total: 0, page: 1 });
    api.getActivityLogFilters.mockResolvedValue({
      actions: [],
      entity_types: [],
      users: [],
    });
    api.exportActivityLog.mockResolvedValue(new Blob(['csv']));
    global.URL.createObjectURL = vi.fn(() => 'blob:test');
    global.URL.revokeObjectURL = vi.fn();
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllEnvs();
  });

  const pick = async (...days) => {
    render(
      <MemoryRouter>
        <MantineProvider>
          <AuditLog />
        </MantineProvider>
      </MemoryRouter>
    );
    fireEvent.click(
      screen.getByRole('button', { name: 'Filter by date range' })
    );
    for (const day of days) {
      fireEvent.click(
        await screen.findByRole('button', {
          name: `${day} December 2026`,
          hidden: true,
        })
      );
    }
  };

  it('covers both days in full, in the list and in the export', async () => {
    await pick(5, 10);

    const range = {
      start_date: '2026-12-05T05:00:00.000Z',
      end_date: '2026-12-11T04:59:59.999Z',
    };
    await waitFor(() =>
      expect(api.getActivityLog).toHaveBeenLastCalledWith(
        expect.objectContaining(range)
      )
    );
    expect(
      screen.queryByText('Error loading audit log')
    ).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Export CSV/ }));

    await waitFor(() =>
      expect(api.exportActivityLog).toHaveBeenCalledWith(range)
    );
  });

  it('runs from the first day on while no last day is picked', async () => {
    await pick(5);

    await waitFor(() =>
      expect(api.getActivityLog).toHaveBeenLastCalledWith(
        expect.objectContaining({ start_date: '2026-12-05T05:00:00.000Z' })
      )
    );
    expect(api.getActivityLog.mock.lastCall[0]).not.toHaveProperty('end_date');
  });
});
