/**
 * Tests for TestComponentBulkEntry parser regex patterns
 *
 * Covers:
 * - TABULAR_PATTERN: numeric ranges (min-max) and capture group alignment
 * - FULL_PATTERN: colon-delimited format with parenthesized ranges
 * - Comparison operator ranges (< 0.41, > 39, etc.)
 * - Auto-status calculation for full and partial ranges
 */

import { describe, it, expect } from 'vitest';
import {
  REGEX_PATTERNS,
  QUALITATIVE_PATTERN,
  TEXTUAL_PATTERN,
  textualFieldsFromMatch,
} from '../TestComponentBulkEntry';

/**
 * Helper to parse a line using the same logic as TestComponentBulkEntry.
 * Returns parsed fields for the first matching pattern.
 */
function parseLine(line: string) {
  const trimmedLine = line.trim();

  for (const [patternName, pattern] of Object.entries(REGEX_PATTERNS)) {
    const match = trimmedLine.match(pattern);
    if (!match) continue;

    const testName = match[1]?.trim().replace(/[,;:]+$/, '');
    const valueStr = match[2]?.replace(/,/g, '');
    const unit = match[3]?.trim() || '';

    if (!testName || !valueStr) continue;

    const value = parseFloat(valueStr);
    if (isNaN(value)) continue;

    const result: Record<string, any> = {
      patternName,
      test_name: testName,
      value,
      unit,
      ref_range_min: null as number | null,
      ref_range_max: null as number | null,
      ref_range_text: null as string | null,
      status: null as string | null,
    };

    // Parse reference range
    if (match[4] && match[5]) {
      const rangeMin = parseFloat(match[4].replace(/,/g, ''));
      const rangeMax = parseFloat(match[5].replace(/,/g, ''));
      if (!isNaN(rangeMin) && !isNaN(rangeMax)) {
        result.ref_range_min = rangeMin;
        result.ref_range_max = rangeMax;
      }
    } else if (match[6]) {
      const compText = match[6].trim();
      result.ref_range_text = compText;

      const compMatch = compText.match(/^([<>\u2264\u2265])\s*([0-9.,]+)$/);
      if (compMatch) {
        const op = compMatch[1];
        const num = parseFloat(compMatch[2].replace(/,/g, ''));
        if (!isNaN(num)) {
          if (op === '<' || op === '\u2264') {
            result.ref_range_max = num;
          } else if (op === '>' || op === '\u2265') {
            result.ref_range_min = num;
          }
        }
      }
    }

    // Auto-calculate status
    if (result.value !== null) {
      if (
        typeof result.ref_range_min === 'number' &&
        typeof result.ref_range_max === 'number'
      ) {
        if (result.value > result.ref_range_max) result.status = 'high';
        else if (result.value < result.ref_range_min) result.status = 'low';
        else result.status = 'normal';
      } else if (typeof result.ref_range_max === 'number') {
        result.status = result.value > result.ref_range_max ? 'high' : 'normal';
      } else if (typeof result.ref_range_min === 'number') {
        result.status = result.value < result.ref_range_min ? 'low' : 'normal';
      }
    }

    return result;
  }

  return null;
}

