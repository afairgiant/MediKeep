import { describe, it, expect, vi, beforeEach } from 'vitest';
import { screen, fireEvent, waitFor } from '@testing-library/react';
import render from '../../../../test-utils/render';
import TestComponentEditModal from '../TestComponentEditModal';
import type { LabTestComponent } from '../../../../services/api/labTestComponentApi';

vi.mock('../../../../services/logger', () => ({
  default: { info: vi.fn(), warn: vi.fn(), error: vi.fn(), debug: vi.fn() },
}));

const makeComponent = (
  overrides: Partial<LabTestComponent> = {}
): LabTestComponent => ({
  id: 5,
  lab_result_id: 1,
  test_name: 'Glucose',
  value: 110,
  unit: 'mg/dL',
  ref_range_min: 70,
  ref_range_max: 99,
  status: 'high',
  category: 'chemistry',
  result_type: 'quantitative',
  ...overrides,
});

async function saveAfter(
  component: LabTestComponent,
  edit: () => unknown
): Promise<Partial<LabTestComponent>> {
  const onSubmit = vi.fn().mockResolvedValue(undefined);
  render(
    <TestComponentEditModal
      component={component}
      opened
      onClose={vi.fn()}
      onSubmit={onSubmit}
    />
  );
  await edit();
  fireEvent.click(await screen.findByRole('button', { name: /save changes/i }));
  await waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(1));
  return onSubmit.mock.calls[0][0];
}

const clear = (label: RegExp) => () =>
  fireEvent.change(screen.getByLabelText(label), { target: { value: '' } });

const setUnit = () =>
  fireEvent.change(screen.getByLabelText(/unit/i), {
    target: { value: 'mmol/L' },
  });

describe('TestComponentEditModal clearing the reference range', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  // The key must be present and null: an undefined value is dropped from the
  // JSON body and the server then keeps the stored bound.
  it.each([
    ['Maximum', /maximum/i, 'ref_range_max', 'ref_range_min', 70],
    ['Minimum', /minimum/i, 'ref_range_min', 'ref_range_max', 99],
  ])(
    'sends null for a cleared %s and leaves the other bound alone',
    async (_name, label, clearedKey, keptKey, keptValue) => {
      const payload = await saveAfter(makeComponent(), clear(label));

      expect(payload).toHaveProperty(clearedKey, null);
      expect(payload).toHaveProperty(keptKey, keptValue);
    }
  );

  it('clears the status as well when the last bound is cleared', async () => {
    const payload = await saveAfter(
      makeComponent({ ref_range_min: null }),
      clear(/maximum/i)
    );

    expect(payload).toHaveProperty('ref_range_max', null);
    expect(payload).toHaveProperty('status', null);
  });

  it('recalculates the status when another bound remains', async () => {
    const payload = await saveAfter(makeComponent(), clear(/maximum/i));

    expect(payload).toHaveProperty('status', 'normal');
  });

  // A bound the dialog never held must not be sent as null: someone else may add
  // one while the dialog is open, and a stale save would wipe it.
  it('leaves a stored status and absent bounds alone when no range was cleared', async () => {
    const payload = await saveAfter(
      makeComponent({ ref_range_min: null, ref_range_max: null }),
      setUnit
    );

    // undefined is dropped from the JSON body; null would be sent and clear it
    expect(payload.status).toBeUndefined();
    expect(payload.ref_range_min).toBeUndefined();
    expect(payload.ref_range_max).toBeUndefined();
  });
});

