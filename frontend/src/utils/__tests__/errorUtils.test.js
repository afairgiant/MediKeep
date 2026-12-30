import { describe, it, expect } from 'vitest';

import { extractErrorMessage } from '../errorUtils';

// Bodies the backend sends for a 422 (ValidationException)
describe('extractErrorMessage for a 422', () => {
  it('gives the reason of a check that sends only a message', () => {
    const body = {
      data: null,
      status: 'FAIL',
      message: 'Invalid date format. Use YYYY-MM-DD.',
      error_code: 'VAL-422',
      description: 'One or more fields failed validation',
      detail: null,
    };

    expect(extractErrorMessage(body, 422)).toBe(
      'Invalid date format. Use YYYY-MM-DD.'
    );
  });

  it('keeps the listed reasons over the default message', () => {
    const body = {
      data: null,
      status: 'FAIL',
      message: 'Validation failed',
      error_code: 'VAL-422',
      description: 'Input validation failed for 1 field(s)',
      detail: ['Body: Resolved date cannot be before first occurrence date'],
    };

    expect(extractErrorMessage(body, 422)).toBe(
      'Body: Resolved date cannot be before first occurrence date'
    );
  });

  it('falls back to the description when the message is only the default', () => {
    const body = {
      message: 'Validation failed',
      error_code: 'VAL-422',
      description: 'Input validation failed for 0 field(s)',
      detail: null,
    };

    expect(extractErrorMessage(body, 422)).toBe(
      'Input validation failed for 0 field(s)'
    );
  });
});
