import type { ReactNode } from 'react';
import { vi } from 'vitest';
import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import render from '../../../test-utils/render';
import McpAdmin from '../McpAdmin';

const flags = vi.hoisted(() => ({ mcp: true }));
const api = vi.hoisted(() => ({
  getMcpAdminStatus: vi.fn(),
  setMcpInstanceEnabled: vi.fn(),
  setMcpTokenMaxDays: vi.fn(),
}));

// The list and the dialog have their own tests; the page only connects them
vi.mock('../../../components/admin/mcp/McpUsersPanel', () => ({
  default: ({
    revision,
    onManage,
  }: {
    revision: number;
    onManage: (_id: number) => void;
  }) => (
    <button type="button" onClick={() => onManage(7)}>
      users {revision}
    </button>
  ),
}));
vi.mock('../../../components/admin/UserDetailsDialog', () => ({
  default: ({
    userId,
    tab,
    onChanged,
  }: {
    userId: number;
    tab: string;
    onChanged: () => void;
  }) => (
    <button type="button" onClick={onChanged}>
      dialog for {userId} on {tab}
    </button>
  ),
}));

vi.mock('../../../components/admin/AdminLayout', () => ({
  default: ({ children }: { children: ReactNode }) => <div>{children}</div>,
}));
vi.mock('../../../hooks/useFeatureFlags', () => ({
  useFeatureFlags: () => ({ flags, loading: false }),
}));
vi.mock('../../../services/api/mcpAdminApi', () => api);

const SWITCH = 'Allow AI access (MCP) on this instance';
const LIFETIME = 'Longest token lifetime (days)';

const status = (overrides = {}) => ({
  instance_enabled: false,
  token_max_days: 365,
  token_max_days_limit: 9125,
  ...overrides,
});

const LocationProbe = () => (
  <div data-testid="location">{useLocation().pathname}</div>
);

const renderPage = () =>
  render(
    <MemoryRouter initialEntries={['/admin/mcp']}>
      <Routes>
        <Route path="/admin/mcp" element={<McpAdmin />} />
        <Route path="*" element={<LocationProbe />} />
      </Routes>
    </MemoryRouter>,
    { skipRouter: true }
  );

beforeEach(() => {
  flags.mcp = true;
  api.getMcpAdminStatus.mockReset();
  api.setMcpInstanceEnabled.mockReset();
  api.setMcpTokenMaxDays.mockReset();
});

test('redirects to the admin dashboard when the feature flag is off', async () => {
  flags.mcp = false;
  renderPage();

  expect(await screen.findByTestId('location')).toHaveTextContent(/^\/admin$/);
  expect(api.getMcpAdminStatus).not.toHaveBeenCalled();
});

test('shows the instance switch as the server reports it', async () => {
  api.getMcpAdminStatus.mockResolvedValue(status({ instance_enabled: true }));
  renderPage();

  expect(await screen.findByLabelText(SWITCH)).toBeChecked();
});

test('turning the switch on saves it', async () => {
  api.getMcpAdminStatus.mockResolvedValue(status());
  api.setMcpInstanceEnabled.mockResolvedValue(
    status({ instance_enabled: true })
  );
  renderPage();

  await userEvent.click(await screen.findByLabelText(SWITCH));

  expect(api.setMcpInstanceEnabled).toHaveBeenCalledWith(true);
  await waitFor(() => expect(screen.getByLabelText(SWITCH)).toBeChecked());
});

test('a failed save shows an error and leaves the switch as it was', async () => {
  api.getMcpAdminStatus.mockResolvedValue(status());
  api.setMcpInstanceEnabled.mockRejectedValue(new Error('Network down'));
  renderPage();

  await userEvent.click(await screen.findByLabelText(SWITCH));

  expect(await screen.findByRole('alert')).toBeInTheDocument();
  expect(screen.getByLabelText(SWITCH)).not.toBeChecked();
});

test('a failed load offers a retry', async () => {
  api.getMcpAdminStatus
    .mockRejectedValueOnce(new Error('Network down'))
    .mockResolvedValueOnce(status({ instance_enabled: true }));
  renderPage();

  await userEvent.click(await screen.findByRole('button', { name: 'Retry' }));

  expect(await screen.findByLabelText(SWITCH)).toBeChecked();
  expect(api.getMcpAdminStatus).toHaveBeenCalledTimes(2);
});

test('saves a new longest token lifetime', async () => {
  api.getMcpAdminStatus.mockResolvedValue(status());
  api.setMcpTokenMaxDays.mockResolvedValue(status({ token_max_days: 3650 }));
  renderPage();

  const input = await screen.findByLabelText(LIFETIME);
  expect(input).toHaveValue('365');
  expect(screen.getByRole('button', { name: 'Save lifetime' })).toBeDisabled();
  await userEvent.clear(input);
  await userEvent.type(input, '3650');
  await userEvent.click(screen.getByRole('button', { name: 'Save lifetime' }));

  expect(api.setMcpTokenMaxDays).toHaveBeenCalledWith(3650);
  await waitFor(() =>
    expect(screen.getByRole('button', { name: 'Save lifetime' })).toBeDisabled()
  );
});

test('an empty or too long lifetime cannot be saved', async () => {
  api.getMcpAdminStatus.mockResolvedValue(status());
  renderPage();

  const input = await screen.findByLabelText(LIFETIME);
  await userEvent.clear(input);
  expect(screen.getByRole('button', { name: 'Save lifetime' })).toBeDisabled();
  await userEvent.type(input, '99999');
  expect(screen.getByRole('button', { name: 'Save lifetime' })).toBeDisabled();
  expect(api.setMcpTokenMaxDays).not.toHaveBeenCalled();
});

test("opens a user's dialog on its Security tab and refreshes after a change", async () => {
  api.getMcpAdminStatus.mockResolvedValue(status());
  renderPage();

  await userEvent.click(await screen.findByRole('button', { name: 'users 0' }));
  await userEvent.click(
    screen.getByRole('button', { name: 'dialog for 7 on security' })
  );

  expect(screen.getByRole('button', { name: 'users 1' })).toBeInTheDocument();
});
