import { vi, describe, it, expect, beforeEach, afterEach } from 'vitest';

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
import { MemoryRouter } from 'react-router-dom';
import { MantineProvider } from '@mantine/core';

// Mock AdminLayout
vi.mock('../../components/admin/AdminLayout', () => ({
  default: ({ children }) => <div data-testid="admin-layout">{children}</div>,
}));

// Mock ThemeContext (avoids matchMedia issues)
vi.mock('../../contexts/ThemeContext', () => ({
  useTheme: () => ({ theme: 'light', toggleTheme: vi.fn() }),
  MantineIntegratedThemeProvider: ({ children }) => children,
}));

// Mock logger
vi.mock('../../services/logger', () => ({
  default: { info: vi.fn(), error: vi.fn(), warn: vi.fn(), debug: vi.fn() },
}));

// Mock useDateFormat
vi.mock('../../hooks/useDateFormat', () => ({
  useDateFormat: () => ({
    formatDateTime: d => d || '-',
    formatViewerDateTime: d => d || '-',
    formatDate: d => d || '-',
  }),
}));

// The deployment's feature flags, and whether they have loaded yet
const flags = vi.hoisted(() => ({ mcp: false, loading: false }));
vi.mock('../../hooks/useFeatureFlags', () => ({
  useFeatureFlags: () => ({
    flags: { mcp: flags.mcp },
    loading: flags.loading,
  }),
}));

const mockNavigate = vi.fn();
vi.mock('react-router-dom', async importOriginal => ({
  ...(await importOriginal()),
  useNavigate: () => mockNavigate,
}));

// Mock the admin API service
const mockGetActivityLog = vi.fn();
const mockGetActivityLogEntry = vi.fn();
const mockGetActivityLogFilters = vi.fn();
const mockExportActivityLog = vi.fn();

vi.mock('../../services/api/adminApi', () => ({
  adminApiService: {
    getActivityLog: (...args) => mockGetActivityLog(...args),
    getActivityLogEntry: (...args) => mockGetActivityLogEntry(...args),
    getActivityLogFilters: (...args) => mockGetActivityLogFilters(...args),
    exportActivityLog: (...args) => mockExportActivityLog(...args),
  },
  default: {
    getActivityLog: (...args) => mockGetActivityLog(...args),
    getActivityLogFilters: (...args) => mockGetActivityLogFilters(...args),
    exportActivityLog: (...args) => mockExportActivityLog(...args),
  },
}));

// Mock @mantine/dates (DatePickerInput uses complex internals)
vi.mock('@mantine/dates', () => ({
  DatePickerInput: ({
    value: _value,
    onChange: _onChange,
    placeholder,
    ...props
  }) => (
    <input
      data-testid="date-range-input"
      placeholder={placeholder}
      onChange={() => {}}
      {...props}
    />
  ),
}));

import AuditLog from './AuditLog';

const mockFilters = {
  actions: [
    { value: 'created', label: 'Created' },
    { value: 'deleted', label: 'Deleted' },
    { value: 'updated', label: 'Updated' },
  ],
  entity_types: [
    { value: 'patient', label: 'Patient' },
    { value: 'medication', label: 'Medication' },
  ],
  users: [{ value: 1, label: 'admin' }],
};

const FIREFOX =
  'Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:131.0) Gecko/20100101 Firefox/131.0';

const mockData = {
  items: [
    {
      id: 1,
      user_id: 1,
      username: 'admin',
      action: 'created',
      entity_type: 'patient',
      entity_type_display: 'Patient',
      entity_id: 42,
      description: 'Created patient record for John Doe',
      timestamp: '2024-01-15T10:30:00',
      ip_address: '127.0.0.1',
      user_agent: FIREFOX,
    },
    {
      id: 2,
      user_id: 1,
      username: 'admin',
      action: 'deleted',
      entity_type: 'medication',
      entity_type_display: 'Medication',
      entity_id: 10,
      description: 'Deleted medication record',
      timestamp: '2024-01-15T09:00:00',
      ip_address: '127.0.0.1',
      user_agent: FIREFOX,
    },
  ],
  total: 2,
  page: 1,
  per_page: 50,
  total_pages: 1,
};

const emptyData = {
  items: [],
  total: 0,
  page: 1,
  per_page: 50,
  total_pages: 1,
};

function renderAuditLog(address = '/admin/audit-log') {
  return render(
    <MemoryRouter initialEntries={[address]}>
      <MantineProvider>
        <AuditLog />
      </MantineProvider>
    </MemoryRouter>
  );
}

