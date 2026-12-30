import { vi, describe, it, expect, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MantineProvider } from '@mantine/core';
import { MemoryRouter } from 'react-router-dom';
import '@testing-library/jest-dom';
import ConvertToImagingModal from '../ConvertToImagingModal';
import { deferred, makeStudy, studyResult } from './fixtures';
import type {
  ImagingImportJob,
  ImagingImportSummary,
} from '../../../../types/imaging';

const {
  importImagingAttachment,
  getImagingImportJob,
  getImagingStudy,
  deleteEntityFile,
  moveImagingStudy,
  getAccessiblePatients,
  updateImagingStudy,
  getImagingStudyLinks,
  getRecordEncounterLinks,
  showNotification,
} = vi.hoisted(() => ({
  importImagingAttachment: vi.fn(),
  getImagingImportJob: vi.fn(),
  getImagingStudy: vi.fn(),
  deleteEntityFile: vi.fn(),
  moveImagingStudy: vi.fn(),
  getAccessiblePatients: vi.fn(),
  updateImagingStudy: vi.fn(),
  getImagingStudyLinks: vi.fn(),
  getRecordEncounterLinks: vi.fn(),
  showNotification: vi.fn(),
}));

vi.mock('../../../../services/api', () => ({
  apiService: {
    importImagingAttachment,
    getImagingImportJob,
    getImagingStudy,
    deleteEntityFile,
    moveImagingStudy,
    updateImagingStudy,
    getImagingStudyLinks,
    getRecordEncounterLinks,
  },
}));
vi.mock('@mantine/notifications', () => ({
  notifications: { show: showNotification },
}));
vi.mock('../../../shared/RecordLinkCard', () => ({
  default: () => <div data-testid="link-card" />,
}));
vi.mock('../../../shared/RecordVisitsTab', () => ({
  default: () => <div data-testid="visits-card" />,
}));
vi.mock('../../../../services/api/patientApi', () => ({
  default: { getAccessiblePatients },
}));
vi.mock('../../../../hooks/useGlobalData', () => ({
  useCurrentPatient: () => ({
    patient: { id: 1, first_name: 'Ada', last_name: 'Byron' },
  }),
  usePractitioners: () => ({ practitioners: [] }),
}));
vi.mock('../../../../services/logger', () => ({
  default: { error: vi.fn(), info: vi.fn(), warn: vi.fn(), debug: vi.fn() },
}));

const finished = (
  summary: Partial<ImagingImportSummary> = {}
): ImagingImportJob => ({
  job_id: 'job-1',
  status: 'completed',
  patient_id: 1,
  total_files: 1,
  processed_files: 1,
  error: null,
  summary: {
    studies: [
      {
        study_id: 4,
        created: true,
        series_added: 1,
        instances_added: 12,
        patient_mismatch: false,
      },
    ],
    instances_added: 12,
    duplicates_skipped: 0,
    skipped: [],
    skipped_count: 0,
    failed_count: 0,
    ...summary,
  },
});

const attachment = { id: 31, file_name: 'cd.zip' };

const renderModal = (
  entityType = 'procedure',
  { startClosed = false } = {}
) => {
  const onFilesChanged = vi.fn();
  const onClose = vi.fn();
  const modal = (file: typeof attachment | null) => (
    <MemoryRouter>
      <MantineProvider>
        {startClosed && <button type="button">Make an imaging study</button>}
        <ConvertToImagingModal
          file={file}
          entityType={entityType}
          onClose={onClose}
          onFilesChanged={onFilesChanged}
        />
      </MantineProvider>
    </MemoryRouter>
  );
  const { rerender } = render(modal(startClosed ? null : attachment));
  const openDialog = () => rerender(modal(attachment));
  // The record form clears the file when the dialog asks to close
  const closeDialog = () => rerender(modal(null));
  return { onFilesChanged, onClose, openDialog, closeDialog };
};

const EDIT_TITLE = 'Edit Imaging Study';

const echoUpdate = (id: number, update: object) =>
  Promise.resolve(makeStudy({ id, ...update }));

