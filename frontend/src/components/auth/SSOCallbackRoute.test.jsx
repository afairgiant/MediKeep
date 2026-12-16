import { describe, test, expect, vi, beforeEach } from 'vitest';
import { screen } from '@testing-library/react';
import render from '../../test-utils/render';
import { stubWorkingSessionStorage } from '../../test-utils/browserStubs';

vi.mock('./SSOCallback', () => ({
  default: () => <div>sso-callback-ran</div>,
}));

import SSOCallbackRoute from './SSOCallbackRoute';
import { expectSsoReauth } from '../../utils/ssoReauth';

const signedIn = { isAuthenticated: true, user: { id: 1 } };

const renderAt = (state, authContextValue) =>
  render(<SSOCallbackRoute />, {
    skipRouter: false,
    authContextValue,
    initialEntries: [`/auth/sso/callback?code=c&state=${state}`],
  });

describe('SSOCallbackRoute', () => {
  beforeEach(() => {
    stubWorkingSessionStorage();
    window.history.pushState({}, '', '/auth/sso/callback');
  });

  test('a signed-in user who asked to sign in again reaches the callback', () => {
    expectSsoReauth('mine');
    window.history.pushState({}, '', '/auth/sso/callback?code=c&state=mine');
    renderAt('mine', signedIn);
    expect(screen.getByText('sso-callback-ran')).toBeInTheDocument();
  });

  test('a signed-in user is turned away from any other callback link', () => {
    expectSsoReauth('mine');
    window.history.pushState({}, '', '/auth/sso/callback?code=c&state=theirs');
    renderAt('theirs', signedIn);
    expect(screen.queryByText('sso-callback-ran')).not.toBeInTheDocument();
  });

  test('signing in works as before for a signed-out visitor', () => {
    window.history.pushState({}, '', '/auth/sso/callback?code=c&state=any');
    renderAt('any', { isAuthenticated: false });
    expect(screen.getByText('sso-callback-ran')).toBeInTheDocument();
  });
});
