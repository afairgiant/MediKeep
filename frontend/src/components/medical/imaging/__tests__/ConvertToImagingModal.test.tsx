import { vi, describe, it, expect, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MantineProvider } from '@mantine/core';
import { MemoryRouter } from 'react-router-dom';
import '@testing-library/jest-dom';
import ConvertToImagingModal from '../ConvertToImagingModal';
import { makeStudy } from './fixtures';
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
} = vi.hoisted(() => ({
  importImagingAttachment: vi.fn(),
  getImagingImportJob: vi.fn(),
  getImagingStudy: vi.fn(),
  deleteEntityFile: vi.fn(),
  moveImagingStudy: vi.fn(),
  getAccessiblePatients: vi.fn(),
}));

vi.mock('../../../../services/api', () => ({
  apiService: {
    importImagingAttachment,
    getImagingImportJob,
    getImagingStudy,
    deleteEntityFile,
    moveImagingStudy,
  },
}));
vi.mock('../../../../services/api/patientApi', () => ({
  default: { getAccessiblePatients },
}));
vi.mock('../../../../hooks/useGlobalData', () => ({
  useCurrentPatient: () => ({
    patient: { id: 1, first_name: 'Ada', last_name: 'Byron' },
  }),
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

const renderModal = (entityType = 'procedure') => {
  const onFilesChanged = vi.fn();
  const onClose = vi.fn();
  render(
    <MemoryRouter>
      <MantineProvider>
        <ConvertToImagingModal
          file={attachment}
          entityType={entityType}
          onClose={onClose}
          onFilesChanged={onFilesChanged}
        />
      </MantineProvider>
    </MemoryRouter>
  );
  return { onFilesChanged, onClose };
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
  });

  it('says the study is linked to records that take links', () => {
    renderModal('visit');

    expect(
      screen.getByText(
        'The images in cd.zip will be added to Imaging Studies and linked to this record.'
      )
    ).toBeInTheDocument();
  });

  it('does not promise a link for other records', () => {
    renderModal('lab-result');

    expect(
      screen.getByText('The images in cd.zip will be added to Imaging Studies.')
    ).toBeInTheDocument();
  });

  it('imports the attachment and offers its study in the viewer, keeping the file', async () => {
    importImagingAttachment.mockResolvedValue(finished());
    const { onFilesChanged } = renderModal();

    await convert();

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

    expect(
      await screen.findByText(
        "The images were imported, but the attachment couldn't be removed. You can delete it from the record."
      )
    ).toBeInTheDocument();
    await waitFor(() => expect(deleteEntityFile).toHaveBeenCalledTimes(1));
  });
});
