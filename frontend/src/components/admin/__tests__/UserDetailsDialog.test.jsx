import { vi, describe, it, expect, beforeEach } from 'vitest';
import { useState } from 'react';

import { render, screen, waitFor, fireEvent } from '@testing-library/react';
import { MantineProvider } from '@mantine/core';
import { MemoryRouter } from 'react-router-dom';

vi.mock('../../../services/logger', () => ({
  default: { info: vi.fn(), error: vi.fn(), warn: vi.fn(), debug: vi.fn() },
}));

vi.mock('../../../utils/notifyTranslated', () => ({
  notifySuccess: vi.fn(),
  notifyError: vi.fn(),
}));

vi.mock('../../../contexts/AuthContext', () => ({
  useAuth: () => ({ user: { id: 1, role: 'admin' } }),
}));

const screenSize = vi.hoisted(() => ({ isMobile: false }));

vi.mock('../../../hooks/useResponsive', () => ({
  useResponsive: () => ({
    breakpoint: screenSize.isMobile ? 'xs' : 'lg',
    deviceType: screenSize.isMobile ? 'mobile' : 'desktop',
    isMobile: screenSize.isMobile,
  }),
}));

vi.mock('../../../hooks/useDateFormat', () => ({
  useDateFormat: () => ({
    formatDateTime: value => value,
    formatViewerDateTime: value => value,
  }),
}));

const api = vi.hoisted(() => ({
  getModelRecord: vi.fn(),
  getSecuritySummary: vi.fn(),
  getUserLoginHistory: vi.fn(),
  changeUserRole: vi.fn(),
  toggleUserActive: vi.fn(),
  deleteUser: vi.fn(),
  adminResetPassword: vi.fn(),
  updateModelRecord: vi.fn(),
  resetUserTwoFactor: vi.fn(),
  clearSignInLockout: vi.fn(),
}));

vi.mock('../../../services/api/adminApi', () => ({ adminApiService: api }));

const flags = vi.hoisted(() => ({ mcp: false }));
vi.mock('../../../hooks/useFeatureFlags', () => ({
  useFeatureFlags: () => ({ flags, loading: false }),
}));

const mcp = vi.hoisted(() => ({
  getMcpUser: vi.fn(),
  setMcpUserAllowed: vi.fn(),
  revokeMcpToken: vi.fn(),
  revokeMcpUserTokens: vi.fn(),
}));
vi.mock('../../../services/api/mcpAdminApi', () => mcp);

import UserDetailsDialog from '../UserDetailsDialog';
import { formatUtcDateTime } from '../userDetails/formatUtcDateTime';
import { notifyError } from '../../../utils/notifyTranslated';

const john = {
  id: 2,
  username: 'john_doe',
  email: 'john@test.com',
  full_name: 'John Doe',
  role: 'user',
  auth_method: 'sso',
  sso_provider: 'google',
  is_active: true,
  last_login_at: '2026-02-26T10:00:00',
  created_at: '2026-01-15T00:00:00',
};

const admin = { ...john, id: 1, username: 'currentadmin', role: 'admin' };

const secured = {
  data: {
    2: { totp_enabled: true, backup_codes_remaining: 7, sign_in_locked: true },
  },
};

const onClose = vi.fn();
const onChanged = vi.fn();

const Harness = ({ userId, initialTab }) => {
  const [tab, setTab] = useState(initialTab);
  return (
    <UserDetailsDialog
      userId={userId}
      tab={tab}
      onTabChange={setTab}
      onClose={onClose}
      onChanged={onChanged}
    />
  );
};

const open = (tab = 'general', userId = 2) =>
  render(
    <MemoryRouter>
      <MantineProvider env="test">
        <Harness userId={userId} initialTab={tab} />
      </MantineProvider>
    </MemoryRouter>
  );

const button = name => screen.findByRole('button', { name });
const click = async name => fireEvent.click(await button(name));
const type = (label, value) =>
  fireEvent.change(screen.getByLabelText(label, { selector: 'input' }), {
    target: { value },
  });

beforeEach(() => {
  vi.clearAllMocks();
  flags.mcp = false;
  screenSize.isMobile = false;
  Object.values(api).forEach(mock => mock.mockResolvedValue(null));
  api.getModelRecord.mockImplementation((_model, id) =>
    Promise.resolve(id === 1 ? admin : john)
  );
  api.getSecuritySummary.mockResolvedValue(secured);
});

