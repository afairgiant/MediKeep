import { vi, describe, it, expect, beforeEach } from 'vitest';

// Must be before any component imports so ResizeObserver is available
vi.hoisted(() => {
  global.ResizeObserver = class ResizeObserver {
    observe() {}
    unobserve() {}
    disconnect() {}
  };
});

import {
  act,
  render,
  screen,
  waitFor,
  fireEvent,
  within,
} from '@testing-library/react';
import { MemoryRouter, Route, Routes, useNavigate } from 'react-router-dom';
import { MantineProvider } from '@mantine/core';

vi.mock('../../../components/admin/AdminLayout', () => ({
  default: ({ children }) => <div>{children}</div>,
}));
vi.mock('../../../components/auth', () => ({
  AdminResetPasswordModal: () => null,
}));
vi.mock('../../../contexts/AuthContext', () => ({
  useAuth: () => ({ logout: vi.fn() }),
}));
vi.mock('../../../services/logger', () => ({
  default: { info: vi.fn(), error: vi.fn(), warn: vi.fn(), debug: vi.fn() },
}));
vi.mock('../../../hooks/useDateFormat', () => ({
  useDateFormat: () => ({
    formatDateTime: d => d,
    formatViewerDateTime: d => d,
  }),
}));
vi.mock('../../../hooks/useFeatureFlags', () => ({
  useFeatureFlags: () => ({ flags: { mcp: false }, loading: false }),
}));
vi.mock('@mantine/dates', () => ({ DatePickerInput: () => null }));

const api = vi.hoisted(() => ({
  getActivityLog: vi.fn(),
  getActivityLogFilters: vi.fn(),
  getActivityLogEntry: vi.fn(),
  getModelMetadata: vi.fn(),
  getModelRecord: vi.fn(),
}));
vi.mock('../../../services/api/adminApi', () => ({ adminApiService: api }));

import AuditLog from '../AuditLog';
import ModelView from '../ModelView';
import ModelEdit from '../ModelEdit';

const entry = {
  id: 7,
  user_id: 1,
  username: 'admin',
  action: 'created',
  entity_type: 'patient',
  entity_type_display: 'Patient',
  entity_id: 42,
  description: 'Created patient record',
  timestamp: '2026-01-15T10:30:00+00:00',
};

// Stands in for the browser's own Back button
const BrowserBack = () => {
  const navigate = useNavigate();
  return <button onClick={() => navigate(-1)}>browser back</button>;
};

const show = (address = '/admin/audit-log') =>
  render(
    <MemoryRouter initialEntries={[address]}>
      <MantineProvider>
        <BrowserBack />
        <Routes>
          <Route path="/admin/audit-log" element={<AuditLog />} />
          <Route path="/admin/models/:modelName" element={<p>model list</p>} />
          <Route
            path="/admin/models/:modelName/:recordId"
            element={<ModelView />}
          />
          <Route
            path="/admin/models/:modelName/:recordId/edit"
            element={<ModelEdit />}
          />
        </Routes>
      </MantineProvider>
    </MemoryRouter>
  );

const click = async name =>
  fireEvent.click(await screen.findByRole('button', { name }));

/** Page 2, searched, with the entry's dialog open. */
const openFromDialog = async () => {
  show();
  fireEvent.change(screen.getByLabelText('Search activity log'), {
    target: { value: 'patient' },
  });
  await waitFor(() =>
    expect(api.getActivityLog).toHaveBeenLastCalledWith(
      expect.objectContaining({ search: 'patient' })
    )
  );
  await click('2');
  await waitFor(() =>
    expect(api.getActivityLog).toHaveBeenLastCalledWith(
      expect.objectContaining({ page: 2 })
    )
  );
  fireEvent.click(screen.getByText('Created patient record'));
  fireEvent.click(
    within(await screen.findByRole('dialog')).getByRole('button', {
      name: 'Open record',
    })
  );
  await screen.findByText('View Patient');
  api.getActivityLog.mockClear();
};

/** Back on page 2 with the search, and the same dialog open again. */
const expectRestored = async () => {
  const dialog = await screen.findByRole('dialog');
  expect(
    within(dialog).getByText('Created patient record')
  ).toBeInTheDocument();
  expect(api.getActivityLogEntry).toHaveBeenCalledWith(7);
  expect(screen.getByDisplayValue('patient')).toBeInTheDocument();
  await waitFor(() => expect(api.getActivityLog).toHaveBeenCalled());
  // Past the search debounce, so a late reset to page 1 would be seen
  await new Promise(resolve => setTimeout(resolve, 400));
  for (const [params] of api.getActivityLog.mock.calls) {
    expect(params).toMatchObject({ page: 2, search: 'patient' });
  }
};

