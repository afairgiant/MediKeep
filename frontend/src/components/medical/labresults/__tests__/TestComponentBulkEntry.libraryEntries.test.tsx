/**
 * Tests for how Bulk Entry reads the HBsAg and parietal cell library entries,
 * and titer results such as 1:160.
 */

import { describe, it, expect } from 'vitest';
import {
  REGEX_PATTERNS,
  QUALITATIVE_PATTERN,
  TEXTUAL_PATTERN,
} from '../TestComponentBulkEntry';
import { findExactTestMatch } from '../../../../constants/testLibrary';

const firstMatch = (name: string) => findExactTestMatch(name);

describe('HBsAg and parietal cell library matching', () => {
  it.each([
    'HBsAg',
    'HBs-Antigen',
    'HBsAg Screen',
    'Hepatitis B Surface Ag Screen',
    'Hepatitis B Surface Antigen w/Reflex Confirmation',
  ])('links "%s" to the antigen entry', name => {
    expect(firstMatch(name)?.test_name).toBe('Hepatitis B Surface Antigen');
  });

  it('keeps a numeric HBsAg result, since the save filter drops a number on a qualitative test', () => {
    expect(firstMatch('HBsAg')?.result_type).toBe('quantitative');
    const match = 'HBsAg: 0.35 COI (<1.0)'.match(REGEX_PATTERNS.FULL_PATTERN);
    expect(match![2]).toBe('0.35');
    expect(match![3]).toBe('COI');
  });

  it('still reads a screen result as qualitative from the line itself', () => {
    expect('HBsAg: Negative'.match(QUALITATIVE_PATTERN)![2]).toBe('Negative');
  });

  it.each([
    'Parietal Cell Ab W/Refl Titer',
    'Parietal Cell Antibody with Reflex to Titer',
  ])('does not link the titer order "%s" to the U/mL entry', name => {
    expect(firstMatch(name)).toBeUndefined();
  });
});