describe('UserDetailsDialog general tab', () => {
  it('shows the server times as UTC', async () => {
    open();

    expect(await screen.findByText('2026-02-26T10:00:00Z')).toBeInTheDocument();
    expect(screen.getByText('2026-01-15T00:00:00Z')).toBeInTheDocument();
  });

  it('changes the role once confirmed', async () => {
    open();
    await click('users.changeRole');
    expect(await button('common:buttons.save')).toBeDisabled();

    fireEvent.click(
      screen.getByLabelText('shared:labels.role', { selector: 'input' })
    );
    fireEvent.click(await screen.findByText('shared:labels.admin'));
    expect(screen.getByText('users.roleModal.grantAdmin')).toBeInTheDocument();
    await click('common:buttons.save');

    await waitFor(() =>
      expect(api.changeUserRole).toHaveBeenCalledWith(2, 'admin')
    );
    expect(onChanged).toHaveBeenCalled();
    await waitFor(() => expect(api.getModelRecord).toHaveBeenCalledTimes(2));
  });

  it('deactivates once confirmed', async () => {
    open();
    await click('users.deactivate');
    expect(api.toggleUserActive).not.toHaveBeenCalled();

    await click('users.deactivate');

    await waitFor(() =>
      expect(api.toggleUserActive).toHaveBeenCalledWith(2, false)
    );
  });

  it('activates an inactive user', async () => {
    api.getModelRecord.mockResolvedValue({ ...john, is_active: false });
    open();
    await click('users.activate');
    await click('users.activate');

    await waitFor(() =>
      expect(api.toggleUserActive).toHaveBeenCalledWith(2, true)
    );
  });

  it('deletes only after the username is typed, then closes', async () => {
    open();
    await click('users.deleteUser');
    const confirm = () =>
      screen.getByRole('button', { name: 'users.deleteUser' });
    expect(confirm()).toBeDisabled();

    type('users.deleteModal.typeUsername', 'john');
    expect(confirm()).toBeDisabled();
    type('users.deleteModal.typeUsername', 'john_doe');
    fireEvent.click(confirm());

    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(api.deleteUser).toHaveBeenCalledWith(2);
    expect(onChanged).toHaveBeenCalled();
    expect(api.getModelRecord).toHaveBeenCalledTimes(1);
  });

  it.each(['users.changeRole', 'users.deactivate', 'users.deleteUser'])(
    'makes no change when "%s" is cancelled',
    async name => {
      open();
      await click(name);

      await click('shared:fields.cancel');

      expect(await button(name)).toBeEnabled();
      expect(api.changeUserRole).not.toHaveBeenCalled();
      expect(api.toggleUserActive).not.toHaveBeenCalled();
      expect(api.deleteUser).not.toHaveBeenCalled();
    }
  );

  it('blocks demoting, deactivating and deleting your own account', async () => {
    open('general', 1);

    expect(await button('users.changeRole')).toBeDisabled();
    expect(await button('users.deactivate')).toBeDisabled();
    expect(await button('users.deleteUser')).toBeDisabled();
    expect(
      screen.getByText('users.roleModal.cannotRemoveOwnRole')
    ).toBeInTheDocument();
  });

  it('offers to retry when the user cannot be loaded', async () => {
    api.getModelRecord.mockRejectedValueOnce(new Error('boom'));
    open();

    await click('shared:labels.retry');

    expect(await screen.findByText('john@test.com')).toBeInTheDocument();
  });
});