describe('AuditLog', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    flags.mcp = false;
    flags.loading = false;
    mockGetActivityLogFilters.mockResolvedValue(mockFilters);
    mockGetActivityLog.mockResolvedValue(mockData);
    mockExportActivityLog.mockResolvedValue(
      new Blob(['csv,data'], { type: 'text/csv' })
    );

    global.URL.createObjectURL = vi.fn(() => 'blob:test');
    global.URL.revokeObjectURL = vi.fn();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('renders loading state initially', () => {
    mockGetActivityLog.mockReturnValue(new Promise(() => {}));
    renderAuditLog();

    expect(screen.getByText('Loading audit log...')).toBeInTheDocument();
  });

  it('ignores an older list answer that arrives late', async () => {
    let answerFirst;
    mockGetActivityLog.mockReturnValueOnce(
      new Promise(resolve => {
        answerFirst = resolve;
      })
    );
    renderAuditLog();

    fireEvent.change(screen.getByLabelText('Search activity log'), {
      target: { value: 'record' },
    });
    await screen.findByText('Deleted medication record');
    await act(async () => answerFirst(emptyData));

    expect(screen.getByText('Deleted medication record')).toBeInTheDocument();
  });

  it('renders data table with entries', async () => {
    renderAuditLog();

    await waitFor(() => {
      expect(
        screen.getByText('Created patient record for John Doe')
      ).toBeInTheDocument();
    });

    expect(screen.getByText('Deleted medication record')).toBeInTheDocument();
    // The mock t() returns the string fallback without interpolation
    expect(screen.getByText(/Showing .* of .* results/)).toBeInTheDocument();
  });

  it('renders page header', async () => {
    renderAuditLog();

    await waitFor(() => {
      expect(screen.getByText('Audit Log')).toBeInTheDocument();
    });

    expect(
      screen.getByText('Complete activity trail for compliance and auditing')
    ).toBeInTheDocument();
  });

  it('renders empty state when no results', async () => {
    mockGetActivityLog.mockResolvedValue(emptyData);
    renderAuditLog();

    await waitFor(() => {
      expect(screen.getByText('No activity logs found')).toBeInTheDocument();
    });
  });

  it('search input triggers API call with debounce', async () => {
    renderAuditLog();

    await waitFor(() => {
      expect(mockGetActivityLog).toHaveBeenCalledTimes(1);
    });

    const searchInput = screen.getByPlaceholderText('Search descriptions...');
    fireEvent.change(searchInput, { target: { value: 'patient' } });

    await waitFor(() => {
      expect(mockGetActivityLog).toHaveBeenCalledWith(
        expect.objectContaining({ search: 'patient' })
      );
    });
  });

  it('export button triggers download', async () => {
    renderAuditLog();

    await waitFor(() => {
      expect(screen.getByText('Export CSV')).toBeInTheDocument();
    });

    fireEvent.click(screen.getByText('Export CSV'));

    await waitFor(() => {
      expect(mockExportActivityLog).toHaveBeenCalled();
    });
  });

  it('fetches filters on mount', async () => {
    renderAuditLog();

    await waitFor(() => {
      expect(mockGetActivityLogFilters).toHaveBeenCalledTimes(1);
    });
  });

  it('renders error state with retry', async () => {
    mockGetActivityLog.mockRejectedValueOnce(new Error('Network error'));
    renderAuditLog();

    await waitFor(() => {
      expect(screen.getByText('Error loading audit log')).toBeInTheDocument();
    });

    expect(screen.getByText('Retry')).toBeInTheDocument();
  });

  it('renders action badges with correct text', async () => {
    renderAuditLog();

    await waitFor(() => {
      expect(screen.getByText('created')).toBeInTheDocument();
      expect(screen.getByText('deleted')).toBeInTheDocument();
    });
  });

  it('renders entity type display names', async () => {
    renderAuditLog();

    await waitFor(() => {
      expect(screen.getAllByText('Patient').length).toBeGreaterThan(0);
      expect(screen.getAllByText('Medication').length).toBeGreaterThan(0);
    });
  });

  it('renders link icon for entries with entity_id and linkable type', async () => {
    renderAuditLog();

    await waitFor(() => {
      expect(
        screen.getByText('Created patient record for John Doe')
      ).toBeInTheDocument();
    });

    // First entry (created/patient) should have a link, second (deleted/medication) should not
    const linkButtons = screen.getAllByRole('button', { name: /^View / });
    expect(linkButtons.length).toBe(1);
  });

  it('does not render link for deleted entries', async () => {
    const deletedOnlyData = {
      items: [mockData.items[1]], // deleted medication entry
      total: 1,
      page: 1,
      per_page: 50,
      total_pages: 1,
    };
    mockGetActivityLog.mockResolvedValue(deletedOnlyData);
    renderAuditLog();

    await waitFor(() => {
      expect(screen.getByText('Deleted medication record')).toBeInTheDocument();
    });

    // entity_id should show as plain text, not a link button
    expect(
      screen.queryByRole('button', { name: /^View / })
    ).not.toBeInTheDocument();
    expect(screen.getByText('10')).toBeInTheDocument();
  });

  it('renders dash for entries without entity_id', async () => {
    const dataWithNoEntityId = {
      ...mockData,
      items: [{ ...mockData.items[0], entity_id: null, entity_type: 'system' }],
      total: 1,
    };
    mockGetActivityLog.mockResolvedValue(dataWithNoEntityId);
    renderAuditLog();

    await waitFor(() => {
      expect(screen.getByText('-')).toBeInTheDocument();
    });
  });

  it('pagination changes page', async () => {
    const paginatedData = {
      ...mockData,
      total: 100,
      total_pages: 2,
    };
    mockGetActivityLog.mockResolvedValue(paginatedData);

    renderAuditLog();

    await waitFor(() => {
      expect(
        screen.getByText('Created patient record for John Doe')
      ).toBeInTheDocument();
    });

    const page2Button = screen.getByRole('button', { name: '2' });
    fireEvent.click(page2Button);

    await waitFor(() => {
      expect(mockGetActivityLog).toHaveBeenCalledWith(
        expect.objectContaining({ page: 2 })
      );
    });
  });
});

