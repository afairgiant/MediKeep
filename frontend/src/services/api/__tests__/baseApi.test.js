import { describe, it, expect, vi, afterEach } from 'vitest';

import BaseApiService from '../baseApi';
import { getUserFriendlyError } from '../../../constants/errorMessages';

vi.mock('../../logger', () => ({
  default: { info: vi.fn(), debug: vi.fn(), warn: vi.fn(), error: vi.fn() },
}));

describe('BaseApiService refused save (#1410)', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('keeps the server code, so the reason reaches the form', async () => {
    const reason = 'Resolved date cannot be before first occurrence date';
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue({
        ok: false,
        status: 422,
        json: async () => ({
          status: 'FAIL',
          message: reason,
          error_code: 'VAL-422',
          detail: [reason],
        }),
      })
    );

    const error = await new BaseApiService('/symptoms')
      .put('/1', {})
      .catch(e => e);

    expect(getUserFriendlyError(error, 'save')).toBe(
      `${reason} (Error: VAL-422)`
    );
  });
});