describe('UserDetailsDialog security tab', () => {
  const newPassword = 'users.passwordModal.newPassword';
  const confirmReset = () =>
    screen.getByRole('button', { name: 'shared:labels.resetPassword' });

  it('accepts only a password the server would', async () => {
    open('security');
    await click('shared:labels.resetPassword');

    for (const value of ['a1', 'abcdefg', '1234567']) {
      type(newPassword, value);
      expect(confirmReset()).toBeDisabled();
    }
    type(newPassword, 'abcde1');
    expect(confirmReset()).toBeEnabled();
  });

  it('resets the password before requiring it to be changed', async () => {
    open('security');
    await click('shared:labels.resetPassword');
    type(newPassword, 'secret123');
    fireEvent.click(confirmReset());

    await waitFor(() => expect(api.updateModelRecord).toHaveBeenCalled());
    expect(api.adminResetPassword).toHaveBeenCalledWith(2, 'secret123');
    expect(api.updateModelRecord).toHaveBeenCalledWith('user', 2, {
      must_change_password: true,
    });
    expect(api.adminResetPassword.mock.invocationCallOrder[0]).toBeLessThan(
      api.updateModelRecord.mock.invocationCallOrder[0]
    );
  });

  it('does not report a failed reset when only the follow-up failed', async () => {
    api.updateModelRecord.mockRejectedValue(new Error('boom'));
    open('security');
    await click('shared:labels.resetPassword');
    type(newPassword, 'secret123');
    fireEvent.click(confirmReset());

    await waitFor(() =>
      expect(notifyError).toHaveBeenCalledWith(
        'notifications:toasts.adminUsers.forceChangeFailed',
        expect.anything()
      )
    );
    expect(
      screen.queryByLabelText(newPassword, { selector: 'input' })
    ).not.toBeInTheDocument();
  });

  it('forgets a typed password when the tab is left', async () => {
    open('security');
    await click('shared:labels.resetPassword');
    type(newPassword, 'secret123');

    fireEvent.click(screen.getByRole('tab', { name: 'users.tabs.general' }));
    fireEvent.click(screen.getByRole('tab', { name: 'users.tabs.security' }));
    await click('shared:labels.resetPassword');

    expect(
      screen.getByLabelText(newPassword, { selector: 'input' })
    ).toHaveValue('');
  });

  it('resets two-factor once confirmed', async () => {
    open('security');
    await click('users.resetTwoFactor');
    expect(
      screen.getByText('users.resetTwoFactorModal.body')
    ).toBeInTheDocument();
    expect(api.resetUserTwoFactor).not.toHaveBeenCalled();

    await click('users.resetTwoFactor');

    await waitFor(() =>
      expect(api.resetUserTwoFactor).toHaveBeenCalledWith(2, true)
    );
    await waitFor(() =>
      expect(api.getSecuritySummary).toHaveBeenCalledTimes(2)
    );
  });

  it('keeps the confirmation open when the reset fails', async () => {
    api.resetUserTwoFactor.mockRejectedValue(new Error('boom'));
    open('security');
    await click('users.resetTwoFactor');
    await click('users.resetTwoFactor');

    await waitFor(() => expect(notifyError).toHaveBeenCalled());
    expect(
      screen.getByText('users.resetTwoFactorModal.body')
    ).toBeInTheDocument();
  });

  it.each(['shared:labels.resetPassword', 'users.resetTwoFactor'])(
    'makes no change when "%s" is cancelled',
    async name => {
      open('security');
      await click(name);

      await click('shared:fields.cancel');

      expect(await button(name)).toBeEnabled();
      expect(api.adminResetPassword).not.toHaveBeenCalled();
      expect(api.resetUserTwoFactor).not.toHaveBeenCalled();
    }
  );

  it('clears a lockout and reads the state again', async () => {
    open('security');
    await click('users.clearLockout');

    await waitFor(() => expect(api.clearSignInLockout).toHaveBeenCalledWith(2));
    await waitFor(() =>
      expect(api.getSecuritySummary).toHaveBeenCalledTimes(2)
    );
  });

  it('offers recovery actions only to users who need them', async () => {
    api.getSecuritySummary.mockResolvedValue({ data: {} });
    open('security');

    expect(await screen.findByText('users.twoFactor.off')).toBeInTheDocument();
    expect(screen.getByText('users.lockout.none')).toBeInTheDocument();
    expect(
      screen.queryByRole('button', { name: 'users.resetTwoFactor' })
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole('button', { name: 'users.clearLockout' })
    ).not.toBeInTheDocument();
  });

  it('does not call two-factor off when its state is unknown', async () => {
    api.getSecuritySummary.mockRejectedValue(new Error('boom'));
    open('security');

    expect(
      await screen.findByText('users.securityLoadFailed')
    ).toBeInTheDocument();
    expect(screen.queryByText('users.twoFactor.off')).not.toBeInTheDocument();
  });
});

