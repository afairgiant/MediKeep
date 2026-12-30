import { vi, describe, it, expect, beforeEach } from 'vitest';

import {
  render,
  screen,
  waitFor,
  fireEvent,
  act,
} from '@testing-library/react';
import { MemoryRouter, useLocation, useNavigate } from 'react-router-dom';
import { MantineProvider } from '@mantine/core';

const mockBreakpoint = vi.fn();

vi.mock('../../components/admin/AdminLayout', () => ({
  default: ({ children }) => <div data-testid="admin-layout">{children}</div>,
}));

vi.mock('../../services/logger', () => ({
  default: { info: vi.fn(), error: vi.fn(), warn: vi.fn(), debug: vi.fn() },
}));

vi.mock('../../utils/notifyTranslated', () => ({
  notifySuccess: vi.fn(),
  notifyError: vi.fn(),
}));

vi.mock('../../contexts/AuthContext', () => ({
  useAuth: () => ({ user: { id: 1, role: 'admin' } }),
}));

vi.mock('../../hooks/useResponsive', () => ({
  useResponsive: () => ({
    breakpoint: mockBreakpoint(),
    deviceType: mockBreakpoint() === 'xs' ? 'mobile' : 'desktop',
    isMobile: mockBreakpoint() === 'xs',
  }),
}));

vi.mock('../../hooks/useDateFormat', () => ({
  useDateFormat: () => ({
    formatDateTime: value => value,
    formatViewerDateTime: value => value,
  }),
}));

vi.mock('../../hooks/useFeatureFlags', () => ({
  useFeatureFlags: () => ({ flags: { mcp: false }, loading: false }),
}));

const mockGetUsers = vi.fn();
const mockGetModelRecord = vi.fn();
const mockGetSecuritySummary = vi.fn();
const mockClearSignInLockout = vi.fn();
const mockDeleteUser = vi.fn();

vi.mock('../../services/api/adminApi', () => ({
  adminApiService: {
    getUsers: (...args) => mockGetUsers(...args),
    getModelRecord: (...args) => mockGetModelRecord(...args),
    getSecuritySummary: (...args) => mockGetSecuritySummary(...args),
    clearSignInLockout: (...args) => mockClearSignInLockout(...args),
    deleteUser: (...args) => mockDeleteUser(...args),
  },
}));

import UserManagement from './UserManagement';

const account = (id, username, fullName, extra = {}) => ({
  id,
  username,
  email: `${username}@test.com`,
  full_name: fullName,
  role: 'user',
  auth_method: 'local',
  sso_provider: null,
  is_active: true,
  last_login_at: '2026-02-26T10:00:00',
  created_at: '2026-01-01T00:00:00',
  ...extra,
});

const accounts = [
  account(1, 'currentadmin', 'Admin User', { role: 'admin' }),
  account(2, 'john_doe', 'John Doe'),
  account(3, 'inactive_user', 'Inactive Person', { is_active: false }),
];

// Shows where the router is, and stands in for the browser's Back button
const BrowserProbe = () => {
  const location = useLocation();
  const navigate = useNavigate();
  return (
    <>
      <output data-testid="path">{location.pathname}</output>
      <output data-testid="address">{location.search}</output>
      <output data-testid="from">{location.state?.from}</output>
      <button type="button" data-testid="back" onClick={() => navigate(-1)} />
    </>
  );
};
const path = () => screen.getByTestId('path').textContent;
const address = () => screen.getByTestId('address').textContent;
const back = () => fireEvent.click(screen.getByTestId('back'));
const pressEscape = () =>
  fireEvent.keyDown(screen.getByRole('dialog'), { key: 'Escape' });

/** The last entry is the current one; the earlier ones are behind it. */
const renderPage = (...history) => {
  const entries = history.length ? history : ['/admin/users'];
  return render(
    <MemoryRouter initialEntries={entries} initialIndex={entries.length - 1}>
      <MantineProvider env="test">
        <UserManagement />
        <BrowserProbe />
      </MantineProvider>
    </MemoryRouter>
  );
};

const manage = username =>
  screen.findByRole('button', { name: `Manage ${username}` });

