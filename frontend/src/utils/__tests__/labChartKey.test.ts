import { describe, it, expect } from 'vitest';
import { decodeLabChartValue, encodeLabChartValue } from '../labChartKey';

describe('decodeLabChartValue', () => {
  it('splits a test name and unit', () => {
    expect(decodeLabChartValue('Calcium::mg/L')).toEqual({
      testName: 'Calcium',
      unit: 'mg/L',
    });
  });

  it('keeps a blank unit as an empty string', () => {
    expect(decodeLabChartValue('HDL Cholesterol::')).toEqual({
      testName: 'HDL Cholesterol',
      unit: '',
    });
  });

  it('returns a null unit when there is no separator', () => {
    expect(decodeLabChartValue('Glucose')).toEqual({
      testName: 'Glucose',
      unit: null,
    });
  });

  it.each([null, undefined, '', '   '])(
    'round trips a blank unit (%j) as an empty string',
    unit => {
      expect(
        decodeLabChartValue(encodeLabChartValue('HDL Cholesterol', unit))
      ).toEqual({ testName: 'HDL Cholesterol', unit: '' });
    }
  );
});