describe('TestComponentEditModal switching the result type', () => {
  const pick = (label: RegExp) =>
    fireEvent.click(screen.getByLabelText(label));
  const qualitative = () => pick(/qualitative \(pos\/neg\)/i);
  const quantitative = () => pick(/quantitative \(numeric\)/i);
  const textual = () => pick(/textual \(report\)/i);

  // undefined is dropped from the JSON body and the server keeps the stored
  // value, so what the new type cannot hold has to be sent as null.
  it('clears the numeric result when switching to qualitative', async () => {
    const payload = await saveAfter(makeComponent(), async () => {
      qualitative();
      fireEvent.click(screen.getByPlaceholderText(/select result/i));
      fireEvent.click(await screen.findByRole('option', { name: /positive/i }));
    });

    expect(payload).toMatchObject({
      result_type: 'qualitative',
      qualitative_value: 'positive',
      value: null,
      ref_range_min: null,
      ref_range_max: null,
      status: 'abnormal',
    });
    expect(payload.textual_value).toBeUndefined();
  });

  it('clears the numeric result and the status when switching to textual', async () => {
    const payload = await saveAfter(makeComponent(), () => {
      textual();
      fireEvent.change(screen.getByLabelText(/result text/i), {
        target: { value: 'No acute findings' },
      });
    });

    expect(payload).toMatchObject({
      result_type: 'textual',
      textual_value: 'No acute findings',
      value: null,
      ref_range_min: null,
      ref_range_max: null,
      status: null,
    });
    expect(payload.qualitative_value).toBeUndefined();
  });

  it('clears the qualitative result and the status when switching to quantitative', async () => {
    const payload = await saveAfter(
      makeComponent({
        result_type: 'qualitative',
        qualitative_value: 'positive',
        value: null,
        ref_range_min: null,
        ref_range_max: null,
        status: 'abnormal',
      }),
      () => {
        quantitative();
        fireEvent.change(screen.getByLabelText(/^value$/i), {
          target: { value: '5' },
        });
      }
    );

    expect(payload).toMatchObject({
      result_type: 'quantitative',
      value: 5,
      qualitative_value: null,
      status: null,
    });
  });

  // Without this a misclick on another type and back would send value: null,
  // which the server rejects, or wipe the stored range once a value is typed.
  it('gives back the stored result when switched away and back', async () => {
    const payload = await saveAfter(makeComponent(), () => {
      qualitative();
      quantitative();
    });

    expect(payload).toMatchObject({
      result_type: 'quantitative',
      value: 110,
      unit: 'mg/dL',
      ref_range_min: 70,
      ref_range_max: 99,
      status: 'high',
    });
    expect(payload.qualitative_value).toBeUndefined();
  });

  it('derives the status from the restored range when the value is changed afterwards', async () => {
    const payload = await saveAfter(makeComponent(), () => {
      qualitative();
      quantitative();
      fireEvent.change(screen.getByLabelText(/^value$/i), {
        target: { value: '80' },
      });
    });

    expect(payload).toMatchObject({
      result_type: 'quantitative',
      value: 80,
      ref_range_min: 70,
      ref_range_max: 99,
      status: 'normal',
    });
  });

  // The status picked with a result belongs to that result: it must not come back
  // with the stored one, or a positive result would be saved as normal.
  it('does not keep a status picked before switching away from a qualitative result', async () => {
    const payload = await saveAfter(
      makeComponent({
        result_type: 'qualitative',
        qualitative_value: 'positive',
        value: null,
        ref_range_min: null,
        ref_range_max: null,
        status: 'abnormal',
      }),
      async () => {
        fireEvent.click(screen.getByPlaceholderText(/select result/i));
        fireEvent.click(await screen.findByRole('option', { name: /negative/i }));
        textual();
        qualitative();
      }
    );

    expect(payload).toMatchObject({
      result_type: 'qualitative',
      qualitative_value: 'positive',
    });
    expect(payload.status).toBeUndefined();
  });

  // Rows saved by the earlier switch still hold a number a qualitative result
  // cannot have, which the server rejects on every later save.
  it('clears a number left on a qualitative result by an earlier save', async () => {
    const payload = await saveAfter(
      makeComponent({
        result_type: 'qualitative',
        qualitative_value: 'positive',
        status: 'abnormal',
      }),
      () =>
        fireEvent.change(screen.getByLabelText(/test name/i), {
          target: { value: 'Glucose B' },
        })
    );

    expect(payload).toMatchObject({
      result_type: 'qualitative',
      qualitative_value: 'positive',
      value: null,
      ref_range_min: null,
      ref_range_max: null,
    });
    expect(payload.status).toBeUndefined();
  });
});

describe('TestComponentEditModal saving a quantitative component with no value', () => {
  const valueless = () =>
    makeComponent({
      value: null,
      ref_range_min: null,
      ref_range_max: null,
      status: null,
    });

  // The server rejects value: null as clearing a quantitative value, and
  // result_type without value as a switch to quantitative, so neither may be sent.
  it('sends neither value nor result_type when no value is entered', async () => {
    const payload = await saveAfter(valueless(), setUnit);

    expect(payload).not.toHaveProperty('value');
    expect(payload).not.toHaveProperty('result_type');
    expect(payload).toHaveProperty('unit', 'mmol/L');
  });

  it('sends the value and result_type once a value is entered', async () => {
    const payload = await saveAfter(valueless(), () =>
      fireEvent.change(screen.getByLabelText(/^value$/i), {
        target: { value: '5' },
      })
    );

    expect(payload).toHaveProperty('value', 5);
    expect(payload).toHaveProperty('result_type', 'quantitative');
  });

  it('still sends value and result_type for a component that has a value', async () => {
    const payload = await saveAfter(makeComponent(), setUnit);

    expect(payload).toHaveProperty('value', 110);
    expect(payload).toHaveProperty('result_type', 'quantitative');
  });
});