describe('Back from a record opened in the audit log', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    api.getActivityLog.mockResolvedValue({
      items: [entry],
      total: 100,
      page: 1,
      per_page: 50,
      total_pages: 2,
    });
    api.getActivityLogFilters.mockResolvedValue({
      actions: [],
      entity_types: [],
      users: [],
    });
    api.getActivityLogEntry.mockResolvedValue({ ...entry, details: null });
    api.getModelMetadata.mockResolvedValue({
      display_name: 'Patient',
      fields: [],
    });
    api.getModelRecord.mockResolvedValue({ id: 42 });
  });

  it('returns to the audit record it was opened from', async () => {
    await openFromDialog();

    await click('Back');

    await expectRestored();
  });

  it("returns there with the browser's own Back button too", async () => {
    await openFromDialog();

    await click('browser back');

    await expectRestored();
  });

  it('still returns there after a visit to the edit page', async () => {
    await openFromDialog();
    await click(/edit/i);
    await click('Cancel');
    await screen.findByText('View Patient');

    await click('Back');

    await expectRestored();
  });

  it('returns there when the record can no longer be loaded', async () => {
    api.getModelRecord.mockRejectedValue(new Error('Record not found'));
    show();
    fireEvent.click(
      await screen.findByRole('button', { name: /^View |viewRecordAriaLabel/ })
    );
    await screen.findByText('Record not found');

    await click('Back');

    expect(
      await screen.findByText('Created patient record')
    ).toBeInTheDocument();
  });

  it('returns to the list, with no dialog, from the link icon', async () => {
    show();
    fireEvent.click(await screen.findByRole('button', { name: /^View / }));

    await click('Back');

    await screen.findByText('Created patient record');
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(api.getActivityLogEntry).not.toHaveBeenCalled();
  });

  it('starts at page 1 for a search not yet applied when leaving', async () => {
    show();
    await click('2');
    await waitFor(() =>
      expect(api.getActivityLog).toHaveBeenLastCalledWith(
        expect.objectContaining({ page: 2 })
      )
    );
    await screen.findByRole('button', { name: /^View / });
    // No wait between the two, so the search debounce cannot have run
    fireEvent.change(screen.getByLabelText('Search activity log'), {
      target: { value: 'patient' },
    });
    fireEvent.click(screen.getByRole('button', { name: /^View / }));
    await screen.findByText('View Patient');
    api.getActivityLog.mockClear();

    await click('Back');

    await screen.findByText('Created patient record');
    expect(screen.getByDisplayValue('patient')).toBeInTheDocument();
    for (const [params] of api.getActivityLog.mock.calls) {
      expect(params).toMatchObject({ page: 1, search: 'patient' });
    }
    expect(api.getActivityLog).toHaveBeenCalled();
  });

  it('goes to the model list from a record opened any other way', async () => {
    show('/admin/models/patient/42');

    await click('Back');

    expect(await screen.findByText('model list')).toBeInTheDocument();
  });

  it('keeps a row picked while the return was still loading', async () => {
    const other = { ...entry, id: 8, description: 'Updated patient record' };
    api.getActivityLog.mockResolvedValue({
      items: [entry, other],
      total: 100,
      page: 1,
      per_page: 50,
      total_pages: 2,
    });
    let answer;
    api.getActivityLogEntry.mockReturnValue(
      new Promise(resolve => {
        answer = resolve;
      })
    );
    await openFromDialog();
    await click('Back');

    fireEvent.click(await screen.findByText('Updated patient record'));
    await act(async () => answer({ ...entry, details: null }));

    const dialog = await screen.findByRole('dialog');
    expect(
      within(dialog).getByText('Updated patient record')
    ).toBeInTheDocument();
    expect(
      within(dialog).queryByText('Created patient record')
    ).not.toBeInTheDocument();
  });

  it('says so if the entry has gone by the time of the return', async () => {
    api.getActivityLogEntry.mockRejectedValue(new Error('not found'));
    await openFromDialog();

    await click('Back');

    await screen.findByText('Created patient record');
    await waitFor(() => expect(api.getActivityLogEntry).toHaveBeenCalled());
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });
});