describe('2-hour insulin, PT%, urine clarity, hsCRP, anion gap and H. pylori library matching', () => {
  it.each([
    ['Insulin 2h', 'Insulin, 2-Hour Post-Glucose'],
    ['2-Hour OGTT Insulin', 'Insulin, 2-Hour Post-Glucose'],
    ['Insulin, 2 Hours Post 75g Glucose', 'Insulin, 2-Hour Post-Glucose'],
    ['Postprandial Insulin 2h', 'Insulin, 2-Hour Postprandial'],
    ['Insulin, 2 Hours Post Meal', 'Insulin, 2-Hour Postprandial'],
    ['PT%', 'Prothrombin Activity'],
    ['Quick %', 'Prothrombin Activity'],
    ['Quick-Wert', 'Prothrombin Activity'],
    ['Temps de Quick (%)', 'Prothrombin Activity'],
    ['Urine Clarity', 'Urine Clarity'],
    ['Clarity of Urine', 'Urine Clarity'],
    ['hsCRP', 'High-Sensitivity C-Reactive Protein'],
    ['hs-CRP', 'High-Sensitivity C-Reactive Protein'],
    ['High Sensitivity CRP', 'High-Sensitivity C-Reactive Protein'],
    ['Cardiac CRP', 'High-Sensitivity C-Reactive Protein'],
    ['Anion Gap', 'Anion Gap'],
    ['AG', 'Anion Gap'],
    ['AnGAP', 'Anion Gap'],
    ['Serum Anion Gap', 'Anion Gap'],
    ['H. pylori Antibody', 'Helicobacter pylori IgG'],
    ['H. pylori IgG', 'Helicobacter pylori IgG'],
    ['Helicobacter pylori IgG', 'Helicobacter pylori IgG'],
  ])('links "%s" to %s', (name, canonical) => {
    expect(firstMatch(name)?.test_name).toBe(canonical);
  });

  it('keeps fasting insulin, PT seconds, total protein, urine color and standard CRP on their own entries', () => {
    expect(firstMatch('Insulin')?.test_name).toBe('Insulin');
    expect(firstMatch('Fasting Insulin')?.test_name).toBe('Insulin');
    expect(firstMatch('PT')?.test_name).toBe('Prothrombin Time');
    expect(firstMatch('TP')?.test_name).toBe('Total Protein');
    expect(firstMatch('Urine Color')?.test_name).toBe('Urine Color');
    expect(firstMatch('CRP')?.test_name).toBe('C-Reactive Protein');
    expect(firstMatch('C-Reactive Protein')?.test_name).toBe('C-Reactive Protein');
    expect(firstMatch('A/G')?.test_name).toBe('Albumin/Globulin Ratio');
  });

  it('keeps a numeric 2-hour insulin, PT% and hsCRP result, since those entries are quantitative', () => {
    expect(firstMatch('Insulin 2h')?.result_type).toBe('quantitative');
    expect(firstMatch('PT%')?.result_type).toBe('quantitative');
    expect(firstMatch('hsCRP')?.result_type).toBe('quantitative');
    expect(firstMatch('hsCRP')?.default_unit).toBe('mg/L');
    const insulin = 'Insulin 2h: 42 uU/mL'.match(REGEX_PATTERNS.FULL_PATTERN);
    expect(insulin![2]).toBe('42');
    expect(insulin![3]).toBe('uU/mL');
    const pt = 'PT%: 92 %'.match(REGEX_PATTERNS.FULL_PATTERN);
    expect(pt![2]).toBe('92');
    expect(pt![3]).toBe('%');
    const hscrp = 'hsCRP: 1.8 mg/L'.match(REGEX_PATTERNS.FULL_PATTERN);
    expect(hscrp![2]).toBe('1.8');
    expect(hscrp![3]).toBe('mg/L');
    expect(firstMatch('Anion Gap')?.result_type).toBe('quantitative');
    expect(firstMatch('Anion Gap')?.default_unit).toBe('mmol/L');
    const anionGap = 'Anion Gap: 10 mmol/L'.match(REGEX_PATTERNS.FULL_PATTERN);
    expect(anionGap![2]).toBe('10');
    expect(anionGap![3]).toBe('mmol/L');
    expect(firstMatch('H. pylori IgG')?.result_type).toBe('quantitative');
    const hpylori = 'H. pylori IgG: 1.4 Index'.match(REGEX_PATTERNS.FULL_PATTERN);
    expect(hpylori![2]).toBe('1.4');
    expect(hpylori![3]).toBe('Index');
  });

  it('still reads an H. pylori screen result as qualitative from the line itself', () => {
    expect('H. pylori: Negative'.match(QUALITATIVE_PATTERN)![2]).toBe('Negative');
  });

  it('treats urine clarity as a textual descriptive result, not pos/neg', () => {
    expect(firstMatch('Urine Clarity')?.result_type).toBe('textual');
    expect(firstMatch('Urine Clarity')?.default_unit).toBe('');
  });

  it.each([
    ['Urine Clarity: Clear', 'Urine Clarity', 'Clear'],
    ['Clarity of Urine: Slightly Cloudy', 'Clarity of Urine', 'Slightly Cloudy'],
    ['Urine Clarity: Cloudy', 'Urine Clarity', 'Cloudy'],
    ['Urine Turbidity: Hazy', 'Urine Turbidity', 'Hazy'],
    ['Urine Clarity: Turbid', 'Urine Clarity', 'Turbid'],
    ['Urine Clarity: Sl Cloudy', 'Urine Clarity', 'Sl Cloudy'],
    ['Urine Clarity: Sl. Hazy', 'Urine Clarity', 'Sl. Hazy'],
    ['Urine Turbidity: Sl Turbid', 'Urine Turbidity', 'Sl Turbid'],
  ])('keeps "%s" as written instead of forcing pos/neg', (line, name, value) => {
    const match = line.match(TEXTUAL_PATTERN);
    expect(match).not.toBeNull();
    expect(match![1].trim()).toBe(name);
    expect(match![2].trim()).toBe(value);
  });

  it.each([
    'Factor II Activity',
    'Quick Test',
    'H. pylori Antigen',
    'Helicobacter pylori Stool Antigen',
    'H. pylori',
    'Postprandial Insulin',
    'Temps de Quick',
  ])('does not link the generic name "%s"', name => {
    expect(firstMatch(name)).toBeUndefined();
  });
});

describe('TEXTUAL_PATTERN: titers', () => {
  it.each([
    ['Parietal Cell Antibody: 1:40', 'Parietal Cell Antibody', '1:40'],
    ['Parietal Cell Ab: 1:80', 'Parietal Cell Ab', '1:80'],
    ['ANA: 1:160', 'ANA', '1:160'],
    ['VDRL: 1:8', 'VDRL', '1:8'],
    ['ANA: <1:40', 'ANA', '<1:40'],
    ['ANA: >1:1280', 'ANA', '>1:1280'],
  ])('keeps "%s" as written instead of reading it as 1', (line, name, value) => {
    const match = line.match(TEXTUAL_PATTERN);
    expect(match).not.toBeNull();
    expect(match![1].trim()).toBe(name);
    expect(match![2].trim()).toBe(value);
  });

  it.each(['Collection Time: 10:30', 'Ratio: 2:1', 'Parietal Cell Antibody: 4.8 U/mL'])(
    'does not treat "%s" as a titer',
    line => {
      expect(line.match(TEXTUAL_PATTERN)).toBeNull();
    }
  );
});
