import { beforeEach, vi, describe, it, expect } from 'vitest';
import type { FormEvent } from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MantineProvider, Modal } from '@mantine/core';
import '@testing-library/jest-dom';
import ImagingStudyFormWrapper from '../ImagingStudyFormWrapper';
import { makeStudy } from './fixtures';
import type { ImagingStudyFormData } from '../../../../types/imaging';
import { rememberEditTab } from '../../../../utils/editTabHandoff';

const api = vi.hoisted(() => ({
  getRecordEncounterLinks: vi.fn(),
  getImagingStudyLinks: vi.fn(),
}));

vi.mock('../../../../services/api', () => ({ apiService: api }));
vi.mock('../../../../services/logger', () => ({
  default: { error: vi.fn(), info: vi.fn(), warn: vi.fn(), debug: vi.fn() },
}));
vi.mock('../../../shared/RecordLinkCard', () => ({
  default: (props: Record<string, unknown>) => (
    <div data-testid="link-card">{JSON.stringify(props)}</div>
  ),
}));
vi.mock('../../../shared/RecordVisitsTab', () => ({
  default: (props: Record<string, unknown>) => (
    <div data-testid="visits-card">{JSON.stringify(props)}</div>
  ),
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
        patientId={1}
        {...handlers}
        {...props}
      />
    </MantineProvider>
  );
  return handlers;
};

const cardProps = (testId: string) =>
  JSON.parse(screen.getByTestId(testId).textContent ?? '{}');

beforeEach(() => {
  api.getRecordEncounterLinks.mockReset().mockResolvedValue([{ id: 1 }]);
  api.getImagingStudyLinks
    .mockReset()
    .mockImplementation((_id: number, linkType: string) =>
      Promise.resolve(linkType === 'procedures' ? [{ id: 1 }, { id: 2 }] : [])
    );
});

describe('ImagingStudyFormWrapper', () => {
  it('keeps its submit from reaching the form it was opened from', async () => {
    const onOuterSubmit = vi.fn((event: FormEvent) => event.preventDefault());
    const onSubmit = vi.fn((event: FormEvent) => {
      event.preventDefault();
      return Promise.resolve();
    });
    render(
      <MantineProvider>
        <form onSubmit={onOuterSubmit}>
          <ImagingStudyFormWrapper
            isOpen
            study={makeStudy()}
            formData={formData}
            patientId={1}
            onClose={vi.fn()}
            onFieldChange={vi.fn()}
            onSubmit={onSubmit}
          />
        </form>
      </MantineProvider>
    );

    await userEvent.click(
      await screen.findByRole('button', { name: 'Update Study' })
    );

    await waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(1));
    expect(onOuterSubmit).not.toHaveBeenCalled();
  });

  it('closes on Escape without closing the dialog it was opened from', async () => {
    const onClose = vi.fn();
    const onCloseParent = vi.fn();
    render(
      <MantineProvider>
        <Modal opened onClose={onCloseParent} title="parent" zIndex={2000}>
          <ImagingStudyFormWrapper
            isOpen
            study={makeStudy()}
            formData={formData}
            patientId={1}
            onClose={onClose}
            onFieldChange={vi.fn()}
            onSubmit={vi.fn()}
          />
        </Modal>
      </MantineProvider>
    );
    await userEvent.click(await screen.findByRole('textbox', { name: /Name/ }));

    await userEvent.keyboard('{Escape}');

    expect(onClose).toHaveBeenCalledTimes(1);
    expect(onCloseParent).not.toHaveBeenCalled();
  });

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

  it("shows the study's linked types as tabs with their counts, and offers the rest under Link", async () => {
    renderForm();

    expect(
      await screen.findByRole('tab', {
        name: 'shared:categories.procedures (2)',
      })
    ).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: 'Visits (1)' })).toBeInTheDocument();
    expect(
      screen.queryByRole('tab', { name: /shared:categories\.conditions/ })
    ).toBeNull();
    await userEvent.click(
      screen.getByRole('button', { name: 'common:buttons.link' })
    );
    expect(
      await screen.findByRole('menuitem', {
        name: 'shared:categories.conditions',
        hidden: true,
      })
    ).toBeInTheDocument();
    expect(api.getRecordEncounterLinks).toHaveBeenCalledWith(
      'imaging-studies',
      4,
      expect.anything()
    );
  });

  it("opens the shared card for the study's procedures, offering its patient's records", async () => {
    renderForm();

    await userEvent.click(
      await screen.findByRole('tab', { name: /shared:categories\.procedures/ })
    );

    expect(cardProps('link-card')).toMatchObject({
      kind: 'procedures',
      recordPath: 'imaging-studies',
      recordId: 4,
      patientId: 1,
    });
  });

  it('opens on the tab the View dialog had open', async () => {
    rememberEditTab('imagingStudies', 'conditions');

    renderForm();

    expect(
      await screen.findByRole('tab', { name: /shared:categories\.conditions/ })
    ).toHaveAttribute('aria-selected', 'true');
  });

  it('opens on Details when the View dialog was on its overview', () => {
    rememberEditTab('imagingStudies', 'overview');

    renderForm();

    expect(screen.getByRole('tab', { name: 'Details' })).toHaveAttribute(
      'aria-selected',
      'true'
    );
  });

  it("opens the shared visits card for the study's visits", async () => {
    renderForm();

    await userEvent.click(await screen.findByRole('tab', { name: /Visits/ }));

    expect(cardProps('visits-card')).toMatchObject({
      recordType: 'imaging-studies',
      recordId: 4,
      patientId: 1,
    });
  });

  it('reports a practitioner picked in the shared picker', () => {
    const { onFieldChange } = renderForm();

    fireEvent.change(screen.getByRole('textbox', { name: 'Practitioner' }), {
      target: { value: '5' },
    });

    expect(onFieldChange).toHaveBeenCalledWith('practitioner_id', '5');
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
