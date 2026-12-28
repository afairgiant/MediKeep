import { describe, it, expect, vi, beforeEach } from 'vitest';
import { fireEvent, screen, waitFor } from '@testing-library/react';
import render from '../../test-utils/render';
import VitalsForm from './VitalsForm';
import { notifySuccess } from '../../utils/notifyTranslated';

const preferences = vi.hoisted(() => ({ unitSystem: 'imperial' }));

vi.mock('../../hooks', async importOriginal => ({
  ...(await importOriginal()),
  useTimezone: () => ({}),
}));
vi.mock('../../hooks/useGlobalData', async importOriginal => ({
  ...(await importOriginal()),
  useCurrentPatient: () => ({ patient: { id: 1, height: 71 } }),
}));
vi.mock('../../contexts/UserPreferencesContext', async importOriginal => ({
  ...(await importOriginal()),
  useUserPreferences: () => preferences,
}));
vi.mock('../../utils/notifyTranslated', () => ({
  notifySuccess: vi.fn(),
  notifyError: vi.fn(),
}));

describe('VitalsForm', () => {
  beforeEach(() => {
    preferences.unitSystem = 'imperial';
  });

  it('marks the form so empty-field sample values are styled fainter', () => {
    const { container } = render(
      <VitalsForm patientId={1} onSave={vi.fn()} onCancel={vi.fn()} />
    );

    const root = container.querySelector('.vitals-form');
    expect(root).not.toBeNull();
    // The sample values are placeholders, not entered values, and say so (e.g.)
    const systolic = root.querySelector('input[placeholder="e.g., 120"]');
    expect(systolic).not.toBeNull();
    expect(systolic.getAttribute('placeholder')).toBe('e.g., 120');
    expect(systolic.value).toBe('');
  });

  // #1317: a failed save used to show a "saved" toast, with the reason only on
  // the page behind the dialog
  it('shows why a save failed and no success toast', async () => {
    const onSave = vi.fn().mockResolvedValue(false);
    render(
      <VitalsForm
        patientId={1}
        onSave={onSave}
        onCancel={vi.fn()}
        formError="Systolic Bp: Must be at most 300 (Error: VAL-422)"
      />
    );

    expect(
      await screen.findByText(
        'Systolic Bp: Must be at most 300 (Error: VAL-422)'
      )
    ).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /save vitals/i }));

    await waitFor(() => expect(onSave).toHaveBeenCalled());
    expect(notifySuccess).not.toHaveBeenCalled();
  });

  it('keeps a stored pain score and A1C of 0 when the record is edited', async () => {
    const onSave = vi.fn().mockResolvedValue(true);
    render(
      <VitalsForm
        vitals={{
          id: 5,
          patient_id: 1,
          recorded_date: '2026-01-15T10:00:00Z',
          pain_scale: 0,
          a1c: 0,
        }}
        isEdit
        onSave={onSave}
        onCancel={vi.fn()}
      />
    );

    expect(screen.getByPlaceholderText('e.g., 0')).toHaveValue('0');
    expect(screen.getByPlaceholderText('e.g., 5.7')).toHaveValue('0');

    fireEvent.click(screen.getByRole('button', { name: /update vitals/i }));

    await waitFor(() => expect(onSave).toHaveBeenCalled());
    expect(onSave.mock.calls[0][0]).toMatchObject({ pain_scale: 0, a1c: 0 });
  });

  // #1482: an edit used to replace the recorded height with the profile's
  it('leaves the recorded height alone when a reading is edited', async () => {
    const onSave = vi.fn().mockResolvedValue(true);
    render(
      <VitalsForm
        vitals={{
          id: 5,
          patient_id: 1,
          recorded_date: '2005-01-15T10:00:00Z',
          weight: 50,
          height: 48,
          bmi_height: 48,
        }}
        isEdit
        onSave={onSave}
        onCancel={vi.fn()}
      />
    );

    expect(screen.getByText('15.3')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /update vitals/i }));

    await waitFor(() => expect(onSave).toHaveBeenCalled());
    expect(onSave.mock.calls[0][0]).not.toHaveProperty('height');
  });

  it.each([
    ['resends the stored values when untouched', null, 150],
    ['converts a weight that was changed', '70', 154.32],
  ])('metric edit %s', async (_name, typedWeight, expectedWeight) => {
    preferences.unitSystem = 'metric';
    const onSave = vi.fn().mockResolvedValue(true);
    render(
      <VitalsForm
        vitals={{
          id: 5,
          patient_id: 1,
          recorded_date: '2005-01-15T10:00:00Z',
          weight: 150,
          temperature: 98.7,
          bmi: 22,
        }}
        isEdit
        onSave={onSave}
        onCancel={vi.fn()}
      />
    );

    if (typedWeight) {
      fireEvent.change(screen.getByDisplayValue('68'), {
        target: { value: typedWeight },
      });
    }
    fireEvent.click(screen.getByRole('button', { name: /update vitals/i }));

    await waitFor(() => expect(onSave).toHaveBeenCalled());
    const sent = onSave.mock.calls[0][0];
    expect(sent.weight).toBeCloseTo(expectedWeight, 1);
    expect(sent.temperature).toBe(98.7);
    if (!typedWeight) expect(sent.weight).toBe(150);
  });

  it('records the profile height with a new reading', async () => {
    const onSave = vi.fn().mockResolvedValue(true);
    render(<VitalsForm patientId={1} onSave={onSave} onCancel={vi.fn()} />);

    fireEvent.click(screen.getByRole('button', { name: /save vitals/i }));

    await waitFor(() => expect(onSave).toHaveBeenCalled());
    expect(onSave.mock.calls[0][0].height).toBe(71);
  });

  it('does not give a backdated reading the current profile height', async () => {
    const onSave = vi.fn().mockResolvedValue(true);
    render(<VitalsForm patientId={1} onSave={onSave} onCancel={vi.fn()} />);
    expect(screen.getByLabelText('Height')).toHaveValue('71');

    fireEvent.change(screen.getByLabelText(/Measurement Date/), {
      target: { value: '2010-01-15 10:00' },
    });
    expect(screen.getByLabelText('Height')).toHaveValue('');

    fireEvent.click(screen.getByRole('button', { name: /save vitals/i }));

    await waitFor(() => expect(onSave).toHaveBeenCalled());
    expect(onSave.mock.calls[0][0].recorded_date).toMatch(/^2010-01-15/);
    expect(onSave.mock.calls[0][0]).not.toHaveProperty('height');
  });

  it('keeps a typed height when the date changes', async () => {
    const onSave = vi.fn().mockResolvedValue(true);
    render(<VitalsForm patientId={1} onSave={onSave} onCancel={vi.fn()} />);

    fireEvent.change(screen.getByLabelText('Height'), {
      target: { value: '55' },
    });
    fireEvent.change(screen.getByLabelText(/Measurement Date/), {
      target: { value: '2010-01-15 10:00' },
    });
    fireEvent.click(screen.getByRole('button', { name: /save vitals/i }));

    await waitFor(() => expect(onSave).toHaveBeenCalled());
    expect(onSave.mock.calls[0][0].height).toBe(55);
  });

  it.each([
    ['corrects', '71', 71],
    ['clears', '', null],
  ])('%s a wrong recorded height', async (_name, typed, expected) => {
    const onSave = vi.fn().mockResolvedValue(true);
    render(
      <VitalsForm
        vitals={{
          id: 5,
          patient_id: 1,
          recorded_date: '2026-01-15T10:00:00Z',
          weight: 180,
          height: 17,
          bmi_height: 17,
        }}
        isEdit
        onSave={onSave}
        onCancel={vi.fn()}
      />
    );

    fireEvent.change(screen.getByLabelText('Height'), {
      target: { value: typed },
    });
    fireEvent.click(screen.getByRole('button', { name: /update vitals/i }));

    await waitFor(() => expect(onSave).toHaveBeenCalled());
    expect(onSave.mock.calls[0][0].height).toBe(expected);
  });

  it('refuses a height of 0 instead of erasing the recorded one', async () => {
    const onSave = vi.fn().mockResolvedValue(true);
    render(
      <VitalsForm
        vitals={{
          id: 5,
          patient_id: 1,
          recorded_date: '2026-01-15T10:00:00Z',
          weight: 180,
          height: 70,
          bmi_height: 70,
        }}
        isEdit
        onSave={onSave}
        onCancel={vi.fn()}
      />
    );

    fireEvent.change(screen.getByLabelText('Height'), {
      target: { value: '0' },
    });
    fireEvent.click(screen.getByRole('button', { name: /update vitals/i }));

    expect(
      await screen.findByText(/Height must be at least 12 inches/)
    ).toBeInTheDocument();
    expect(onSave).not.toHaveBeenCalled();
  });

  it('shows an estimated height without saving it', async () => {
    const onSave = vi.fn().mockResolvedValue(true);
    render(
      <VitalsForm
        vitals={{
          id: 5,
          patient_id: 1,
          recorded_date: '2010-01-15T10:00:00Z',
          weight: 100,
          height: null,
          bmi_height: 60,
        }}
        isEdit
        onSave={onSave}
        onCancel={vi.fn()}
      />
    );

    expect(screen.getByLabelText('Height')).toHaveValue('');
    expect(
      screen.getByText(/estimated height of 60 inches/)
    ).toBeInTheDocument();
    expect(screen.getByText('19.5')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /update vitals/i }));

    await waitFor(() => expect(onSave).toHaveBeenCalled());
    expect(onSave.mock.calls[0][0]).not.toHaveProperty('height');
  });

  it('reports a mistyped height instead of changing it', async () => {
    const onSave = vi.fn().mockResolvedValue(true);
    render(<VitalsForm patientId={1} onSave={onSave} onCancel={vi.fn()} />);

    const height = screen.getByLabelText('Height');
    fireEvent.focus(height);
    fireEvent.change(height, { target: { value: '5' } });
    fireEvent.blur(height);
    expect(height).toHaveValue('5');

    fireEvent.click(screen.getByRole('button', { name: /save vitals/i }));

    expect(
      await screen.findByText(/Height must be at least 12 inches/)
    ).toBeInTheDocument();
    expect(onSave).not.toHaveBeenCalled();
  });

  it('drops the estimate when the reading moves to another day', async () => {
    render(
      <VitalsForm
        vitals={{
          id: 5,
          patient_id: 1,
          recorded_date: '2010-01-15T10:00:00Z',
          weight: 100,
          height: null,
          bmi_height: 60,
        }}
        isEdit
        onSave={vi.fn()}
        onCancel={vi.fn()}
      />
    );
    expect(screen.getByText('19.5')).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText(/Measurement Date/), {
      target: { value: '2008-03-01 10:00' },
    });

    expect(screen.queryByText('19.5')).not.toBeInTheDocument();
    expect(screen.queryByText(/estimated height/)).not.toBeInTheDocument();
  });

  // 5'10" typed as 5.10 used to be saved as the 12 inch minimum
  it.each([
    ['imperial', '5.10', /at least 12 inches/],
    ['imperial', '6.0', /at least 12 inches/],
    ['metric', '1.80', /at least 30.5 cm/],
    ['metric', '1750.0', /cannot exceed 274 cm/],
  ])('refuses height in %s units: %s', async (unitSystem, typed, message) => {
    preferences.unitSystem = unitSystem;
    const onSave = vi.fn().mockResolvedValue(true);
    render(<VitalsForm patientId={1} onSave={onSave} onCancel={vi.fn()} />);

    const height = screen.getByLabelText('Height');
    fireEvent.focus(height);
    fireEvent.change(height, { target: { value: typed } });
    fireEvent.blur(height);
    fireEvent.click(screen.getByRole('button', { name: /save vitals/i }));

    expect(await screen.findByText(message)).toBeInTheDocument();
    expect(onSave).not.toHaveBeenCalled();
  });

  it('refuses an unreadable height instead of ignoring it', async () => {
    const onSave = vi.fn().mockResolvedValue(true);
    render(<VitalsForm patientId={1} onSave={onSave} onCancel={vi.fn()} />);

    fireEvent.change(screen.getByLabelText('Height'), {
      target: { value: '-' },
    });
    fireEvent.click(screen.getByRole('button', { name: /save vitals/i }));

    await waitFor(() => expect(screen.getByLabelText('Height')).toBeInvalid());
    expect(onSave).not.toHaveBeenCalled();
  });

  it('still saves other edits when an old height is out of range', async () => {
    const onSave = vi.fn().mockResolvedValue(true);
    render(
      <VitalsForm
        vitals={{
          id: 5,
          patient_id: 1,
          recorded_date: '2010-01-15T10:00:00Z',
          height: 5,
          bmi_height: 5,
        }}
        isEdit
        onSave={onSave}
        onCancel={vi.fn()}
      />
    );

    fireEvent.click(screen.getByRole('button', { name: /update vitals/i }));

    await waitFor(() => expect(onSave).toHaveBeenCalled());
    expect(onSave.mock.calls[0][0]).not.toHaveProperty('height');
  });
});