describe('UserDetailsDialog login history tab', () => {
  const firefox =
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:131.0) Gecko/20100101 Firefox/131.0';
  const history = (items, total = items.length) => ({
    data: { items, total, page: 1, per_page: 20 },
  });
  const entry = {
    id: 9,
    action: 'login_failed',
    failure_reason: 'wrong_code',
    timestamp: '2026-02-26T10:00:00',
    ip_address: '127.0.0.1',
    user_agent: firefox,
    description: 'Failed sign-in (wrong code): john_doe',
  };

  it('lists sign-ins, marking failures and naming the device', async () => {
    api.getUserLoginHistory.mockResolvedValue(history([entry]));
    open('history');

    expect(
      await screen.findByText('auditLog.actions.login_failed')
    ).toBeInTheDocument();
    expect(screen.getByTestId('failed-sign-in-reason')).toHaveTextContent(
      'wrong_code'
    );
    expect(screen.getByText('device.name')).toHaveAttribute('title', firefox);
    expect(api.getUserLoginHistory).toHaveBeenCalledWith(2, 1, 20);
  });

  it('words an ended lockout in the reader language, not as stored', async () => {
    api.getUserLoginHistory.mockResolvedValue(
      history([
        {
          id: 3,
          action: 'sign_in_lockout_cleared',
          lockout_end_cause: 'expired',
          lockout_username: 'john_doe',
          timestamp: '2026-02-26T10:00:00',
          ip_address: null,
          user_agent: null,
          description: null,
        },
      ])
    );
    open('history');

    expect(
      await screen.findByText('admin:auditLog.lockoutEnded.expired')
    ).toBeInTheDocument();
  });

  it('keeps every detail on a phone without a table', async () => {
    screenSize.isMobile = true;
    api.getUserLoginHistory.mockResolvedValue(history([entry]));
    open('history');

    expect(
      await screen.findByText('auditLog.actions.login_failed')
    ).toBeInTheDocument();
    expect(screen.getByText('127.0.0.1')).toBeInTheDocument();
    expect(screen.getByText('device.name')).toBeInTheDocument();
    expect(screen.queryByRole('table')).not.toBeInTheDocument();
  });

  it('fetches the next page', async () => {
    api.getUserLoginHistory.mockResolvedValue(history([entry], 45));
    open('history');

    fireEvent.click(await button('2'));

    await waitFor(() =>
      expect(api.getUserLoginHistory).toHaveBeenLastCalledWith(2, 2, 20)
    );
  });

  it('says when there is no history', async () => {
    api.getUserLoginHistory.mockResolvedValue(history([]));
    open('history');

    expect(
      await screen.findByText('users.loginHistoryModal.noHistory')
    ).toBeInTheDocument();
  });

  it('tells a failed load apart from no history, and retries', async () => {
    api.getUserLoginHistory
      .mockRejectedValueOnce(new Error('boom'))
      .mockResolvedValue(history([entry]));
    open('history');

    expect(
      await screen.findByText('users.loginHistoryModal.loadFailed')
    ).toBeInTheDocument();
    await click('shared:labels.retry');

    expect(
      await screen.findByText('auditLog.actions.login_failed')
    ).toBeInTheDocument();
  });
});

describe('formatUtcDateTime', () => {
  it('reads a timestamp without a zone as UTC', () => {
    const utc = formatUtcDateTime('2026-02-26T10:00:00Z');

    expect(formatUtcDateTime('2026-02-26T10:00:00')).toBe(utc);
    expect(formatUtcDateTime('2026-02-26T11:00:00+01:00')).toBe(utc);
    expect(formatUtcDateTime('not a date')).toBe('not a date');
  });
});

