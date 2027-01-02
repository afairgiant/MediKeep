import { vi, describe, it, expect, beforeEach } from 'vitest';
import {
  render,
  screen,
  waitFor,
  fireEvent,
  within,
} from '@testing-library/react';
import { MantineProvider } from '@mantine/core';

vi.mock('../../../../services/logger', () => ({
  default: { info: vi.fn(), error: vi.fn(), warn: vi.fn(), debug: vi.fn() },
}));
vi.mock('../../../../utils/notifyTranslated', () => ({
  notifySuccess: vi.fn(),
  notifyError: vi.fn(),
}));
vi.mock('../../../../hooks/useResponsive', () => ({
  useResponsive: () => ({
    breakpoint: 'lg',
    deviceType: 'desktop',
    isMobile: false,
  }),
}));

const api = vi.hoisted(() => ({
  listMcpUsers: vi.fn(),
  allowMcpUsers: vi.fn(),
  disallowMcpUsers: vi.fn(),
  revokeMcpUsersTokens: vi.fn(),
}));
vi.mock('../../../../services/api/mcpAdminApi', () => api);

import McpUsersPanel from '../McpUsersPanel';

const user = (id, username, extra = {}) => ({
  id,
  username,
  full_name: `${username} name`,
  allowed: false,
  enabled: false,
  active_tokens: 0,
  ...extra,
});

const users = [
  user(1, 'ann'),
  user(2, 'bob', { allowed: true }),
  user(3, 'cat', { allowed: true, enabled: true, active_tokens: 2 }),
  user(4, 'dan', { allowed: true, active_tokens: 1 }),
];

const page = (items, total = items.length) => ({
  items,
  total,
  page: 1,
  per_page: 50,
});

const onManage = vi.fn();
const open = (revision = 0) =>
  render(
    <MantineProvider env="test">
      <McpUsersPanel revision={revision} onManage={onManage} />
    </MantineProvider>
  );

const select = username =>
  screen.findByRole('checkbox', { name: `Select ${username}` });
const click = name => fireEvent.click(screen.getByRole('button', { name }));
const lastQuery = () => api.listMcpUsers.mock.lastCall[0];
beforeEach(() => {
  vi.clearAllMocks();
  api.listMcpUsers.mockResolvedValue(page(users));
  for (const call of [
    api.allowMcpUsers,
    api.disallowMcpUsers,
    api.revokeMcpUsersTokens,
  ]) {
    call.mockResolvedValue({ users: 1, tokens_revoked: 0 });
  }
});

