import { vi, describe, it, expect } from 'vitest';
import type { FormEvent } from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MantineProvider } from '@mantine/core';
import '@testing-library/jest-dom';
import ImagingStudyFormWrapper from '../ImagingStudyFormWrapper';
import { makeStudy } from './fixtures';
import type { ImagingStudyFormData } from '../../../../types/imaging';

vi.mock('../../../../services/logger', () => ({
  default: { error: vi.fn(), info: vi.fn(), warn: vi.fn(), debug: vi.fn() },
}));
vi.mock('../../practitioners/PractitionerSelectWithCreate', () => ({
  default: ({
    label,
    value,
    onChange,
  }: {
    label: string;
    value: string | null;
    onChange: (_value: string | null) => void;
  }) => (
    <label>
      {label}
      <input value={value ?? ''} onChange={e => onChange(e.target.value)} />
    </label>
  ),
}));

const formData: ImagingStudyFormData = {
  title: '',
  notes: 'Old note',
  report_text: '',
  procedure_id: '7',
  encounter_id: '',
  practitioner_id: '',
  tags: [],
};

const renderForm = (props = {}) => {
  const handlers = {
    onClose: vi.fn(),
    onFieldChange: vi.fn(),
    onSubmit: vi.fn((event: FormEvent) => {
      event.preventDefault();
      return Promise.resolve();
    }),
  };
  render(
    <MantineProvider>
      <ImagingStudyFormWrapper
        isOpen
        study={makeStudy()}
        formData={formData}
        procedureOptions={[{ value: '7', label: 'Knee arthroscopy' }]}
        encounterOptions={[{ value: '9', label: 'Ortho follow-up' }]}
        {...handlers}
        {...props}
      />
    </MantineProvider>
  );
  return handlers;
};

describe('ImagingStudyFormWrapper', () => {
  it('renders nothing when closed', () => {
    renderForm({ isOpen: false });

    expect(screen.queryByText('Edit Imaging Study')).not.toBeInTheDocument();
  });

  it('names the study and says its file details are read-only', () => {
    renderForm();

    expect(screen.getByText('CT Chest with contrast')).toBeInTheDocument();
    expect(
      screen.getByText(
        "The other study details come from the imported files and can't be edited."
      )
    ).toBeInTheDocument();
  });

  it('shows the current link and reports a newly picked one', async () => {
    const { onFieldChange } = renderForm();

    expect(screen.getByDisplayValue('Knee arthroscopy')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('textbox', { name: 'Visit' }));
    await userEvent.click(await screen.findByText('Ortho follow-up'));

    expect(onFieldChange).toHaveBeenCalledWith('encounter_id', '9');
  });

  it('disables the procedure and visit pickers while they load', () => {
    renderForm({ linksLoading: true });

    expect(screen.getByRole('textbox', { name: 'Procedure' })).toBeDisabled();
    expect(screen.getByRole('textbox', { name: 'Visit' })).toBeDisabled();
    expect(
      screen.getByRole('textbox', { name: 'Practitioner' })
    ).not.toBeDisabled();
  });

  it('reports a practitioner picked in the shared picker', () => {
    const { onFieldChange } = renderForm();

    fireEvent.change(screen.getByRole('textbox', { name: 'Practitioner' }), {
      target: { value: '5' },
    });

    expect(onFieldChange).toHaveBeenCalledWith('practitioner_id', '5');
  });

  it('says when the procedures and visits could not be loaded', () => {
    renderForm({ linksFailed: true });

    expect(
      screen.getByText(
        'Your procedures and visits could not be loaded. Close and reopen the study to try again.'
      )
    ).toBeInTheDocument();
  });

  it('offers a name, hinting at the name from the files, and reports it as typed', async () => {
    const { onFieldChange } = renderForm();
    const name = screen.getByRole('textbox', { name: 'Name' });

    expect(name).toHaveAttribute('placeholder', 'CT Chest with contrast');
    await userEvent.type(name, 'B');

    expect(onFieldChange).toHaveBeenCalledWith('title', 'B');
  });

  it('reports notes as they are typed', async () => {
    const { onFieldChange } = renderForm();

    await userEvent.click(screen.getByRole('tab', { name: 'Notes' }));
    await userEvent.type(screen.getByRole('textbox', { name: 'Notes' }), '!');

    expect(onFieldChange).toHaveBeenCalledWith('notes', 'Old note!');
  });

  it('submits through onSubmit', async () => {
    const { onSubmit } = renderForm();

    await userEvent.click(screen.getByRole('button', { name: 'Update Study' }));

    await waitFor(() => expect(onSubmit).toHaveBeenCalled());
  });
});