describe('TestComponentBulkEntry Parser', () => {
  describe('TABULAR_PATTERN: numeric range parsing', () => {
    it('should correctly parse min and max from "3.6-10.0"', () => {
      const result = parseLine('Leukozyten 4.4 /nl 3.6-10.0');
      expect(result).not.toBeNull();
      expect(result!.test_name).toBe('Leukozyten');
      expect(result!.value).toBe(4.4);
      expect(result!.unit).toBe('/nl');
      expect(result!.ref_range_min).toBe(3.6);
      expect(result!.ref_range_max).toBe(10.0);
      expect(result!.status).toBe('normal');
    });

    it('should detect high status when value exceeds max', () => {
      const result = parseLine('Leukozyten 12.5 /nl 3.6-10.0');
      expect(result).not.toBeNull();
      expect(result!.ref_range_min).toBe(3.6);
      expect(result!.ref_range_max).toBe(10.0);
      expect(result!.status).toBe('high');
    });

    it('should detect low status when value is below min', () => {
      const result = parseLine('Leukozyten 2.1 /nl 3.6-10.0');
      expect(result).not.toBeNull();
      expect(result!.ref_range_min).toBe(3.6);
      expect(result!.ref_range_max).toBe(10.0);
      expect(result!.status).toBe('low');
    });

    it('should handle integer ranges', () => {
      const result = parseLine('Hemoglobin 14 g/dL 12-17');
      expect(result).not.toBeNull();
      expect(result!.ref_range_min).toBe(12);
      expect(result!.ref_range_max).toBe(17);
      expect(result!.status).toBe('normal');
    });

    it('should handle en-dash separator', () => {
      const result = parseLine('Glucose 95 mg/dL 70\u201399');
      expect(result).not.toBeNull();
      expect(result!.ref_range_min).toBe(70);
      expect(result!.ref_range_max).toBe(99);
      expect(result!.status).toBe('normal');
    });

    it('should handle spaces around range separator', () => {
      const result = parseLine('WBC 7.5 K/uL 4.5 - 11.0');
      expect(result).not.toBeNull();
      expect(result!.ref_range_min).toBe(4.5);
      expect(result!.ref_range_max).toBe(11.0);
    });
  });

  describe('TABULAR_PATTERN: comparison operator ranges', () => {
    it('should parse "< 0.41" as upper bound', () => {
      const result = parseLine('Eosinophile abs. 0.19 /nl < 0.41');
      expect(result).not.toBeNull();
      expect(result!.ref_range_text).toBe('< 0.41');
      expect(result!.ref_range_max).toBe(0.41);
      expect(result!.ref_range_min).toBeNull();
      expect(result!.status).toBe('normal');
    });

    it('should detect high status when value exceeds upper bound', () => {
      const result = parseLine('Eosinophile abs. 0.50 /nl < 0.41');
      expect(result).not.toBeNull();
      expect(result!.ref_range_max).toBe(0.41);
      expect(result!.status).toBe('high');
    });

    it('should parse "> 39" as lower bound', () => {
      const result = parseLine('Test 50 mg/dL > 39');
      expect(result).not.toBeNull();
      expect(result!.ref_range_text).toBe('> 39');
      expect(result!.ref_range_min).toBe(39);
      expect(result!.ref_range_max).toBeNull();
      expect(result!.status).toBe('normal');
    });

    it('should detect low status when value is below lower bound', () => {
      const result = parseLine('Test 30 mg/dL > 39');
      expect(result).not.toBeNull();
      expect(result!.ref_range_min).toBe(39);
      expect(result!.status).toBe('low');
    });

    it('should handle comparison without space', () => {
      const result = parseLine('CRP 0.3 mg/dL <0.5');
      expect(result).not.toBeNull();
      expect(result!.ref_range_text).toBe('<0.5');
      expect(result!.ref_range_max).toBe(0.5);
      expect(result!.status).toBe('normal');
    });
  });

  describe('FULL_PATTERN: colon-delimited format', () => {
    it('should parse numeric range in parentheses', () => {
      const result = parseLine('WBC: 7.5 x10E3/uL (3.6-10.0)');
      expect(result).not.toBeNull();
      expect(result!.test_name).toBe('WBC');
      expect(result!.value).toBe(7.5);
      expect(result!.ref_range_min).toBe(3.6);
      expect(result!.ref_range_max).toBe(10.0);
      expect(result!.status).toBe('normal');
    });

    it('should parse "Normal range:" prefix', () => {
      const result = parseLine('Glucose: 95 mg/dL (Normal range: 70-100)');
      expect(result).not.toBeNull();
      expect(result!.ref_range_min).toBe(70);
      expect(result!.ref_range_max).toBe(100);
      expect(result!.status).toBe('normal');
    });

    it('should parse comparison operator in parentheses', () => {
      const result = parseLine('TSH: 0.30 mIU/L (<0.41)');
      expect(result).not.toBeNull();
      expect(result!.ref_range_text).toBe('<0.41');
      expect(result!.ref_range_max).toBe(0.41);
      expect(result!.ref_range_min).toBeNull();
      expect(result!.status).toBe('normal');
    });

    it('should parse comparison with space in parentheses', () => {
      const result = parseLine('CRP: 0.8 mg/dL (< 1.0)');
      expect(result).not.toBeNull();
      expect(result!.ref_range_text).toBe('< 1.0');
      expect(result!.ref_range_max).toBe(1.0);
      expect(result!.status).toBe('normal');
    });

    it('should parse greater-than comparison in parentheses', () => {
      const result = parseLine('HDL: 55 mg/dL (>40)');
      expect(result).not.toBeNull();
      expect(result!.ref_range_text).toBe('>40');
      expect(result!.ref_range_min).toBe(40);
      expect(result!.ref_range_max).toBeNull();
      expect(result!.status).toBe('normal');
    });

    it('should detect high for comparison exceeding upper bound', () => {
      const result = parseLine('CRP: 2.5 mg/dL (<1.0)');
      expect(result).not.toBeNull();
      expect(result!.ref_range_max).toBe(1.0);
      expect(result!.status).toBe('high');
    });

    it('should parse "Normal range:" prefix with less-than comparison', () => {
      const result = parseLine('Cholesterol: 195 mg/dL (Normal range: <200)');
      expect(result).not.toBeNull();
      expect(result!.ref_range_text).toBe('<200');
      expect(result!.ref_range_max).toBe(200);
      expect(result!.ref_range_min).toBeNull();
      expect(result!.status).toBe('normal');
    });

    it('should parse "Normal range:" prefix with greater-than comparison', () => {
      const result = parseLine('HDL: 45 mg/dL (Normal range: >40)');
      expect(result).not.toBeNull();
      expect(result!.ref_range_text).toBe('>40');
      expect(result!.ref_range_min).toBe(40);
      expect(result!.ref_range_max).toBeNull();
      expect(result!.status).toBe('normal');
    });
  });

  describe('CSV_PATTERN: reference range parsing', () => {
    it('should parse numeric range from CSV format', () => {
      const result = parseLine('Glucose,125,mg/dL,70-100,Normal');
      expect(result).not.toBeNull();
      expect(result!.patternName).toBe('CSV_PATTERN');
      expect(result!.test_name).toBe('Glucose');
      expect(result!.value).toBe(125);
      expect(result!.unit).toBe('mg/dL');
      expect(result!.ref_range_min).toBe(70);
      expect(result!.ref_range_max).toBe(100);
    });

    it('should parse BUN with numeric range', () => {
      const result = parseLine('BUN,18,mg/dL,7-20,Normal');
      expect(result).not.toBeNull();
      expect(result!.ref_range_min).toBe(7);
      expect(result!.ref_range_max).toBe(20);
      expect(result!.status).toBe('normal');
    });

    it('should auto-calculate high status from CSV range', () => {
      const result = parseLine('Glucose,125,mg/dL,70-100');
      expect(result).not.toBeNull();
      expect(result!.ref_range_min).toBe(70);
      expect(result!.ref_range_max).toBe(100);
      expect(result!.status).toBe('high');
    });

    it('should parse comparison operator range from CSV', () => {
      const result = parseLine('Cholesterol,195,mg/dL,<200,Normal');
      expect(result).not.toBeNull();
      expect(result!.ref_range_text).toBe('<200');
      expect(result!.ref_range_max).toBe(200);
      expect(result!.ref_range_min).toBeNull();
      expect(result!.status).toBe('normal');
    });

    it('should parse greater-than comparison from CSV', () => {
      const result = parseLine('HDL,55,mg/dL,>40');
      expect(result).not.toBeNull();
      expect(result!.ref_range_text).toBe('>40');
      expect(result!.ref_range_min).toBe(40);
      expect(result!.ref_range_max).toBeNull();
      expect(result!.status).toBe('normal');
    });

    it('should handle CSV with no range column', () => {
      const result = parseLine('BUN,18,mg/dL');
      expect(result).not.toBeNull();
      expect(result!.test_name).toBe('BUN');
      expect(result!.value).toBe(18);
      expect(result!.unit).toBe('mg/dL');
      expect(result!.ref_range_min).toBeNull();
      expect(result!.ref_range_max).toBeNull();
    });

    it('should handle tab-separated CSV format', () => {
      const result = parseLine('WBC\t7.5\tK/uL\t4.5-11.0\tNormal');
      expect(result).not.toBeNull();
      expect(result!.ref_range_min).toBe(4.5);
      expect(result!.ref_range_max).toBe(11.0);
    });
  });

  describe('Auto-status calculation edge cases', () => {
    it('should set normal when value equals ref_range_min', () => {
      const result = parseLine('Test 3.6 unit 3.6-10.0');
      expect(result).not.toBeNull();
      expect(result!.status).toBe('normal');
    });

    it('should set normal when value equals ref_range_max', () => {
      const result = parseLine('Test 10.0 unit 3.6-10.0');
      expect(result).not.toBeNull();
      expect(result!.status).toBe('normal');
    });

    it('should set normal when value equals upper bound comparison', () => {
      const result = parseLine('Test 0.41 unit < 0.41');
      expect(result).not.toBeNull();
      expect(result!.status).toBe('normal');
    });

    it('should set normal when value equals lower bound comparison', () => {
      const result = parseLine('Test 39 unit > 39');
      expect(result).not.toBeNull();
      expect(result!.status).toBe('normal');
    });
  });
});

