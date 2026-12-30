import { describe, expect, test } from 'vitest';

import { SSO_LINK_CODE_REQUIRED, isRetryableLinkError } from './ssoLinkErrors';

describe('isRetryableLinkError', () => {
  test.each([
    'invalid_credentials',
    SSO_LINK_CODE_REQUIRED,
    'mfa_code_invalid',
    'mfa_secret_unavailable',
    'mfa_rate_limited',
  ])('%s keeps the dialog open', code => {
    expect(isRetryableLinkError(code)).toBe(true);
  });

  test.each([
    'account_deactivated',
    'sso_conflict_token_invalid',
    null,
    undefined,
  ])('%s closes the dialog', code => {
    expect(isRetryableLinkError(code)).toBe(false);
  });
});
