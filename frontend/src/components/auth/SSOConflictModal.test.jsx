import { describe, test, expect, vi } from 'vitest';
import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import render from '../../test-utils/render';
import SSOConflictModal from './SSOConflictModal';

const CONFLICT = {
  temp_token: 'temp-token',
  existing_user_info: {
    email: 'victim@example.com',
    username: 'victim',
    auth_method: 'local',
  },
  sso_user_info: { email: 'victim@example.com', provider: 'keycloak' },
};

const renderModal = onResolve =>
  render(
    <SSOConflictModal conflictData={CONFLICT} isOpen onResolve={onResolve} />
  );

const linkButton = () =>
  screen.getByRole('button', { name: /permanentlyLinkAccounts/ });

const chooseLink = async user => {
  await user.click(screen.getByText(/sso\.linkAccounts$/));
};

describe('SSOConflictModal link proof', () => {
  test('linking asks for the password before it can be sent', async () => {
    const onResolve = vi.fn();
    const user = userEvent.setup();
    renderModal(onResolve);

    await chooseLink(user);

    expect(screen.getByTestId('sso-link-password')).toBeInTheDocument();
    expect(linkButton()).toBeDisabled();
  });

  test('sends the password with the link', async () => {
    const onResolve = vi.fn().mockResolvedValue(undefined);
    const user = userEvent.setup();
    renderModal(onResolve);

    await chooseLink(user);
    await user.type(screen.getByTestId('sso-link-password'), 'secret-pass');
    await user.click(linkButton());

    expect(onResolve).toHaveBeenCalledWith({
      action: 'link',
      preference: 'auto_link',
      tempToken: 'temp-token',
      password: 'secret-pass',
      code: undefined,
    });
  });

  test('asks for the code when the server needs one, then sends both', async () => {
    const onResolve = vi
      .fn()
      .mockResolvedValueOnce({
        error: 'Enter the code',
        errorCode: 'sso_link_code_required',
      })
      .mockResolvedValueOnce(undefined);
    const user = userEvent.setup();
    renderModal(onResolve);

    await chooseLink(user);
    await user.type(screen.getByTestId('sso-link-password'), 'secret-pass');
    await user.click(linkButton());

    const codeInput = await screen.findByTestId('sso-link-code');
    expect(screen.getByTestId('sso-link-error')).toBeInTheDocument();
    expect(linkButton()).toBeDisabled();

    await user.type(codeInput, '123456');
    await user.click(linkButton());

    await waitFor(() => expect(onResolve).toHaveBeenCalledTimes(2));
    expect(onResolve.mock.calls[1][0]).toMatchObject({
      password: 'secret-pass',
      code: '123456',
    });
  });

  test('a wrong password stays in the dialog', async () => {
    const onResolve = vi.fn().mockResolvedValue({
      error: 'Invalid username or password',
      errorCode: 'invalid_credentials',
    });
    const user = userEvent.setup();
    renderModal(onResolve);

    await chooseLink(user);
    await user.type(screen.getByTestId('sso-link-password'), 'wrong');
    await user.click(linkButton());

    expect(await screen.findByTestId('sso-link-error')).toBeInTheDocument();
    expect(screen.getByTestId('sso-link-password')).toHaveValue('wrong');
    expect(screen.queryByTestId('sso-link-code')).not.toBeInTheDocument();
  });

  test('keeping accounts separate needs no password', async () => {
    const onResolve = vi.fn().mockResolvedValue(undefined);
    const user = userEvent.setup();
    renderModal(onResolve);

    await user.click(screen.getByText(/sso\.askMeEachTime$/));

    expect(screen.queryByTestId('sso-link-password')).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /keepSeparate/ }));
    expect(onResolve).toHaveBeenCalledWith(
      expect.objectContaining({
        action: 'create_separate',
        password: undefined,
      })
    );
  });
});
