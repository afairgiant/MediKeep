import { describe, expect, it } from 'vitest';

import {
  applyPrefill,
  isInlineCreateType,
  prefillFromParent,
} from '../inlineCreatePrefill';

const visit = { practitioner_id: 12, date: '2026-03-01', reason: 'Checkup' };

describe('prefillFromParent', () => {
  it('copies the practitioner as a string, and the date for a same-event pair', () => {
    expect(prefillFromParent('visits', 'procedures', visit)).toEqual({
      practitionerId: '12',
      date: '2026-03-01',
    });
    expect(
      prefillFromParent('visits', 'labResults', {
        ...visit,
        practitioner_id: '12',
      })
    ).toEqual({ practitionerId: '12', date: '2026-03-01' });
  });

  it('copies the date the other way, from a record to a new visit', () => {
    expect(
      prefillFromParent('procedures', 'visits', {
        practitioner_id: '5',
        procedure_date: '2026-02-10',
      })
    ).toEqual({ practitionerId: '5', date: '2026-02-10' });
    expect(
      prefillFromParent('labResults', 'visits', {
        practitioner_id: '5',
        ordered_date: '2026-02-11',
      })
    ).toEqual({ practitionerId: '5', date: '2026-02-11' });
  });

  it.each(['injuries', 'conditions', 'medications', 'treatments'] as const)(
    'copies only the practitioner from a visit into a new %s record',
    child => {
      expect(prefillFromParent('visits', child, visit)).toEqual({
        practitionerId: '12',
      });
    }
  );

  it('copies the treatment plan into a treatment description, and back', () => {
    expect(
      prefillFromParent('visits', 'treatments', {
        ...visit,
        treatment_plan: 'Physio twice a week',
      })
    ).toEqual({ practitionerId: '12', planText: 'Physio twice a week' });
    expect(
      prefillFromParent('treatments', 'visits', {
        practitioner_id: '5',
        description: 'Physio twice a week',
        start_date: '2026-02-01',
      })
    ).toEqual({ practitionerId: '5', planText: 'Physio twice a week' });
  });

  it('copies the tags for every pair, as a new array, and skips empty ones', () => {
    const tags = ['knee', 'follow-up'];
    const prefill = prefillFromParent('visits', 'injuries', { ...visit, tags });
    expect(prefill.tags).toEqual(['knee', 'follow-up']);
    expect(prefill.tags).not.toBe(tags);
    expect(
      prefillFromParent('symptoms', 'visits', { tags: ['a'] }).tags
    ).toEqual(['a']);
    expect(prefillFromParent('visits', 'injuries', { tags: [] })).toEqual({});
    expect(
      prefillFromParent('visits', 'injuries', { tags: undefined })
    ).toEqual({});
    expect(
      prefillFromParent('visits', 'injuries', { tags: ['a', '', 3] }).tags
    ).toEqual(['a']);
  });

  it('copies no plan text for other pairs, or when it is blank', () => {
    expect(
      prefillFromParent('visits', 'procedures', {
        ...visit,
        treatment_plan: 'Physio',
      })
    ).not.toHaveProperty('planText');
    expect(
      prefillFromParent('visits', 'treatments', {
        ...visit,
        treatment_plan: '  ',
      })
    ).toEqual({ practitionerId: '12' });
  });

  it('copies nothing into a symptom, which has no practitioner', () => {
    expect(prefillFromParent('visits', 'symptoms', visit)).toEqual({});
  });

  it('copies nothing from a symptom, which has no practitioner', () => {
    expect(
      prefillFromParent('symptoms', 'visits', {
        practitioner_id: '9',
        first_occurrence_date: '2026-01-01',
      })
    ).toEqual({});
  });

  it('leaves out blank values', () => {
    expect(
      prefillFromParent('visits', 'procedures', {
        practitioner_id: '',
        date: '',
      })
    ).toEqual({});
    expect(
      prefillFromParent('visits', 'procedures', {
        practitioner_id: null,
        date: null,
      })
    ).toEqual({});
    expect(prefillFromParent('visits', 'procedures', {})).toEqual({});
  });
});

describe('applyPrefill', () => {
  const procedure = {
    procedure_name: '',
    procedure_date: '',
    practitioner_id: '',
    status: 'scheduled',
  };

  it('sets the child form fields and keeps the rest', () => {
    expect(
      applyPrefill('procedures', procedure, {
        practitionerId: '12',
        date: '2026-03-01',
      })
    ).toEqual({
      procedure_name: '',
      procedure_date: '2026-03-01',
      practitioner_id: '12',
      status: 'scheduled',
    });
  });

  it('uses the date field of the child, a visit being the "date" field', () => {
    expect(
      applyPrefill('visits', { date: '', practitioner_id: '' }, { date: 'D' })
    ).toEqual({ date: 'D', practitioner_id: '' });
    expect(
      applyPrefill('labResults', {}, { practitionerId: '3', date: 'D' })
    ).toEqual({ practitioner_id: '3', ordered_date: 'D' });
  });

  it('sets the treatment description or the visit treatment plan from the plan text', () => {
    expect(
      applyPrefill('treatments', { description: '' }, { planText: 'Physio' })
    ).toEqual({ description: 'Physio' });
    expect(
      applyPrefill('visits', { treatment_plan: '' }, { planText: 'Physio' })
    ).toEqual({ treatment_plan: 'Physio' });
    expect(
      applyPrefill('procedures', { description: '' }, { planText: 'Physio' })
    ).toEqual({ description: '' });
  });

  it('sets the tags as a copy of the parent list', () => {
    const tags = ['knee'];
    const result = applyPrefill('injuries', { tags: [] as string[] }, { tags });
    expect(result.tags).toEqual(['knee']);
    expect(result.tags).not.toBe(tags);
    expect(applyPrefill('symptoms', { tags: [] }, { tags: ['a'] })).toEqual({
      tags: ['a'],
    });
  });

  it('returns the initial data untouched when there is nothing to copy', () => {
    expect(applyPrefill('procedures', procedure, undefined)).toBe(procedure);
    expect(applyPrefill('procedures', procedure, {})).toEqual(procedure);
  });

  it('does not set a practitioner on a symptom, and does not change the initial data', () => {
    const symptom = { symptom_name: '' };
    expect(applyPrefill('symptoms', symptom, { practitionerId: '12' })).toEqual(
      symptom
    );
    applyPrefill('procedures', procedure, { practitionerId: '12' });
    expect(procedure.practitioner_id).toBe('');
  });
});

describe('isInlineCreateType', () => {
  it('accepts the record types a form can copy from and rejects the rest', () => {
    expect(isInlineCreateType('labResults')).toBe(true);
    expect(isInlineCreateType('injuries')).toBe(true);
    expect(isInlineCreateType('imaging-studies')).toBe(false);
    expect(isInlineCreateType('toString')).toBe(false);
    expect(isInlineCreateType('')).toBe(false);
  });
});
