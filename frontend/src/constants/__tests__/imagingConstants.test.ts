import { describe, it, expect } from 'vitest';
import {
  getModalityFilterOptions,
  getModalityLabel,
  getModalityOptionLabel,
  getStudyTitle,
} from '../imagingConstants';
import { makeStudy } from '../../components/medical/imaging/__tests__/fixtures';

const t = (key: string, fallback: string) =>
  ({ 'imaging:modalities.MR': 'MRI', 'imaging:modalities.CR': 'X-ray' })[key] ??
  fallback;

describe('imaging constants', () => {
  it('names known modalities and shows unknown codes as-is', () => {
    expect(getModalityLabel('MR', t)).toBe('MRI');
    expect(getModalityLabel('ZZ', t)).toBe('ZZ');
  });

  it('adds the code to an option label only when the name differs', () => {
    expect(getModalityOptionLabel('MR', t)).toBe('MRI (MR)');
    expect(getModalityOptionLabel('ZZ', t)).toBe('ZZ');
  });

  it('builds sorted, de-duplicated filter options from the studies', () => {
    const studies = [
      makeStudy({ modalities: ['MR', 'CR'] }),
      makeStudy({ modalities: ['CR'] }),
      makeStudy({ modalities: null }),
    ];

    expect(getModalityFilterOptions(studies, t)).toEqual([
      { value: 'CR', label: 'X-ray (CR)' },
      { value: 'MR', label: 'MRI (MR)' },
    ]);
  });

  it("titles a study by the user's name, then description, then modalities, then a generic name", () => {
    expect(getStudyTitle(makeStudy({ title: 'Before surgery' }), t)).toBe(
      'Before surgery'
    );
    expect(getStudyTitle(makeStudy(), t)).toBe('CT Chest with contrast');
    expect(
      getStudyTitle(
        makeStudy({ study_description: null, modalities: ['MR'] }),
        t
      )
    ).toBe('MRI');
    expect(
      getStudyTitle(makeStudy({ study_description: null, modalities: [] }), t)
    ).toBe('Untitled study');
  });
});
