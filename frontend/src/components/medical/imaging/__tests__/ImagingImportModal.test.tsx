import { vi, describe, it, expect, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MantineProvider } from '@mantine/core';
import '@testing-library/jest-dom';
import ImagingImportModal from '../ImagingImportModal';
import { IMAGING_MAX_UPLOAD_BYTES } from '../../../../constants/imagingConstants';
import { makeStudy, studyResult } from './fixtures';
import type {
  ImagingImportJob,
  ImagingImportSummary,
  ImagingStudy,
} from '../../../../types/imaging';

const {
  importImagingFile,
  getImagingImportJob,
  moveImagingStudy,
  getAccessiblePatients,
  showNotification,
} = vi.hoisted(() => ({
  importImagingFile: vi.fn(),
  getImagingImportJob: vi.fn(),
  moveImagingStudy: vi.fn(),
  getAccessiblePatients: vi.fn(),
  showNotification: vi.fn(),
}));

vi.mock('../../../../services/api', () => ({
  apiService: { importImagingFile, getImagingImportJob, moveImagingStudy },
}));
vi.mock('../../../../services/api/patientApi', () => ({
  default: { getAccessiblePatients },
}));
vi.mock('@mantine/notifications', () => ({
  notifications: { show: showNotification },
}));
vi.mock('../../../../services/logger', () => ({
  default: { error: vi.fn(), info: vi.fn(), warn: vi.fn(), debug: vi.fn() },
}));

const completed = (
  summary: Partial<ImagingImportSummary> = {}
): ImagingImportJob => ({
  job_id: 'job-1',
  status: 'completed',
  patient_id: 1,
  total_files: 3,
  processed_files: 3,
  error: null,
  summary: {
    studies: [
      {
        study_id: 4,
        created: true,
        series_added: 2,
        instances_added: 120,
        patient_mismatch: false,
      },
    ],
    instances_added: 120,
    duplicates_skipped: 0,
    skipped: [],
    skipped_count: 0,
    failed_count: 0,
    ...summary,
  },
});

const zip = new File(['dicom'], 'scan.zip', { type: 'application/zip' });

interface ModalProps {
  isOpen: boolean;
  patientId: number | undefined;
  patientName: string;
  studies: ImagingStudy[];
  loadingStudyId: number | null;
}

const renderModal = () => {
  const onImported = vi.fn();
  const onClose = vi.fn();
  const onEditStudy = vi.fn();
  let props: ModalProps = {
    isOpen: true,
    patientId: 1,
    patientName: 'Ada Byron',
    studies: [makeStudy({ id: 4 })],
    loadingStudyId: null,
  };
  const modal = () => (
    <MantineProvider>
      <ImagingImportModal
        {...props}
        onClose={onClose}
        onImported={onImported}
        onEditStudy={onEditStudy}
      />
    </MantineProvider>
  );
  const { rerender } = render(modal());
  const update = (changes: Partial<ModalProps>) => {
    props = { ...props, ...changes };
    rerender(modal());
  };
  const close = async () => {
    update({ isOpen: false });
    await waitFor(() =>
      expect(screen.queryByText('Import Imaging Files')).toBeNull()
    );
  };
  const reopen = async () => {
    await close();
    update({ isOpen: true });
  };
  return { onImported, onClose, onEditStudy, update, close, reopen };
};

const mismatched = (overrides = {}) =>
  completed({
    studies: [
      {
        study_id: 4,
        created: true,
        series_added: 1,
        instances_added: 10,
        patient_mismatch: true,
      },
    ],
    ...overrides,
  });

const chooseFile = async (file: File = zip) => {
  const input = document.querySelector(
    'input[type="file"]'
  ) as HTMLInputElement;
  await userEvent.upload(input, file);
};

const DROP_PROMPT = 'Drop a .zip or .dcm file here, or click to choose one';

/** Upload reaches half of 1 KB and never finishes. */
const stallMidUpload = () =>
  importImagingFile.mockImplementation(
    (
      _file,
      _patient,
      { onProgress }: { onProgress: (..._a: number[]) => void }
    ) => {
      onProgress(512, 1024);
      return new Promise(() => {});
    }
  );

