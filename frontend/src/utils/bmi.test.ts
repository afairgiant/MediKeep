import { describe, expect, it } from 'vitest';
import { calculateBmi, getReadingBmi } from './bmi';

describe('calculateBmi', () => {
  it.each([
    [50, 48, 15.3],
    [50, 71, null],
    // Rounding ties; the same cases are in the server's test_derive_bmi
    [180, 60, 35.1],
    [111, 74, 14.2],
    [185, 74, 23.8],
    [0, 48, null],
    [50, 0, null],
    [50, null, null],
  ])('of %s lb and %s in is %s', (weight, height, expected) => {
    expect(calculateBmi(weight, height)).toBe(expected);
  });
});

describe('getReadingBmi', () => {
  it('prefers the stored BMI', () => {
    expect(getReadingBmi({ weight: 50, bmi: 15.3, bmi_height: 71 })).toBe(15.3);
  });

  it('uses the height chosen by the server when none was recorded', () => {
    expect(getReadingBmi({ weight: 50, bmi_height: 48 })).toBe(15.3);
  });

  it('is null without a weight or any height', () => {
    expect(getReadingBmi({ bmi: 22, bmi_height: 70 })).toBeNull();
    expect(getReadingBmi({ weight: 150, bmi_height: null })).toBeNull();
  });
});