describe('AuditLog device column', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockGetActivityLogFilters.mockResolvedValue(mockFilters);
  });

  it('names the device, keeping the raw user agent on hover', async () => {
    mockGetActivityLog.mockResolvedValue(mockData);
    renderAuditLog();

    expect(await screen.findByText('Device')).toBeInTheDocument();
    for (const cell of await screen.findAllByText('device.name')) {
      expect(cell).toHaveAttribute('title', FIREFOX);
    }
  });

  it('shows a dash when no user agent was recorded', async () => {
    mockGetActivityLog.mockResolvedValue({
      ...mockData,
      items: [{ ...mockData.items[0], user_agent: null }],
      total: 1,
    });
    renderAuditLog();

    await screen.findByText('Created patient record for John Doe');
    expect(screen.queryByText('device.name')).not.toBeInTheDocument();
    expect(screen.getByText('-')).toBeInTheDocument();
  });
});

describe('AuditLog failed sign-ins', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockGetActivityLogFilters.mockResolvedValue(mockFilters);
    mockGetActivityLog.mockResolvedValue({
      ...mockData,
      items: [
        {
          id: 3,
          user_id: null,
          username: 'Unknown user',
          action: 'login_failed',
          entity_type: 'user',
          entity_type_display: 'User',
          entity_id: null,
          description: 'Failed sign-in (unknown username): unknown username',
          timestamp: '2024-01-15T11:00:00',
          ip_address: '127.0.0.1',
          failure_reason: 'unknown_user',
        },
      ],
      total: 1,
    });
  });

  it('shows a failed sign-in label with the reason', async () => {
    renderAuditLog();

    expect(
      await screen.findByText('auditLog.actions.login_failed')
    ).toBeInTheDocument();
    expect(screen.getByTestId('failed-sign-in-reason')).toHaveTextContent(
      'unknown_user'
    );
  });

  it('names an unknown username as an unknown user, not System', async () => {
    renderAuditLog();

    expect(
      await screen.findByText('admin:auditLog.unknownUser')
    ).toBeInTheDocument();
    expect(screen.queryByText('System')).not.toBeInTheDocument();
  });
});