/** Holds the upload open; call the result to finish it with a job. */
const holdImport = () => {
  let finish: (_job: ImagingImportJob) => void = () => {};
  importImagingFile.mockReturnValue(
    new Promise(resolve => {
      finish = resolve;
    })
  );
  return (job: ImagingImportJob) => finish(job);
};

describe('ImagingImportModal', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    getAccessiblePatients.mockResolvedValue({
      patients: [
        { id: 1, first_name: 'Ada', last_name: 'Byron' },
        { id: 2, first_name: 'Allegra', last_name: 'Byron' },
      ],
    });
  });

  it('imports a chosen file into the current patient and summarizes it', async () => {
    importImagingFile.mockResolvedValue(completed());
    const { onImported } = renderModal();

    expect(screen.getByText(DROP_PROMPT)).toBeInTheDocument();
    await chooseFile();

    expect(await screen.findByText('Import complete')).toBeInTheDocument();
    expect(importImagingFile).toHaveBeenCalledWith(zip, 1, expect.anything());
    expect(screen.getByText('New images: 120')).toBeInTheDocument();
    expect(screen.getByText('CT Chest with contrast')).toBeInTheDocument();
    expect(screen.getByText('New study')).toBeInTheDocument();
    expect(onImported).toHaveBeenCalledTimes(1);
    expect(getAccessiblePatients).not.toHaveBeenCalled();
  });

  it('starts fresh when reopened after an import finished', async () => {
    importImagingFile.mockResolvedValue(completed());
    const { reopen } = renderModal();
    await chooseFile();
    await screen.findByText('Import complete');

    await reopen();

    expect(await screen.findByText(DROP_PROMPT)).toBeInTheDocument();
    expect(screen.queryByText('Import complete')).toBeNull();
  });

  it('still shows a running import when reopened', async () => {
    stallMidUpload();
    const { reopen } = renderModal();
    await chooseFile();
    await screen.findByText('Uploading 512 Bytes of 1 KB');

    await reopen();

    expect(
      await screen.findByText('Uploading 512 Bytes of 1 KB')
    ).toBeInTheDocument();
  });

  it('shows upload progress with a way to cancel', async () => {
    stallMidUpload();
    renderModal();

    await chooseFile();

    expect(
      await screen.findByText('Uploading 512 Bytes of 1 KB')
    ).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    expect(screen.getByText(DROP_PROMPT)).toBeInTheDocument();
  });

  it('offers to move a study whose patient does not match', async () => {
    importImagingFile.mockResolvedValue(mismatched());
    moveImagingStudy.mockResolvedValue(makeStudy({ id: 4 }));
    const { onImported } = renderModal();

    await chooseFile();
    await screen.findByText(/doesn't match Ada Byron/);
    await userEvent.click(screen.getByRole('textbox', { name: 'Move to' }));
    await userEvent.click(await screen.findByText('Allegra Byron'));
    expect(screen.queryByRole('option', { name: 'Ada Byron' })).toBeNull();
    await userEvent.click(screen.getByRole('button', { name: 'Move' }));

    await waitFor(() => expect(moveImagingStudy).toHaveBeenCalledWith(4, 2));
    expect(
      await screen.findByText('Moved to Allegra Byron.')
    ).toBeInTheDocument();
    expect(onImported).toHaveBeenCalledTimes(2);
  });

  it('says when the other family members cannot be loaded', async () => {
    getAccessiblePatients.mockRejectedValue(new Error('down'));
    importImagingFile.mockResolvedValue(
      completed({
        studies: [
          {
            study_id: 4,
            created: false,
            series_added: 0,
            instances_added: 3,
            patient_mismatch: true,
          },
        ],
      })
    );
    renderModal();

    await chooseFile();

    expect(
      await screen.findByText(
        'Your other family members could not be loaded, so the study cannot be moved from here.'
      )
    ).toBeInTheDocument();
    expect(screen.getByText('Added to existing study')).toBeInTheDocument();
  });

  it('lists skipped files and counts the ones left out of the list', async () => {
    importImagingFile.mockResolvedValue(
      completed({
        studies: [],
        instances_added: 0,
        duplicates_skipped: 5,
        skipped: [{ name: 'notes.txt', reason: 'not_dicom' }],
        skipped_count: 3,
        failed_count: 0,
      })
    );
    renderModal();

    await chooseFile();

    expect(await screen.findByText(/notes\.txt/)).toBeInTheDocument();
    expect(
      screen.getByText('Already imported, skipped: 5')
    ).toBeInTheDocument();
    expect(screen.getByText('Files skipped: 3')).toBeInTheDocument();
    expect(screen.getByText('Not listed: 2')).toBeInTheDocument();
    expect(
      screen.getByText('No new images were found in this upload.')
    ).toBeInTheDocument();
  });

  it('refuses a file over the upload limit before sending it', async () => {
    renderModal();
    const huge = new File(['x'], 'huge.zip', { type: 'application/zip' });
    Object.defineProperty(huge, 'size', {
      value: IMAGING_MAX_UPLOAD_BYTES + 1,
    });

    await chooseFile(huge);

    expect(
      await screen.findByText(/The import limit is 2 GB\./)
    ).toBeInTheDocument();
    expect(importImagingFile).not.toHaveBeenCalled();
  });

  it('explains an upload that could not reach the server', async () => {
    importImagingFile.mockRejectedValue(
      Object.assign(new Error('Network error during upload'), { status: 0 })
    );
    renderModal();

    await chooseFile();

    expect(
      await screen.findByText(
        'The upload could not reach the server. Check your connection and try again.'
      )
    ).toBeInTheDocument();
  });

  it('keeps a moved study named in the summary', async () => {
    importImagingFile.mockResolvedValue(mismatched());
    moveImagingStudy.mockResolvedValue(makeStudy({ id: 4 }));
    const { update } = renderModal();

    await chooseFile();
    await screen.findByText(/doesn't match Ada Byron/);
    update({ studies: [] });

    expect(screen.getByText('CT Chest with contrast')).toBeInTheDocument();
  });

  it('names and leaves out the patient the import was for, even after a switch', async () => {
    const finish = holdImport();
    const { update } = renderModal();

    await chooseFile();
    update({ patientId: 2, patientName: 'Allegra Byron', studies: [] });
    finish(mismatched());

    expect(
      await screen.findByText(/doesn't match Ada Byron/)
    ).toBeInTheDocument();
    await userEvent.click(
      await screen.findByRole('textbox', { name: 'Move to' })
    );
    expect(await screen.findByText('Allegra Byron')).toBeInTheDocument();
    expect(screen.queryByText('Ada Byron')).toBeNull();
  });

  it('leaves out the patient the server imported into when none was chosen', async () => {
    importImagingFile.mockResolvedValue(mismatched());
    const { update } = renderModal();
    update({ patientId: undefined });

    await chooseFile();
    await userEvent.click(
      await screen.findByRole('textbox', { name: 'Move to' })
    );

    expect(await screen.findByText('Allegra Byron')).toBeInTheDocument();
    expect(screen.queryByText('Ada Byron')).toBeNull();
  });

  it('clears an earlier family-member load error on the next import', async () => {
    getAccessiblePatients.mockRejectedValueOnce(new Error('down'));
    importImagingFile.mockResolvedValue(mismatched());
    renderModal();

    await chooseFile();
    await screen.findByText(/could not be loaded/);
    await userEvent.click(
      screen.getByRole('button', { name: 'Import Another File' })
    );
    await chooseFile();

    expect(
      await screen.findByRole('textbox', { name: 'Move to' })
    ).toBeInTheDocument();
    expect(screen.queryByText(/could not be loaded/)).toBeNull();
  });

  it('says so when a move fails', async () => {
    importImagingFile.mockResolvedValue(mismatched());
    moveImagingStudy.mockRejectedValue(
      Object.assign(new Error('The study already belongs to this patient'), {
        status: 400,
      })
    );
    renderModal();

    await chooseFile();
    await userEvent.click(
      await screen.findByRole('textbox', { name: 'Move to' })
    );
    await userEvent.click(await screen.findByText('Allegra Byron'));
    await userEvent.click(screen.getByRole('button', { name: 'Move' }));

    expect(
      await screen.findByText(
        'The study could not be moved. Try again in a moment.'
      )
    ).toBeInTheDocument();
  });

  it('notifies when an import finishes while the window is closed', async () => {
    const finish = holdImport();
    const { close } = renderModal();

    await chooseFile();
    await close();
    finish(completed());

    await waitFor(() =>
      expect(showNotification).toHaveBeenCalledWith(
        expect.objectContaining({ color: 'green' })
      )
    );
  });

  it('does not notify when the window is open', async () => {
    importImagingFile.mockResolvedValue(completed());
    renderModal();

    await chooseFile();
    await screen.findByText('Import complete');

    expect(showNotification).not.toHaveBeenCalled();
  });

  it('opens the edit dialog for the one study an import created', async () => {
    importImagingFile.mockResolvedValue(completed());
    const { onEditStudy } = renderModal();

    await chooseFile();
    await screen.findByText('Import complete');

    expect(onEditStudy).toHaveBeenCalledTimes(1);
    expect(onEditStudy).toHaveBeenCalledWith(4);
    await userEvent.click(screen.getByRole('button', { name: 'Edit' }));
    expect(onEditStudy).toHaveBeenCalledTimes(2);
  });

  it('offers an Edit button per study instead when an import created several', async () => {
    importImagingFile.mockResolvedValue(
      completed({ studies: [studyResult(4), studyResult(5)] })
    );
    const { onEditStudy } = renderModal();

    await chooseFile();
    await screen.findByText('Import complete');

    expect(screen.getAllByRole('button', { name: 'Edit' })).toHaveLength(2);
    expect(onEditStudy).not.toHaveBeenCalled();
  });

  it('opens nothing for images added to a study the patient already had', async () => {
    importImagingFile.mockResolvedValue(
      completed({ studies: [studyResult(4, { created: false })] })
    );
    const { onEditStudy } = renderModal();

    await chooseFile();
    await screen.findByText('Import complete');

    expect(screen.queryByRole('button', { name: 'Edit' })).toBeNull();
    expect(onEditStudy).not.toHaveBeenCalled();
  });

  it('leaves a study that may belong to someone else to the move choice first', async () => {
    importImagingFile.mockResolvedValue(mismatched());
    const { onEditStudy } = renderModal();

    await chooseFile();
    await screen.findByRole('button', { name: 'Move' });

    expect(onEditStudy).not.toHaveBeenCalled();
    expect(screen.getByRole('button', { name: 'Edit' })).toBeInTheDocument();
  });

  it('opens nothing for an import that finished while the window was closed', async () => {
    const finish = holdImport();
    const { close, update, onEditStudy } = renderModal();

    await chooseFile();
    await close();
    finish(completed());
    await waitFor(() => expect(showNotification).toHaveBeenCalled());
    update({ isOpen: true });

    expect(await screen.findByText('Import complete')).toBeInTheDocument();
    expect(onEditStudy).not.toHaveBeenCalled();
  });

  it('shows the new name of a study renamed from the summary', async () => {
    importImagingFile.mockResolvedValue(completed());
    const { update } = renderModal();
    await chooseFile();
    await screen.findByText('CT Chest with contrast');

    update({ studies: [makeStudy({ id: 4, title: 'Knee before surgery' })] });

    expect(await screen.findByText('Knee before surgery')).toBeInTheDocument();
  });

  it('keeps the new name of a renamed study once it leaves the list', async () => {
    importImagingFile.mockResolvedValue(completed());
    const { update } = renderModal();
    await chooseFile();
    await screen.findByText('CT Chest with contrast');

    update({ studies: [makeStudy({ id: 4, title: 'Knee before surgery' })] });
    await screen.findByText('Knee before surgery');
    update({ studies: [] });

    expect(screen.getByText('Knee before surgery')).toBeInTheDocument();
  });

  it('shows a failed import and lets the user try again', async () => {
    importImagingFile.mockRejectedValue(
      new Error('Upload a .dcm file or a .zip archive')
    );
    renderModal();

    await chooseFile();

    expect(
      await screen.findByText('Upload a .dcm file or a .zip archive')
    ).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Try Again' }));
    expect(screen.getByText(DROP_PROMPT)).toBeInTheDocument();
  });
});