describe('UNIT_PATTERN: units with a decimal', () => {
  it.each([
    ['Estimated GFR: 99 mL/min/1.73m2 (>60)', 'mL/min/1.73m2'],
    ['eGFR: 88 mL/min/1.73 (>59)', 'mL/min/1.73'],
    ['eGFR: 88 mL/min/1.73m² (>59)', 'mL/min/1.73m²'],
  ])('keeps the whole unit and the range of "%s"', (line, unit) => {
    const match = line.match(REGEX_PATTERNS.FULL_PATTERN);
    expect(match).not.toBeNull();
    expect(match![3]).toBe(unit);
    expect(match![6]).toMatch(/^>\d+$/);
  });

  it.each([
    ['WBC: 7.5 x10E3/uL (4.0-11.0)', 'x10E3/uL'],
    ['Glucose: 91 mg/dL (60-100)', 'mg/dL'],
    ['Hematocrit: 42.8 % (39.5-50.5)', '%'],
  ])('leaves the unit of "%s" as it was', (line, unit) => {
    const match = line.match(REGEX_PATTERNS.FULL_PATTERN);
    expect(match![3]).toBe(unit);
    expect(match![4]).not.toBeUndefined();
    expect(match![5]).not.toBeUndefined();
  });

  it('keeps the range of a tabular line with a decimal unit', () => {
    const match = 'eGFR 88 mL/min/1.73m2 60-120'.match(
      REGEX_PATTERNS.TABULAR_PATTERN
    );
    expect(match![3]).toBe('mL/min/1.73m2');
    expect([match![4], match![5]]).toEqual(['60', '120']);
  });
});