/** Closes the edit dialog a new study opens, bringing the summary back. */
const closeEditor = async () => {
  await screen.findByText(EDIT_TITLE);
  await userEvent.click(screen.getByRole('button', { name: 'Cancel' }));
  await waitFor(() => expect(screen.queryByText(EDIT_TITLE)).toBeNull());
};

const convert = async ({ remove = false } = {}) => {
  if (remove) {
    await userEvent.click(
      screen.getByLabelText(
        'Remove the attachment once its images are imported'
      )
    );
  }
  await userEvent.click(screen.getByRole('button', { name: 'Import Images' }));
};

describe('ConvertToImagingModal', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    getImagingStudy.mockResolvedValue(makeStudy({ id: 4 }));
    deleteEntityFile.mockResolvedValue({ success: true });
    getImagingStudyLinks.mockResolvedValue([]);
    getRecordEncounterLinks.mockResolvedValue([]);
  });

  it.each(['visit', 'lab-result'])(
    'says the study is linked to a %s, which takes links',
    entityType => {
      renderModal(entityType);

      expect(
        screen.getByText(
          'The images in cd.zip will be added to Imaging Studies and linked to this record.'
        )
      ).toBeInTheDocument();
    }
  );

  it('does not promise a link for other records', () => {
    renderModal('medication');

    expect(
      screen.getByText('The images in cd.zip will be added to Imaging Studies.')
    ).toBeInTheDocument();
  });

  it('imports the attachment and offers its study in the viewer, keeping the file', async () => {
    importImagingAttachment.mockResolvedValue(finished());
    const { onFilesChanged } = renderModal();

    await convert();
    await closeEditor();

    expect(
      await screen.findByText('CT Chest with contrast')
    ).toBeInTheDocument();
    expect(importImagingAttachment).toHaveBeenCalledWith(
      31,
      expect.any(AbortSignal)
    );
    expect(screen.getByRole('link', { name: /Open Viewer/ })).toHaveAttribute(
      'href',
      '/imaging-studies/4/viewer'
    );
    expect(onFilesChanged).toHaveBeenCalledTimes(1);
    expect(deleteEntityFile).not.toHaveBeenCalled();
  });

  it('removes the attachment when asked, once a study holds its images', async () => {
    importImagingAttachment.mockResolvedValue(finished());
    const { onFilesChanged } = renderModal();

    await convert({ remove: true });
    await closeEditor();

    expect(
      await screen.findByText('The attachment was removed.')
    ).toBeInTheDocument();
    expect(deleteEntityFile).toHaveBeenCalledTimes(1);
    expect(deleteEntityFile).toHaveBeenCalledWith(31);
    expect(onFilesChanged).toHaveBeenCalledTimes(2);
  });

  it('keeps the attachment when nothing was imported from it', async () => {
    importImagingAttachment.mockResolvedValue(
      finished({ studies: [], instances_added: 0 })
    );
    renderModal();

    await convert({ remove: true });

    expect(
      await screen.findByText('No new images were found in this upload.')
    ).toBeInTheDocument();
    expect(deleteEntityFile).not.toHaveBeenCalled();
  });

  it('keeps the attachment when some of its images could not be imported', async () => {
    importImagingAttachment.mockResolvedValue(
      finished({
        skipped: [{ name: 'IMG/2', reason: 'encrypted' }],
        skipped_count: 1,
        failed_count: 1,
      })
    );
    renderModal();

    await convert({ remove: true });
    await closeEditor();

    expect(
      await screen.findByText(
        "Some files in the attachment couldn't be imported, so it was kept."
      )
    ).toBeInTheDocument();
    expect(deleteEntityFile).not.toHaveBeenCalled();
  });

  it('keeps the attachment when it held files that are not images', async () => {
    importImagingAttachment.mockResolvedValue(
      finished({
        skipped: [{ name: 'report.pdf', reason: 'not_dicom' }],
        skipped_count: 1,
      })
    );
    renderModal();

    await convert({ remove: true });
    await closeEditor();

    expect(
      await screen.findByText(
        "Some files in the attachment couldn't be imported, so it was kept."
      )
    ).toBeInTheDocument();
    expect(deleteEntityFile).not.toHaveBeenCalled();
  });

  it('removes the attachment when only ignored entries were skipped', async () => {
    importImagingAttachment.mockResolvedValue(
      finished({
        skipped: [{ name: 'DICOMDIR', reason: 'ignored' }],
        skipped_count: 1,
      })
    );
    renderModal();

    await convert({ remove: true });
    await closeEditor();

    expect(
      await screen.findByText('The attachment was removed.')
    ).toBeInTheDocument();
  });

  it('starts fresh for another attachment, ignoring the last removal', async () => {
    importImagingAttachment.mockResolvedValue(finished());
    let finishRemoval: (_value: unknown) => void = () => {};
    deleteEntityFile.mockReturnValue(
      new Promise(resolve => {
        finishRemoval = resolve;
      })
    );
    const { rerender } = render(
      <MemoryRouter>
        <MantineProvider>
          <ConvertToImagingModal
            file={attachment}
            entityType="procedure"
            onClose={vi.fn()}
            onFilesChanged={vi.fn()}
          />
        </MantineProvider>
      </MemoryRouter>
    );
    await convert({ remove: true });
    expect(
      await screen.findByText('Removing the attachment...')
    ).toBeInTheDocument();

    rerender(
      <MemoryRouter>
        <MantineProvider>
          <ConvertToImagingModal
            file={{ id: 32, file_name: 'other.zip' }}
            entityType="procedure"
            onClose={vi.fn()}
            onFilesChanged={vi.fn()}
          />
        </MantineProvider>
      </MemoryRouter>
    );
    expect(
      await screen.findByText(
        'The images in other.zip will be added to Imaging Studies and linked to this record.'
      )
    ).toBeInTheDocument();
    finishRemoval({ success: true });
    await waitFor(() => expect(deleteEntityFile).toHaveBeenCalledWith(31));

    await convert();
    expect(
      await screen.findByText('CT Chest with contrast')
    ).toBeInTheDocument();
    expect(screen.queryByText('The attachment was removed.')).toBeNull();
  });

  it('keeps the attachment and explains when the import fails', async () => {
    importImagingAttachment.mockResolvedValue({
      ...finished(),
      status: 'failed',
      summary: null,
      error: 'The file is neither a DICOM file nor a ZIP archive',
    });
    renderModal();

    await convert({ remove: true });

    expect(
      await screen.findByText(
        'The file is neither a DICOM file nor a ZIP archive'
      )
    ).toBeInTheDocument();
    expect(deleteEntityFile).not.toHaveBeenCalled();
  });

  it('shows the server’s reason when the import cannot start', async () => {
    importImagingAttachment.mockRejectedValue(
      Object.assign(new Error('Stored in another member’s Papra'), {
        status: 409,
      })
    );
    renderModal();

    await convert();

    expect(
      await screen.findByText('Stored in another member’s Papra')
    ).toBeInTheDocument();
  });

  it('says so when the attachment cannot be removed', async () => {
    importImagingAttachment.mockResolvedValue(finished());
    deleteEntityFile.mockRejectedValue(
      Object.assign(new Error('nope'), { status: 500 })
    );
    renderModal();

    await convert({ remove: true });
    await closeEditor();

    expect(
      await screen.findByText(
        "The images were imported, but the attachment couldn't be removed. You can delete it from the record."
      )
    ).toBeInTheDocument();
    await waitFor(() => expect(deleteEntityFile).toHaveBeenCalledTimes(1));
  });

  it('opens the edit dialog for the one study the attachment became, then shows the summary again', async () => {
    importImagingAttachment.mockResolvedValue(finished());
    getImagingStudy.mockResolvedValue(makeStudy({ id: 4, title: null }));
    updateImagingStudy.mockImplementation(echoUpdate);
    renderModal();

    await convert();
    expect(await screen.findByText(EDIT_TITLE)).toBeInTheDocument();
    await waitFor(() =>
      expect(
        screen.queryByRole('dialog', { name: 'Make an Imaging Study' })
      ).toBeNull()
    );

    await userEvent.type(
      screen.getByRole('textbox', { name: /Name/ }),
      'Knee before surgery'
    );
    await userEvent.click(screen.getByRole('button', { name: 'Update Study' }));

    await waitFor(() => expect(screen.queryByText(EDIT_TITLE)).toBeNull());
    expect(updateImagingStudy).toHaveBeenCalledWith(
      4,
      expect.objectContaining({ title: 'Knee before surgery' })
    );
    expect(await screen.findByText('Knee before surgery')).toBeInTheDocument();
    expect(screen.getByText('Make an Imaging Study')).toBeInTheDocument();
    expect(showNotification).toHaveBeenCalledWith(
      expect.objectContaining({ color: 'green' })
    );
  });

  it('keeps the edit dialog open with the reason when saving fails', async () => {
    importImagingAttachment.mockResolvedValue(finished());
    updateImagingStudy.mockRejectedValue(new Error('Network error'));
    renderModal();

    await convert();
    await screen.findByText(EDIT_TITLE);
    await userEvent.click(screen.getByRole('button', { name: 'Update Study' }));

    await waitFor(() => expect(updateImagingStudy).toHaveBeenCalled());
    expect(screen.getByText(EDIT_TITLE)).toBeInTheDocument();
  });

  it('offers Edit buttons instead when the attachment held several new studies', async () => {
    importImagingAttachment.mockResolvedValue(
      finished({
        studies: [studyResult(4), studyResult(5)],
      })
    );
    getImagingStudy.mockImplementation((id: number) =>
      Promise.resolve(makeStudy({ id }))
    );
    renderModal();

    await convert();
    const buttons = await screen.findAllByRole('button', { name: 'Edit' });
    expect(buttons).toHaveLength(2);
    expect(screen.queryByText(EDIT_TITLE)).toBeNull();

    await userEvent.click(buttons[1]);

    expect(await screen.findByText(EDIT_TITLE)).toBeInTheDocument();
    expect(getImagingStudy).toHaveBeenLastCalledWith(5);
  });

  it('says so when the study cannot be loaded for editing', async () => {
    importImagingAttachment.mockResolvedValue(finished());
    getImagingStudy.mockRejectedValue(new Error('gone'));
    renderModal();

    await convert();

    await waitFor(() =>
      expect(showNotification).toHaveBeenCalledWith(
        expect.objectContaining({
          color: 'red',
          message: 'imaging:form.loadFailed',
        })
      )
    );
    expect(screen.queryByText(EDIT_TITLE)).toBeNull();
    expect(screen.getByText('Import complete')).toBeInTheDocument();
  });

  it('leaves focus in the edit dialog that opens over the conversion', async () => {
    importImagingAttachment.mockResolvedValue(finished());
    const { openDialog } = renderModal('procedure', { startClosed: true });
    screen.getByRole('button', { name: 'Make an imaging study' }).focus();
    openDialog();
    await screen.findByRole('button', { name: 'Import Images' });

    await convert();
    const editDialog = await screen.findByRole('dialog', { name: EDIT_TITLE });
    await waitFor(() =>
      expect(
        screen.queryByRole('dialog', { name: 'Make an Imaging Study' })
      ).toBeNull()
    );
    // Mantine returns focus on a 10ms timer
    await new Promise(resolve => setTimeout(resolve, 20));

    expect(editDialog).toContainElement(document.activeElement as HTMLElement);
  });

  it('returns focus to where the conversion started once it closes after an edit', async () => {
    importImagingAttachment.mockResolvedValue(finished());
    const { openDialog, closeDialog, onClose } = renderModal('procedure', {
      startClosed: true,
    });
    const origin = screen.getByRole('button', {
      name: 'Make an imaging study',
    });
    origin.focus();
    openDialog();
    await screen.findByRole('button', { name: 'Import Images' });

    await convert();
    await waitFor(() =>
      expect(
        screen.queryByRole('dialog', { name: 'Make an Imaging Study' })
      ).toBeNull()
    );
    await closeEditor();
    await userEvent.click(await screen.findByRole('button', { name: 'Done' }));
    expect(onClose).toHaveBeenCalled();
    closeDialog();

    await waitFor(() => expect(origin).toHaveFocus());
  });

  it('keeps nothing of a conversion that finishes after its dialog closed', async () => {
    const job = deferred();
    importImagingAttachment.mockReturnValue(job.promise);
    const { closeDialog } = renderModal();

    await convert();
    closeDialog();
    await waitFor(() =>
      expect(screen.queryByText('Getting the file ready...')).toBeNull()
    );
    job.resolve(
      finished({ studies: [studyResult(4, { patient_mismatch: true })] })
    );

    // Lets the late result land before checking it left nothing behind
    await new Promise(resolve => setTimeout(resolve, 0));
    expect(screen.queryByText('Import complete')).toBeNull();
    expect(getAccessiblePatients).not.toHaveBeenCalled();
  });

  it('closes only the edit dialog on Escape, leaving the conversion open', async () => {
    importImagingAttachment.mockResolvedValue(finished());
    const { onClose } = renderModal();

    await convert();
    await screen.findByText(EDIT_TITLE);
    await userEvent.keyboard('{Escape}');

    await waitFor(() => expect(screen.queryByText(EDIT_TITLE)).toBeNull());
    expect(onClose).not.toHaveBeenCalled();
    expect(
      await screen.findByRole('dialog', { name: 'Make an Imaging Study' })
    ).toBeInTheDocument();
  });

  it('does not open the edit dialog once the conversion is closed', async () => {
    importImagingAttachment.mockResolvedValue(finished());
    const load = deferred();
    getImagingStudy.mockReturnValue(load.promise);
    const { onClose, closeDialog } = renderModal();

    await convert();
    await screen.findByText('Import complete');
    await userEvent.click(screen.getByRole('button', { name: 'Done' }));
    expect(onClose).toHaveBeenCalled();
    closeDialog();
    load.resolve(makeStudy({ id: 4 }));

    await waitFor(() => expect(getImagingStudy).toHaveBeenCalledTimes(2));
    await new Promise(resolve => setTimeout(resolve, 0));
    expect(screen.queryByText(EDIT_TITLE)).toBeNull();
  });

  it('still shows a move made before the study was edited', async () => {
    importImagingAttachment.mockResolvedValue(
      finished({
        studies: [studyResult(4, { patient_mismatch: true })],
      })
    );
    getAccessiblePatients.mockResolvedValue({
      patients: [
        { id: 1, first_name: 'Ada', last_name: 'Byron' },
        { id: 2, first_name: 'Allegra', last_name: 'Byron' },
      ],
    });
    moveImagingStudy.mockResolvedValue(makeStudy({ id: 4 }));
    renderModal();

    await convert();
    await userEvent.click(
      await screen.findByRole('textbox', { name: 'Move to' })
    );
    await userEvent.click(await screen.findByText('Allegra Byron'));
    await userEvent.click(screen.getByRole('button', { name: 'Move' }));
    await screen.findByText('Moved to Allegra Byron.');

    await userEvent.click(screen.getByRole('button', { name: 'Edit' }));
    await screen.findByText(EDIT_TITLE);
    await waitFor(() =>
      expect(
        screen.queryByRole('dialog', { name: 'Make an Imaging Study' })
      ).toBeNull()
    );
    await closeEditor();

    expect(
      await screen.findByRole('dialog', { name: 'Make an Imaging Study' })
    ).toBeInTheDocument();
    expect(screen.getByText('Moved to Allegra Byron.')).toBeInTheDocument();
    expect(screen.queryByRole('textbox', { name: 'Move to' })).toBeNull();
  });

  it('keeps a name saved while the summary was still loading its studies', async () => {
    importImagingAttachment.mockResolvedValue(finished());
    const summaryLoad = deferred();
    getImagingStudy
      .mockReturnValueOnce(summaryLoad.promise)
      .mockResolvedValue(makeStudy({ id: 4, title: null }));
    updateImagingStudy.mockImplementation(echoUpdate);
    renderModal();

    await convert();
    await screen.findByText(EDIT_TITLE);
    await userEvent.type(
      screen.getByRole('textbox', { name: /Name/ }),
      'Knee before surgery'
    );
    await userEvent.click(screen.getByRole('button', { name: 'Update Study' }));
    await waitFor(() => expect(screen.queryByText(EDIT_TITLE)).toBeNull());
    summaryLoad.resolve(makeStudy({ id: 4, title: null }));

    // Lets the stale load land before checking it changed nothing
    await new Promise(resolve => setTimeout(resolve, 0));
    expect(screen.getByText('Knee before surgery')).toBeInTheDocument();
  });
});