describe('UserManagement', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockBreakpoint.mockReturnValue('lg');
    mockGetUsers.mockResolvedValue({ items: accounts, total: 3 });
    mockGetModelRecord.mockImplementation((_model, id) => {
      const found = accounts.find(item => item.id === id);
      return found
        ? Promise.resolve(found)
        : Promise.reject(new Error('not found'));
    });
    mockGetSecuritySummary.mockResolvedValue({
      data: {
        2: {
          totp_enabled: true,
          backup_codes_remaining: 7,
          sign_in_locked: true,
        },
      },
    });
    mockClearSignInLockout.mockResolvedValue(null);
  });

  it('shows only who each user is, their role and their status', async () => {
    renderPage();
    await manage('john_doe');

    expect(
      screen.getAllByRole('columnheader').map(header => header.textContent)
    ).toEqual(['User', 'Role', 'Status', 'Actions']);
    expect(
      screen.getByRole('button', { name: 'John Doe' })
    ).toBeInTheDocument();
  });

  it('flags only the user who is locked out', async () => {
    renderPage();

    const badge = await screen.findByText('users.twoFactor.locked');
    expect(screen.getAllByText('users.twoFactor.locked')).toHaveLength(1);
    expect(badge.closest('tr')).toHaveTextContent('john_doe');
  });

  it('keeps the Manage button on small screens', async () => {
    mockBreakpoint.mockReturnValue('xs');
    renderPage();

    expect(await manage('john_doe')).toBeInTheDocument();
  });

  it.each([
    ['the Manage button', () => manage('john_doe')],
    ['the name', () => screen.findByRole('button', { name: 'John Doe' })],
  ])('opens the user from %s', async (_label, find) => {
    renderPage();

    fireEvent.click(await find());

    expect(await screen.findByRole('dialog')).toHaveTextContent('John Doe');
    expect(address()).toBe('?user=2&tab=general');
  });

  it('opens the user and tab named in the address', async () => {
    renderPage('/admin/users?user=2&tab=security');

    expect(
      await screen.findByRole('tab', { name: 'users.tabs.security' })
    ).toHaveAttribute('aria-selected', 'true');
    expect(mockGetModelRecord).toHaveBeenCalledWith('user', 2);
  });

  it('falls back to the first tab for a tab it does not have', async () => {
    renderPage('/admin/users?user=2&tab=nonsense');

    expect(
      await screen.findByRole('tab', { name: 'users.tabs.general' })
    ).toHaveAttribute('aria-selected', 'true');
  });

  it.each(['abc', '-1', '0', '2.5'])(
    'ignores "%s" as a user in the address',
    async value => {
      renderPage(`/admin/users?user=${value}`);
      await manage('john_doe');

      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
      expect(mockGetModelRecord).not.toHaveBeenCalled();
    }
  );

  it('says so when the user in the address cannot be loaded', async () => {
    renderPage('/admin/users?user=99');

    expect(
      await screen.findByText('users.detailsDialog.loadFailed')
    ).toBeInTheDocument();
  });

  it('closes the dialog on Back, even after changing tabs', async () => {
    renderPage('/admin', '/admin/users');
    fireEvent.click(await manage('john_doe'));
    fireEvent.click(
      await screen.findByRole('tab', { name: 'users.tabs.security' })
    );
    expect(address()).toBe('?user=2&tab=security');

    back();

    await waitFor(() =>
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    );
    expect(path()).toBe('/admin/users');
    expect(address()).toBe('');
  });

  it('leaves nothing to reopen once the dialog is closed', async () => {
    renderPage('/admin', '/admin/users');
    fireEvent.click(await manage('john_doe'));
    await screen.findByRole('dialog');

    pressEscape();
    await waitFor(() => expect(address()).toBe(''));
    back();

    expect(path()).toBe('/admin');
  });

  it('stays on the list when a linked dialog is closed', async () => {
    renderPage('/admin', '/admin/users?user=2');
    await screen.findByRole('dialog');

    pressEscape();

    await waitFor(() => expect(address()).toBe(''));
    expect(path()).toBe('/admin/users');
  });

  it('goes back only once when closed twice in a row', async () => {
    renderPage('/admin', '/admin/analytics', '/admin/users');
    fireEvent.click(await manage('john_doe'));
    const dialog = await screen.findByRole('dialog');

    act(() => {
      fireEvent.keyDown(dialog, { key: 'Escape' });
      fireEvent.keyDown(dialog, { key: 'Escape' });
    });

    expect(path()).toBe('/admin/users');
  });

  it('stays on the page when Back is pressed during a delete', async () => {
    let finish;
    mockDeleteUser.mockReturnValue(
      new Promise(resolve => {
        finish = resolve;
      })
    );
    renderPage('/admin', '/admin/users');
    fireEvent.click(await manage('john_doe'));
    fireEvent.click(
      await screen.findByRole('button', { name: 'users.deleteUser' })
    );
    fireEvent.change(
      screen.getByLabelText('users.deleteModal.typeUsername', {
        selector: 'input',
      }),
      { target: { value: 'john_doe' } }
    );
    fireEvent.click(screen.getByRole('button', { name: 'users.deleteUser' }));

    back();
    await act(async () => finish(null));

    expect(path()).toBe('/admin/users');
    expect(mockGetUsers).toHaveBeenCalledTimes(2);
  });

  it('keeps the page buttons when a filter empties the page', async () => {
    mockGetUsers.mockResolvedValue({ items: [accounts[1]], total: 45 });
    renderPage();
    await manage('john_doe');

    fireEvent.click(screen.getByDisplayValue('All Statuses'));
    fireEvent.click(await screen.findByText('Inactive'));

    expect(screen.getByText('No users found')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '2' })).toBeInTheDocument();
  });

  it('goes to the last page when the current one has emptied', async () => {
    mockGetUsers.mockImplementation(({ page }) =>
      Promise.resolve(
        page === 1 ? { items: accounts, total: 21 } : { items: [], total: 20 }
      )
    );
    renderPage();

    fireEvent.click(await screen.findByRole('button', { name: '2' }));

    await waitFor(() =>
      expect(mockGetUsers).toHaveBeenLastCalledWith({ page: 1, per_page: 20 })
    );
    expect(await manage('john_doe')).toBeInTheDocument();
  });

  it('refreshes the list after an action in the dialog', async () => {
    renderPage('/admin/users?user=2&tab=security');

    fireEvent.click(
      await screen.findByRole('button', { name: 'users.clearLockout' })
    );

    await waitFor(() => expect(mockGetUsers).toHaveBeenCalledTimes(2));
  });

  it('navigates to the create user page, remembering where it came from', async () => {
    renderPage();

    fireEvent.click(await screen.findByRole('button', { name: 'Add New' }));

    expect(path()).toBe('/admin/create-user');
    expect(screen.getByTestId('from')).toHaveTextContent('/admin/users');
  });

  it('shows the empty state, still offering to add a user', async () => {
    mockGetUsers.mockResolvedValue({ items: [], total: 0 });
    renderPage();

    expect(
      await screen.findByText('No users in the system.')
    ).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Add New' })).toBeInTheDocument();
  });
});
