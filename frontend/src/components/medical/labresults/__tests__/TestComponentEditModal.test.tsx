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
  edit: () => void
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
  edit();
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

  // Switching the result type away and back leaves the bounds unset (undefined),
  // not cleared: they are not sent, so they stay stored and the status must too.
  it('does not clear the status when a result type round trip leaves the bounds unset', async () => {
    const payload = await saveAfter(makeComponent(), () => {
      fireEvent.click(screen.getByLabelText(/qualitative \(pos\/neg\)/i));
      fireEvent.click(screen.getByLabelText(/quantitative \(numeric\)/i));
      fireEvent.change(screen.getByLabelText(/^value$/i), {
        target: { value: '80' },
      });
    });

    expect(payload.status).toBeUndefined();
  });

  // After the round trip both bounds are undefined, but the stored ones stay. A
  // bound typed and cleared again is null; the other still applies to the status.
  it('derives the status from the stored bound that is still kept after a round trip', async () => {
    const payload = await saveAfter(makeComponent(), () => {
      fireEvent.click(screen.getByLabelText(/qualitative \(pos\/neg\)/i));
      fireEvent.click(screen.getByLabelText(/quantitative \(numeric\)/i));
      fireEvent.change(screen.getByLabelText(/^value$/i), {
        target: { value: '110' },
      });
      fireEvent.change(screen.getByLabelText(/minimum/i), {
        target: { value: '70' },
      });
      fireEvent.change(screen.getByLabelText(/minimum/i), {
        target: { value: '' },
      });
    });

    expect(payload).toHaveProperty('ref_range_min', null);
    expect(payload.ref_range_max).toBeUndefined();
    expect(payload).toHaveProperty('status', 'high');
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