describe('UserDetailsDialog with AI access (MCP)', () => {
  const token = {
    id: 31,
    name: 'Laptop agent',
    token_prefix: 'ab12cd',
    created_at: '2026-11-30T10:00:00+00:00',
    expires_at: '2026-12-02T10:00:00+00:00',
    last_used_at: null,
    last_client_name: null,
  };
  const access = (extra = {}) => ({
    id: 2,
    username: 'john_doe',
    full_name: 'John Doe',
    allowed: true,
    allowed_changed_by: 'currentadmin',
    allowed_changed_at: '2026-11-29T09:00:00+00:00',
    enabled: true,
    tokens: [token],
    ...extra,
  });
  const allowSwitch = () =>
    screen.findByRole('switch', { name: 'mcp.userSection.allowedLabel' });

  beforeEach(() => {
    flags.mcp = true;
    mcp.getMcpUser.mockResolvedValue(access());
    mcp.setMcpUserAllowed.mockResolvedValue(access());
    mcp.revokeMcpToken.mockResolvedValue(null);
    mcp.revokeMcpUserTokens.mockResolvedValue({ users: 1, tokens_revoked: 1 });
  });

  it("links to that user's agent activity in the audit log", async () => {
    open('security');

    const link = await screen.findByRole('link', {
      name: 'mcp.userSection.auditLink',
    });

    expect(link).toHaveAttribute('href', '/admin/audit-log?user=2&actor=mcp');
  });

  it('is absent, and asks nothing, with the feature off', async () => {
    flags.mcp = false;
    open('security');
    await button('shared:labels.resetPassword');

    expect(screen.queryByText('mcp.title')).not.toBeInTheDocument();
    expect(mcp.getMcpUser).not.toHaveBeenCalled();
    expect(
      screen.queryByRole('link', { name: 'mcp.userSection.auditLink' })
    ).not.toBeInTheDocument();

    await click('users.resetTwoFactor');

    expect(
      screen.queryByRole('checkbox', {
        name: 'users.resetTwoFactorModal.revokeMcp',
      })
    ).not.toBeInTheDocument();
  });

  it("shows the user's access and tokens", async () => {
    open('security');

    expect(await allowSwitch()).toBeChecked();
    expect(screen.getByText('mcp.userSection.changedBy')).toBeInTheDocument();
    expect(screen.getByText('Laptop agent')).toBeInTheDocument();
    // The server sends the characters after mkp_
    expect(screen.getByText('mkp_ab12cd…')).toBeInTheDocument();
    expect(
      screen.getByText('mcp.userSection.clientUnknown')
    ).toBeInTheDocument();
  });

  it('allows without asking, then reads the state again', async () => {
    mcp.getMcpUser.mockResolvedValue(access({ allowed: false, tokens: [] }));
    open('security');

    fireEvent.click(await allowSwitch());

    await waitFor(() =>
      expect(mcp.setMcpUserAllowed).toHaveBeenCalledWith(2, true)
    );
    await waitFor(() => expect(mcp.getMcpUser).toHaveBeenCalledTimes(2));
    expect(onChanged).toHaveBeenCalled();
  });

  it('disallows only once confirmed', async () => {
    open('security');
    fireEvent.click(await allowSwitch());
    expect(mcp.setMcpUserAllowed).not.toHaveBeenCalled();
    expect(
      screen.getByText('mcp.userSection.disallowBody')
    ).toBeInTheDocument();

    await click('mcp.users.actions.disallow');

    await waitFor(() =>
      expect(mcp.setMcpUserAllowed).toHaveBeenCalledWith(2, false)
    );
  });

  it('revokes one token once confirmed', async () => {
    open('security');
    await click('Revoke Laptop agent');
    expect(mcp.revokeMcpToken).not.toHaveBeenCalled();

    await click('mcp.userSection.revoke');

    await waitFor(() => expect(mcp.revokeMcpToken).toHaveBeenCalledWith(31));
    await waitFor(() => expect(mcp.getMcpUser).toHaveBeenCalledTimes(2));
  });

  it('revokes every token once confirmed', async () => {
    open('security');
    await click('mcp.users.allActions.revoke');
    expect(mcp.revokeMcpUserTokens).not.toHaveBeenCalled();

    await click('mcp.users.allActions.revoke');

    await waitFor(() =>
      expect(mcp.revokeMcpUserTokens).toHaveBeenCalledWith(2)
    );
  });

  it.each([
    ['the switch', async () => fireEvent.click(await allowSwitch())],
    ['one token', () => click('Revoke Laptop agent')],
    ['all tokens', () => click('mcp.users.allActions.revoke')],
  ])('changes nothing when %s is cancelled', async (_label, start) => {
    open('security');
    await allowSwitch();
    await start();

    await click('shared:fields.cancel');

    expect(mcp.setMcpUserAllowed).not.toHaveBeenCalled();
    expect(mcp.revokeMcpToken).not.toHaveBeenCalled();
    expect(mcp.revokeMcpUserTokens).not.toHaveBeenCalled();
    expect(await allowSwitch()).toBeChecked();
  });

  it('leaves the rest of the tab working when it cannot load', async () => {
    mcp.getMcpUser.mockRejectedValue(new Error('boom'));
    open('security');

    expect(
      await screen.findByText('mcp.userSection.loadFailed')
    ).toBeInTheDocument();
    expect(await button('shared:labels.resetPassword')).toBeEnabled();
  });

  it.each([
    [true, true],
    [false, false],
  ])(
    'resets two-factor, revoking tokens when the box is ticked (%s)',
    async (ticked, expected) => {
      open('security');
      await click('users.resetTwoFactor');
      const box = screen.getByRole('checkbox', {
        name: 'users.resetTwoFactorModal.revokeMcp',
      });
      expect(box).toBeChecked();
      if (!ticked) fireEvent.click(box);

      await click('users.resetTwoFactor');

      await waitFor(() =>
        expect(api.resetUserTwoFactor).toHaveBeenCalledWith(2, expected)
      );
    }
  );

  it.each([
    ['security', 'shared:labels.resetPassword'],
    ['general', 'users.deactivate'],
  ])(
    'says on the %s tab that tokens will be revoked, only with the feature on',
    async (tab, action) => {
      const { unmount } = open(tab);
      await click(action);
      expect(screen.getByText('users.mcpTokensRevoked')).toBeInTheDocument();
      unmount();

      flags.mcp = false;
      open(tab);
      await click(action);
      expect(
        screen.queryByText('users.mcpTokensRevoked')
      ).not.toBeInTheDocument();
    }
  );
});
