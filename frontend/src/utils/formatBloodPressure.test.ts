import { describe, expect, it } from 'vitest';
import { formatBloodPressure } from './formatBloodPressure';

describe('formatBloodPressure', () => {
  it('shows a complete pair as systolic/diastolic', () => {
    expect(formatBloodPressure(120, 80, 'N/A')).toBe('120/80');
  });

  it('keeps the value that was recorded when the other was not', () => {
    expect(formatBloodPressure(130, null, 'N/A')).toBe('130/—');
    expect(formatBloodPressure(undefined, 85, 'N/A')).toBe('—/85');
  });

  it('returns the empty text when neither was recorded', () => {
    expect(formatBloodPressure(null, null, 'N/A')).toBe('N/A');
    expect(formatBloodPressure(undefined, undefined, 'N/A')).toBe('N/A');
  });
});