/**
 * Textual / semi-quantitative results (Epic MyChart urinalysis, GFR, etc.).
 * These are emitted by the backend Epic MyChart card parser as bare
 * "Name: token" lines and stored as free-text results.
 */
describe('TEXTUAL_PATTERN: semi-quantitative results', () => {
  const cases: Array<[string, string, string]> = [
    ['Ketones, UA: Trace', 'Ketones, UA', 'Trace'],
    ['Squamous Epi (lpf), UA: Few', 'Squamous Epi (lpf), UA', 'Few'],
    ['WBC, UA: None seen', 'WBC, UA', 'None seen'],
    ['Bacteria, UA: None', 'Bacteria, UA', 'None'],
    ['GFR Calculation: >60', 'GFR Calculation', '>60'],
    ['Epithelial Cells (non renal): 0-10', 'Epithelial Cells (non renal)', '0-10'],
    ['Glucose, UA: 3+', 'Glucose, UA', '3+'],
    ['Urine Clarity: Clear', 'Urine Clarity', 'Clear'],
    ['Urine Clarity: Slightly Cloudy', 'Urine Clarity', 'Slightly Cloudy'],
    ['Urine Clarity: Sl Cloudy', 'Urine Clarity', 'Sl Cloudy'],
    ['Urine Clarity: Sl. Hazy', 'Urine Clarity', 'Sl. Hazy'],
  ];

  it.each(cases)('parses "%s"', (line, expectedName, expectedValue) => {
    const match = line.match(TEXTUAL_PATTERN);
    expect(match).not.toBeNull();
    expect(match![1].trim()).toBe(expectedName);
    expect(match![2].trim()).toBe(expectedValue);
  });

  it.each([
    [
      'C-Reactive Protein: >60 mg/L (<5) [High]',
      'C-Reactive Protein',
      { textual_value: '>60 mg/L (<5)', status: 'high' },
    ],
    [
      'C-Reactive Protein: <0.15 mg/dL (<0.50)',
      'C-Reactive Protein',
      { textual_value: '<0.15 mg/dL (<0.50)' },
    ],
    [
      'Estimated GFR: >90 mL/min/1.73m2 (>60)',
      'Estimated GFR',
      { textual_value: '>90 mL/min/1.73m2 (>60)' },
    ],
    [
      'GFR Calculation: >60 mL/min (>=60)',
      'GFR Calculation',
      { textual_value: '>60 mL/min (>=60)' },
    ],
    [
      'HDL Cholesterol: >90 mg/dL (progn.günstig: > 60; Risiko erhöht: < 40)',
      'HDL Cholesterol',
      {
        textual_value:
          '>90 mg/dL (progn.günstig: > 60; Risiko erhöht: < 40)',
      },
    ],
    [
      'Thyroid Stimulating Hormone: <0.01 mIU/L (0.27 - 4.2 (Erw.)) [Low]',
      'Thyroid Stimulating Hormone',
      { textual_value: '<0.01 mIU/L (0.27 - 4.2 (Erw.))', status: 'low' },
    ],
    ['GFR Calculation: >60', 'GFR Calculation', { textual_value: '>60' }],
    ['Glucose, UA: 3+', 'Glucose, UA', { textual_value: '3+' }],
  ])('keeps the unit, range and flag of "%s"', (line, name, fields) => {
    const match = line.match(TEXTUAL_PATTERN);
    expect(match).not.toBeNull();
    expect(match![1].trim()).toBe(name);
    expect(textualFieldsFromMatch(match!)).toEqual(fields);
  });

  it('does not match numeric results with unit and range', () => {
    expect('WBC: 14.2 x10E3/uL (3.4 - 10.8)'.match(TEXTUAL_PATTERN)).toBeNull();
  });

  it('does not match a bare decimal value', () => {
    expect('Anion Gap: 10.0'.match(TEXTUAL_PATTERN)).toBeNull();
  });

  it('does not match standard qualitative values (handled elsewhere)', () => {
    expect('Protein, UA: Negative'.match(TEXTUAL_PATTERN)).toBeNull();
  });
});

describe('QUALITATIVE_PATTERN precedence', () => {
  it('matches standard qualitative value', () => {
    const match = 'Protein, UA: Negative'.match(QUALITATIVE_PATTERN);
    expect(match).not.toBeNull();
    expect(match![1].trim()).toBe('Protein, UA');
    expect(match![2].toLowerCase()).toBe('negative');
  });
});