describe('McpUsersPanel', () => {
  it('shows one status for each state a user can be in', async () => {
    open();
    await select('ann');
    const status = username =>
      within(
        screen
          .getByRole('checkbox', { name: `Select ${username}` })
          .closest('tr')
      );

    expect(
      status('ann').getByText('mcp.users.badge.notAllowed')
    ).toBeInTheDocument();
    expect(status('bob').getByText('mcp.users.badge.off')).toBeInTheDocument();
    expect(status('cat').getByText('mcp.users.badge.on')).toBeInTheDocument();
    // Switched off, but the tokens are still there
    expect(
      status('dan').getByText('mcp.users.badge.offWithTokens')
    ).toBeInTheDocument();
  });

  it('says when there is nobody to show', async () => {
    api.listMcpUsers.mockResolvedValue(page([]));
    open();

    expect(await screen.findByText('mcp.users.empty')).toBeInTheDocument();
  });

  it('offers a retry when the list cannot be loaded', async () => {
    api.listMcpUsers.mockRejectedValueOnce(new Error('boom'));
    open();
    await screen.findByText('mcp.users.loadFailed');

    click('shared:labels.retry');

    expect(await select('ann')).toBeInTheDocument();
  });

  it('searches once the typing pauses, from the first page', async () => {
    api.listMcpUsers.mockResolvedValue(page(users, 120));
    open();
    await select('ann');
    click('2');
    await waitFor(() => expect(lastQuery().page).toBe(2));
    const before = api.listMcpUsers.mock.calls.length;

    const search = screen.getByRole('textbox', { name: 'mcp.users.search' });
    for (const value of ['b', 'bo', 'bob']) {
      fireEvent.change(search, { target: { value } });
    }

    await waitFor(() =>
      expect(lastQuery()).toEqual({
        search: 'bob',
        status: 'all',
        page: 1,
        perPage: 50,
      })
    );
    expect(api.listMcpUsers.mock.calls.length).toBe(before + 1);
  });

  it('asks the server for the chosen status', async () => {
    open();
    await select('ann');

    fireEvent.click(
      screen.getByRole('textbox', { name: 'mcp.users.statusFilter.label' })
    );
    fireEvent.click(
      await screen.findByText('mcp.users.statusFilter.with_tokens')
    );

    await waitFor(() => expect(lastQuery().status).toBe('with_tokens'));
  });

  it('allows only the selected users who are not allowed, without asking', async () => {
    open();
    fireEvent.click(await select('ann'));
    fireEvent.click(await select('bob'));

    click('mcp.users.actions.allow');

    await waitFor(() =>
      expect(api.allowMcpUsers).toHaveBeenCalledWith({ user_ids: [1] })
    );
    await waitFor(() => expect(api.listMcpUsers).toHaveBeenCalledTimes(2));
  });

  it.each([
    ['disallow', 'disallowMcpUsers'],
    ['revoke', 'revokeMcpUsersTokens'],
  ])('confirms before it will %s the selected users', async (action, call) => {
    open();
    fireEvent.click(await select('cat'));
    click(`mcp.users.actions.${action}`);
    const dialog = await screen.findByRole('dialog');
    expect(api[call]).not.toHaveBeenCalled();

    fireEvent.click(
      within(dialog).getByRole('button', {
        name: `mcp.users.actions.${action}`,
      })
    );

    await waitFor(() =>
      expect(api[call]).toHaveBeenCalledWith({ user_ids: [3] })
    );
  });

  it('does nothing when the confirmation is cancelled', async () => {
    open();
    fireEvent.click(await select('cat'));
    click('mcp.users.actions.disallow');
    await screen.findByRole('dialog');

    click('shared:fields.cancel');

    await waitFor(() =>
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    );
    expect(api.disallowMcpUsers).not.toHaveBeenCalled();
  });

  it.each([
    ['nobody', [], []],
    ['a user who is not allowed', ['ann'], ['allow']],
    ['an allowed user', ['bob'], ['disallow', 'revoke']],
    ['a mixture', ['ann', 'bob'], ['allow', 'disallow', 'revoke']],
  ])('enables the actions that apply to %s', async (_who, names, enabled) => {
    open();
    await select('ann');
    for (const name of names) fireEvent.click(await select(name));

    for (const action of ['allow', 'disallow', 'revoke']) {
      const button = screen.getByRole('button', {
        name: `mcp.users.actions.${action}`,
      });
      expect(button.disabled).toBe(!enabled.includes(action));
    }
  });

  it('disallows only the allowed users of a mixed selection', async () => {
    open();
    fireEvent.click(await select('ann'));
    fireEvent.click(await select('cat'));
    click('mcp.users.actions.disallow');
    const dialog = await screen.findByRole('dialog');

    fireEvent.click(
      within(dialog).getByRole('button', {
        name: 'mcp.users.actions.disallow',
      })
    );

    await waitFor(() =>
      expect(api.disallowMcpUsers).toHaveBeenCalledWith({ user_ids: [3] })
    );
  });

  it('forgets the selection when other users are shown', async () => {
    open();
    fireEvent.click(await select('ann'));
    expect(screen.getByText('mcp.users.selected')).toBeInTheDocument();

    fireEvent.change(
      screen.getByRole('textbox', { name: 'mcp.users.search' }),
      { target: { value: 'a' } }
    );

    await waitFor(() => expect(lastQuery().search).toBe('a'));
    expect(await select('ann')).not.toBeChecked();
    expect(screen.queryByText('mcp.users.selected')).not.toBeInTheDocument();
  });

  it('selects everyone on the page at once', async () => {
    open();
    await select('ann');

    fireEvent.click(
      screen.getByRole('checkbox', { name: 'mcp.users.selectPage' })
    );
    click('mcp.users.actions.allow');

    await waitFor(() =>
      expect(api.allowMcpUsers).toHaveBeenCalledWith({ user_ids: [1] })
    );
  });

  it('opens a user from their row', async () => {
    open();
    await select('ann');

    click('Manage cat');

    expect(onManage).toHaveBeenCalledWith(3);
  });
});
