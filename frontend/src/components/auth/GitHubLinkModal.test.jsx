import { describe, test, expect, vi, beforeEach, afterEach } from 'vitest';
import { fireEvent, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import render from '../../test-utils/render';
import GitHubLinkModal from './GitHubLinkModal';

const refusal = (errorCode, message = 'refused') => ({
  ok: false,
  json: () => Promise.resolve({ message, error_code: errorCode }),
});

const renderModal = () => {
  const props = {
    isOpen: true,
    onClose: vi.fn(),
    githubUserInfo: { github_username: 'octo', github_id: '1' },
    tempToken: 'temp-token',
    onLinkComplete: vi.fn(),
    onError: vi.fn(),
  };
  render(<GitHubLinkModal {...props} />);
  return props;
};

const fillAndSubmit = async user => {
  fireEvent.change(document.querySelector('input[name="username"]'), {
    target: { value: 'octo' },
  });
  fireEvent.change(document.querySelector('input[name="password"]'), {
    target: { value: 'pass' },
  });
  await user.click(
    screen.getByRole('button', { name: /github\.linkAccounts/ })
  );
};

const LINK_URL = '/api/v1/auth/sso/resolve-github-link';
let linkResponses = [];

const linkCalls = () =>
  globalThis.fetch.mock.calls.filter(([url]) => url === LINK_URL);

const sentBody = call => JSON.parse(linkCalls()[call][1].body);

describe('GitHubLinkModal second factor', () => {
  beforeEach(() => {
    linkResponses = [];
    // Other parts of the render fetch too; only the link call is scripted
    vi.stubGlobal(
      'fetch',
      vi.fn(url =>
        Promise.resolve(
          url === LINK_URL
            ? linkResponses.shift()
            : { ok: true, json: () => Promise.resolve({}) }
        )
      )
    );
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  test('asks for the code in the dialog and sends it on the next try', async () => {
    linkResponses = [
      refusal('sso_link_code_required'),
      { ok: true, json: () => Promise.resolve({ user: { id: 1 } }) },
    ];
    const user = userEvent.setup();
    const props = renderModal();

    await fillAndSubmit(user);
    const codeInput = await waitFor(() => {
      const input = document.querySelector('input[name="code"]');
      expect(input).not.toBeNull();
      return input;
    });
    expect(props.onError).not.toHaveBeenCalled();

    fireEvent.change(codeInput, { target: { value: '123456' } });
    await user.click(
      screen.getByRole('button', { name: /github\.linkAccounts/ })
    );

    await waitFor(() => expect(props.onLinkComplete).toHaveBeenCalled());
    expect(sentBody(1)).toMatchObject({ password: 'pass', code: '123456' });
  });

  test('a wrong password stays in the dialog', async () => {
    linkResponses = [refusal('invalid_credentials')];
    const user = userEvent.setup();
    const props = renderModal();

    await fillAndSubmit(user);

    await waitFor(() => expect(linkCalls()).toHaveLength(1));
    expect(props.onError).not.toHaveBeenCalled();
    expect(document.querySelector('input[name="code"]')).toBeNull();
  });

  test('an expired link token still ends the dialog', async () => {
    linkResponses = [refusal('sso_github_token_expired')];
    const user = userEvent.setup();
    const props = renderModal();

    await fillAndSubmit(user);

    await waitFor(() => expect(props.onError).toHaveBeenCalled());
  });
});