describe('AuditLog agent activity', () => {
  const agentEntry = (id, extra) => ({
    id,
    user_id: 1,
    username: 'admin',
    action: 'viewed',
    entity_type: 'patient',
    entity_type_display: 'Patient',
    entity_id: null,
    description: `Agent read ${id}`,
    timestamp: '2024-01-15T11:00:00',
    ip_address: '127.0.0.1',
    actor_type: 'mcp',
    agent_token_name: 'Laptop',
    agent_client: 'Claude Desktop',
    ...extra,
  });

  beforeEach(() => {
    vi.clearAllMocks();
    flags.mcp = true;
    flags.loading = false;
    mockGetActivityLogFilters.mockResolvedValue(mockFilters);
    mockExportActivityLog.mockResolvedValue(new Blob(['csv']));
    global.URL.createObjectURL = vi.fn(() => 'blob:test');
    global.URL.revokeObjectURL = vi.fn();
    mockGetActivityLog.mockResolvedValue({
      ...mockData,
      items: [
        agentEntry(5),
        agentEntry(6, { agent_client: null }),
        agentEntry(7, { agent_token_name: null, agent_client: null }),
        mockData.items[0],
      ],
      total: 4,
    });
  });

  it('says which token, and which client, an agent acted through', async () => {
    renderAuditLog();

    expect(
      await screen.findByText('via MCP: Laptop (Claude Desktop)')
    ).toBeInTheDocument();
    expect(screen.getByText('via MCP: Laptop')).toBeInTheDocument();
    expect(screen.getByText('via MCP')).toBeInTheDocument();
  });

  it("adds nothing to a person's entry", async () => {
    mockGetActivityLog.mockResolvedValue({
      ...mockData,
      items: [mockData.items[0]],
      total: 1,
    });
    renderAuditLog();

    await screen.findByText('Created patient record for John Doe');

    expect(screen.queryByText(/via MCP/)).not.toBeInTheDocument();
  });

  it('keeps the attribution of past entries when the feature is off', async () => {
    flags.mcp = false;
    renderAuditLog();

    expect(
      await screen.findByText('via MCP: Laptop (Claude Desktop)')
    ).toBeInTheDocument();
  });

  it('offers the agent filter only when the feature is on', async () => {
    flags.mcp = false;
    const { unmount } = renderAuditLog();
    await screen.findByText('Agent read 5');

    expect(screen.queryByPlaceholderText('Who acted')).toBeNull();

    unmount();
    flags.mcp = true;
    renderAuditLog();

    expect(await screen.findByPlaceholderText('Who acted')).toBeInTheDocument();
  });

  it('asks only for agent entries, in the list and in the export', async () => {
    renderAuditLog();
    await waitFor(() => expect(mockGetActivityLog).toHaveBeenCalledTimes(1));
    expect(mockGetActivityLog.mock.calls[0][0]).not.toHaveProperty(
      'actor_type'
    );

    fireEvent.click(await screen.findByPlaceholderText('Who acted'));
    fireEvent.click(
      await screen.findByRole('option', {
        name: 'AI agents only (MCP)',
        hidden: true,
      })
    );

    await waitFor(() =>
      expect(mockGetActivityLog).toHaveBeenLastCalledWith(
        expect.objectContaining({ actor_type: 'mcp' })
      )
    );

    fireEvent.click(screen.getByRole('button', { name: /Export CSV/ }));

    await waitFor(() =>
      expect(mockExportActivityLog).toHaveBeenCalledWith(
        expect.objectContaining({ actor_type: 'mcp' })
      )
    );
  });

  describe('device column', () => {
    const only = entry =>
      mockGetActivityLog.mockResolvedValue({
        ...mockData,
        items: [entry],
        total: 1,
      });

    it('calls an agent an MCP client, not an unknown browser', async () => {
      only(agentEntry(5, { user_agent: 'python-httpx/0.27.0' }));
      renderAuditLog();

      const cell = await screen.findByText('device.mcpClient');

      expect(cell).toHaveAttribute('title', 'python-httpx/0.27.0');
      expect(screen.queryByText('device.unknown')).not.toBeInTheDocument();
    });

    it('does so when the client sent no user agent at all', async () => {
      only(agentEntry(5, { user_agent: null }));
      renderAuditLog();

      const cell = await screen.findByText('device.mcpClient');

      expect(cell).not.toHaveAttribute('title');
    });

    it('does so even when the user agent looks like a browser', async () => {
      only(agentEntry(5, { user_agent: FIREFOX }));
      renderAuditLog();

      expect(await screen.findByText('device.mcpClient')).toBeInTheDocument();
      expect(screen.queryByText('device.name')).not.toBeInTheDocument();
    });

    it("still names a person's browser", async () => {
      only({ ...mockData.items[0], user_agent: FIREFOX });
      renderAuditLog();

      expect(await screen.findByText('device.name')).toBeInTheDocument();
      expect(screen.queryByText('device.mcpClient')).not.toBeInTheDocument();
    });
  });

  describe('opened by a link', () => {
    it('starts with that user and the agent filter applied', async () => {
      renderAuditLog('/admin/audit-log?user=3&actor=mcp');

      await waitFor(() => expect(mockGetActivityLog).toHaveBeenCalled());

      expect(mockGetActivityLog).toHaveBeenCalledTimes(1);
      expect(mockGetActivityLog).toHaveBeenCalledWith(
        expect.objectContaining({ user_id: '3', actor_type: 'mcp' })
      );
      // Shown as active, even for a user the filter list does not know
      expect(
        await screen.findByRole('button', { name: /Clear Filters/ })
      ).toBeInTheDocument();
    });

    it('ignores the agent filter when the feature is off', async () => {
      flags.mcp = false;
      renderAuditLog('/admin/audit-log?user=3&actor=mcp');

      await waitFor(() => expect(mockGetActivityLog).toHaveBeenCalled());

      const params = mockGetActivityLog.mock.calls[0][0];
      expect(params).toHaveProperty('user_id', '3');
      expect(params).not.toHaveProperty('actor_type');
    });

    it.each([
      '?user=abc',
      '?user=0',
      '?user=3;5',
      '?user=99999999999',
      '?actor=human',
      '?actor=MCP',
    ])('ignores a value it does not understand (%s)', async query => {
      renderAuditLog(`/admin/audit-log${query}`);

      await waitFor(() => expect(mockGetActivityLog).toHaveBeenCalled());

      const params = mockGetActivityLog.mock.calls[0][0];
      expect(params).not.toHaveProperty('user_id');
      expect(params).not.toHaveProperty('actor_type');
    });

    it('waits for the flags, so it never shows unfiltered entries first', async () => {
      flags.loading = true;
      const { rerender } = renderAuditLog('/admin/audit-log?actor=mcp');
      await new Promise(resolve => setTimeout(resolve, 50));

      expect(mockGetActivityLog).not.toHaveBeenCalled();

      flags.loading = false;
      rerender(
        <MemoryRouter initialEntries={['/admin/audit-log?actor=mcp']}>
          <MantineProvider>
            <AuditLog />
          </MantineProvider>
        </MemoryRouter>
      );

      await waitFor(() => expect(mockGetActivityLog).toHaveBeenCalledTimes(1));
      expect(mockGetActivityLog).toHaveBeenCalledWith(
        expect.objectContaining({ actor_type: 'mcp' })
      );
    });
  });
});

describe('AuditLog record dialog', () => {
  const entry = extra => ({ ...mockData.items[0], ...extra });
  const show = (...items) => {
    mockGetActivityLog.mockResolvedValue({
      ...mockData,
      items,
      total: items.length,
    });
    renderAuditLog();
  };
  const openRow = async description => {
    fireEvent.click(await screen.findByText(description));
    return screen.findByRole('dialog');
  };
  // A field is its label followed by its value
  const field = (dialog, label) =>
    within(dialog).getByText(label).parentElement;

  beforeEach(() => {
    vi.clearAllMocks();
    flags.mcp = false;
    flags.loading = false;
    mockGetActivityLogFilters.mockResolvedValue(mockFilters);
  });

  it('shows the whole entry when its row is clicked', async () => {
    const description = `Admin reset password for user: ${'x'.repeat(80)}`;
    show(entry({ description }));

    const dialog = await openRow(description);

    expect(within(dialog).getByText('Audit record')).toBeInTheDocument();
    expect(within(dialog).getByText(description)).toBeInTheDocument();
    expect(field(dialog, 'IP address')).toHaveTextContent('127.0.0.1');
    expect(field(dialog, 'Affected record')).toHaveTextContent('Patient #42');
    expect(within(dialog).getByText(FIREFOX)).toBeInTheDocument();
    expect(mockNavigate).not.toHaveBeenCalled();

    fireEvent.click(
      within(dialog).getByRole('button', { name: 'Open record' })
    );

    expect(mockNavigate).toHaveBeenCalledWith(
      '/admin/models/patient/42',
      expect.anything()
    );
  });

  it('opens a deleted entry, with no record to open', async () => {
    show(mockData.items[1]);

    const dialog = await openRow('Deleted medication record');

    expect(field(dialog, 'Affected record')).toHaveTextContent(
      'Medication #10'
    );
    expect(
      within(dialog).queryByRole('button', { name: 'Open record' })
    ).not.toBeInTheDocument();
  });

  it('keeps the link icon going straight to the record', async () => {
    show(mockData.items[0]);
    const icon = await screen.findByRole('button', { name: /^View / });

    // Enter on a button becomes a click unless a handler above cancels it
    expect(fireEvent.keyDown(icon, { key: 'Enter' })).toBe(true);
    fireEvent.click(icon);

    expect(mockNavigate).toHaveBeenCalledWith(
      '/admin/models/patient/42',
      expect.anything()
    );
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it.each(['Enter', ' '])('opens from the keyboard (%j)', async key => {
    show(mockData.items[1]);
    const row = (await screen.findByText('Deleted medication record')).closest(
      'tr'
    );

    fireEvent.keyDown(row, { key });

    expect(await screen.findByRole('dialog')).toBeInTheDocument();
  });

  it('asks for no details when an entry can have none', async () => {
    // "method" means the parser here, which is not shown
    show(entry({ action: 'pdf_ocr_extraction', entity_type: 'lab_result' }));

    const dialog = await openRow('Created patient record for John Doe');

    expect(mockGetActivityLogEntry).not.toHaveBeenCalled();
    expect(within(dialog).queryByText('Details')).not.toBeInTheDocument();
  });

  it('shows only the chosen details of an agent entry', async () => {
    mockGetActivityLogEntry.mockResolvedValue({
      details: {
        tool: 'list_records',
        returned: 0,
        mcp_token_prefix: 'mk_ab12',
        category: 'lab_results',
        mcp_client: 'Claude Desktop',
      },
    });
    show(
      entry({
        action: 'viewed',
        actor_type: 'mcp',
        agent_token_name: 'A token with a name too long to fit a table cell',
      })
    );

    const dialog = await openRow('Created patient record for John Doe');
    await within(dialog).findByText('list_records');

    expect(mockGetActivityLogEntry).toHaveBeenCalledWith(1);
    expect(field(dialog, 'Records returned')).toHaveTextContent('0');
    expect(field(dialog, 'Token prefix')).toHaveTextContent('mk_ab12');
    expect(within(dialog).queryByText('lab_results')).not.toBeInTheDocument();
  });

  it.each([
    [
      { action: 'login', entity_type: 'user' },
      { method: 'backup_code' },
      'Sign-in method',
      'backup_code',
    ],
    [
      { action: 'updated', entity_type: 'tag' },
      {
        operation: 'rename',
        records_changed: { medication: 2, lab_result: 1 },
      },
      'Records changed',
      'Medication: 2, lab result: 1',
    ],
    [
      { action: 'updated', entity_type: 'user' },
      { revoked_count: '2' },
      'AI access tokens revoked',
      '2',
    ],
    [
      { action: 'maintenance_completed', entity_type: 'system' },
      { deleted: 44, cutoff: '2026-11-20T17:38:05+00:00' },
      'Entries deleted',
      '44',
    ],
    [
      { action: 'sign_in_lockout_cleared', entity_type: 'user' },
      { ended_at: '2026-11-20T17:38:05+00:00' },
      'Lockout ended',
      '2026-11-20T17:38:05+00:00',
    ],
  ])('shows the details of %o', async (extra, details, label, value) => {
    mockGetActivityLogEntry.mockResolvedValue({ details });
    show(entry(extra));

    const dialog = await openRow('Created patient record for John Doe');

    await within(dialog).findByText(label);
    expect(field(dialog, label)).toHaveTextContent(value);
  });

  it('leaves out the section when nothing is stored', async () => {
    mockGetActivityLogEntry.mockResolvedValue({ details: null });
    show(entry({ action: 'login' }));

    const dialog = await openRow('Created patient record for John Doe');

    await waitFor(() =>
      expect(within(dialog).queryByText('Details')).not.toBeInTheDocument()
    );
  });

  it('says when the details cannot be loaded, and tries again', async () => {
    mockGetActivityLogEntry
      .mockRejectedValueOnce(new Error('Network error'))
      .mockResolvedValue({ details: { method: 'password' } });
    show(entry({ action: 'login' }));

    const dialog = await openRow('Created patient record for John Doe');
    await within(dialog).findByText('The details could not be loaded.');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Retry' }));

    expect(await within(dialog).findByText('password')).toBeInTheDocument();
  });
});
