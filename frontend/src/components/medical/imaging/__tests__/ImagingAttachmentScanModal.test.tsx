import { vi, describe, it, expect, beforeEach } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MantineProvider } from '@mantine/core';
import { MemoryRouter } from 'react-router-dom';
import '@testing-library/jest-dom';
import ImagingAttachmentScanModal from '../ImagingAttachmentScanModal';
import { deferred, makeStudy, studyResult } from './fixtures';
import type {
  ImagingAttachmentCandidate,
  ImagingImportJob,
  ImagingImportSummary,
} from '../../../../types/imaging';

const {
  getImagingAttachmentCandidates,
  startImagingAttachmentRun,
  importImagingAttachment,
  getImagingImportJob,
  deleteEntityFile,
  getAccessiblePatients,
  showNotification,
} = vi.hoisted(() => ({
  getImagingAttachmentCandidates: vi.fn(),
  startImagingAttachmentRun: vi.fn(),
  importImagingAttachment: vi.fn(),
  getImagingImportJob: vi.fn(),
  deleteEntityFile: vi.fn(),
  getAccessiblePatients: vi.fn(),
  showNotification: vi.fn(),
}));

vi.mock('../../../../services/api', () => ({
  apiService: {
    getImagingAttachmentCandidates,
    startImagingAttachmentRun,
    importImagingAttachment,
    getImagingImportJob,
    deleteEntityFile,
  },
}));
vi.mock('@mantine/notifications', () => ({
  notifications: { show: showNotification },
}));
vi.mock('../../../../services/api/patientApi', () => ({
  default: { getAccessiblePatients },
}));
vi.mock('../../../../hooks/useDateFormat', () => ({
  useDateFormat: () => ({ formatLongDate: (date: string) => `on ${date}` }),
}));
vi.mock('../../../../services/logger', () => ({
  default: { error: vi.fn(), info: vi.fn(), warn: vi.fn(), debug: vi.fn() },
}));

const candidate = (
  fileId: number,
  overrides: Partial<ImagingAttachmentCandidate> = {}
): ImagingAttachmentCandidate => ({
  file_id: fileId,
  file_name: `scan-${fileId}.zip`,
  file_size: 2048,
  uploaded_at: '2026-12-01T09:00:00',
  entity_type: 'procedure',
  record_type: 'procedures',
  record_id: 9,
  record_name: 'Knee MRI',
  record_date: '2026-11-28',
  imported: false,
  ...overrides,
});

const finished = (
  studyId: number,
  summary: Partial<ImagingImportSummary> = {}
): ImagingImportJob => ({
  job_id: `job-${studyId}`,
  status: 'completed',
  patient_id: 1,
  total_files: 1,
  processed_files: 1,
  error: null,
  summary: {
    studies: [studyResult(studyId)],
    instances_added: 10,
    duplicates_skipped: 0,
    skipped: [],
    skipped_count: 0,
    failed_count: 0,
    ...summary,
  },
});

const renderModal = (props = {}) => {
  const handlers = {
    onClose: vi.fn(),
    onImported: vi.fn(),
    onEditStudy: vi.fn(),
  };
  const modal = (isOpen: boolean, later = {}) => (
    <MemoryRouter>
      <MantineProvider>
        <ImagingAttachmentScanModal
          isOpen={isOpen}
          patientId={1}
          patientName="Ada Byron"
          studies={[makeStudy({ id: 4, title: 'Knee scan' })]}
          loadingStudyId={null}
          {...handlers}
          {...props}
          {...later}
        />
      </MantineProvider>
    </MemoryRouter>
  );
  const view = render(modal(true));
  return {
    ...handlers,
    setOpen: (isOpen: boolean) => view.rerender(modal(isOpen)),
    setProps: (later: object) => view.rerender(modal(true, later)),
  };
};

const importButton = (count: number) =>
  screen.findByRole('button', { name: `Import Selected (${count})` });

beforeEach(() => {
  vi.clearAllMocks();
  getImagingAttachmentCandidates.mockResolvedValue([
    candidate(1),
    candidate(2, {
      entity_type: 'lab-result',
      record_type: 'lab_results',
      record_name: '',
      record_date: null,
    }),
  ]);
  startImagingAttachmentRun.mockResolvedValue({ run_id: 'run-1' });
  importImagingAttachment.mockImplementation((fileId: number) =>
    Promise.resolve(finished(fileId + 3))
  );
  deleteEntityFile.mockResolvedValue({});
  getAccessiblePatients.mockResolvedValue({ patients: [] });
});

describe('ImagingAttachmentScanModal', () => {
  it("lists the patient's candidates with their records, choosing all not yet imported", async () => {
    getImagingAttachmentCandidates.mockResolvedValue([
      candidate(1),
      candidate(2, { imported: true }),
    ]);
    renderModal();

    expect(await importButton(1)).toBeEnabled();
    expect(getImagingAttachmentCandidates).toHaveBeenCalledWith(
      1,
      expect.anything()
    );
    expect(screen.getByRole('checkbox', { name: /scan-1\.zip/ })).toBeChecked();
    expect(
      screen.getByRole('checkbox', { name: /scan-2\.zip/ })
    ).not.toBeChecked();
    expect(screen.getByText('Already imported')).toBeInTheDocument();
    expect(
      screen.getAllByText(/procedures: Knee MRI · on 2026-11-28 · 2 KB/)
    ).toHaveLength(2);
  });

  it('names a record without its own name by its type alone', async () => {
    renderModal();

    expect(await screen.findByText('lab_results · 2 KB')).toBeInTheDocument();
  });

  it('selects and clears every candidate at once', async () => {
    renderModal();
    await importButton(2);

    await userEvent.click(screen.getByRole('checkbox', { name: 'Select all' }));
    expect(
      screen.getByRole('button', { name: 'Import Selected (0)' })
    ).toBeDisabled();

    await userEvent.click(screen.getByRole('checkbox', { name: 'Select all' }));
    expect(await importButton(2)).toBeEnabled();
  });

  it('imports the chosen files one after another under one run', async () => {
    const first = deferred<ImagingImportJob>();
    importImagingAttachment.mockImplementation((fileId: number) =>
      fileId === 1 ? first.promise : Promise.resolve(finished(5))
    );
    const { onImported } = renderModal();
    await userEvent.click(await importButton(2));

    await waitFor(() =>
      expect(startImagingAttachmentRun).toHaveBeenCalledWith(
        [1, 2],
        expect.anything()
      )
    );
    await waitFor(() =>
      expect(importImagingAttachment).toHaveBeenCalledTimes(1)
    );
    expect(importImagingAttachment).toHaveBeenCalledWith(
      1,
      expect.anything(),
      'run-1'
    );

    first.resolve(finished(4));

    await waitFor(() =>
      expect(importImagingAttachment).toHaveBeenLastCalledWith(
        2,
        expect.anything(),
        'run-1'
      )
    );
    await waitFor(() => expect(screen.getAllByText('Done')).toHaveLength(3));
    expect(onImported).toHaveBeenCalledTimes(2);
    expect(screen.getByText('Knee scan')).toBeInTheDocument();
  });

  it('goes on to the next file after one fails', async () => {
    importImagingAttachment.mockImplementation((fileId: number) =>
      fileId === 1
        ? Promise.reject(
            Object.assign(new Error('The attachment is empty'), {
              status: 400,
            })
          )
        : Promise.resolve(finished(5))
    );
    renderModal();
    await userEvent.click(await importButton(2));

    expect(
      await screen.findByText('The attachment is empty')
    ).toBeInTheDocument();
    await waitFor(() =>
      expect(importImagingAttachment).toHaveBeenCalledTimes(2)
    );
    expect(await screen.findByText('Failed')).toBeInTheDocument();
  });

  it('fails every file when the run cannot start', async () => {
    startImagingAttachmentRun.mockRejectedValue(
      Object.assign(new Error('Too many'), { status: 429 })
    );
    renderModal();
    await userEvent.click(await importButton(2));

    await waitFor(() => expect(screen.getAllByText('Failed')).toHaveLength(2));
    expect(importImagingAttachment).not.toHaveBeenCalled();
  });

  it('removes each imported attachment when asked, keeping one with files left out', async () => {
    importImagingAttachment.mockImplementation((fileId: number) =>
      Promise.resolve(
        fileId === 1
          ? finished(4)
          : finished(5, {
              skipped: [{ name: 'report.pdf', reason: 'not_dicom' }],
              skipped_count: 1,
            })
      )
    );
    renderModal();
    await importButton(2);
    await userEvent.click(
      screen.getByRole('checkbox', {
        name: 'Remove each attachment once its images are imported',
      })
    );
    await userEvent.click(await importButton(2));

    expect(
      await screen.findByText('The attachment was removed.')
    ).toBeInTheDocument();
    expect(
      await screen.findByText(
        "Some files in the attachment couldn't be imported, so it was kept."
      )
    ).toBeInTheDocument();
    expect(deleteEntityFile).toHaveBeenCalledTimes(1);
    expect(deleteEntityFile).toHaveBeenCalledWith(1);
  });

  it('keeps every attachment by default', async () => {
    renderModal();
    await userEvent.click(await importButton(2));

    await waitFor(() => expect(screen.getAllByText('Done')).toHaveLength(3));
    expect(deleteEntityFile).not.toHaveBeenCalled();
  });

  it('starts no more files once stopped, finishing the one importing', async () => {
    const first = deferred<ImagingImportJob>();
    importImagingAttachment.mockImplementation(() => first.promise);
    renderModal();
    await userEvent.click(await importButton(2));
    await waitFor(() =>
      expect(importImagingAttachment).toHaveBeenCalledTimes(1)
    );

    await userEvent.click(
      screen.getByRole('button', { name: 'Stop After This File' })
    );
    first.resolve(finished(4));

    expect(await screen.findByText('Not imported')).toBeInTheDocument();
    expect(importImagingAttachment).toHaveBeenCalledTimes(1);
    expect(screen.getByRole('button', { name: 'Find More' })).toBeEnabled();
  });

  it('offers to edit each new study', async () => {
    getImagingAttachmentCandidates.mockResolvedValue([candidate(1)]);
    const { onEditStudy } = renderModal();
    await userEvent.click(await importButton(1));

    await userEvent.click(await screen.findByRole('button', { name: /Edit/ }));

    expect(onEditStudy).toHaveBeenCalledWith(4);
  });

  it('offers the viewer only once the run ends, as leaving the page stops it', async () => {
    const second = deferred<ImagingImportJob>();
    importImagingAttachment.mockImplementation((fileId: number) =>
      fileId === 1 ? Promise.resolve(finished(4)) : second.promise
    );
    renderModal();
    await userEvent.click(await importButton(2));
    await waitFor(() =>
      expect(importImagingAttachment).toHaveBeenCalledTimes(2)
    );

    expect(screen.getByRole('button', { name: /Edit/ })).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: /Open Viewer/ })).toBeNull();

    second.resolve(finished(5));

    expect(
      await screen.findAllByRole('link', { name: /Open Viewer/ })
    ).toHaveLength(2);
  });

  it('says when no attachment looks like an imaging file', async () => {
    getImagingAttachmentCandidates.mockResolvedValue([]);
    renderModal();

    expect(
      await screen.findByText('No attachments look like imaging files.')
    ).toBeInTheDocument();
  });

  it('offers to look again after the attachments could not be checked', async () => {
    getImagingAttachmentCandidates
      .mockRejectedValueOnce(Object.assign(new Error('down'), { status: 500 }))
      .mockResolvedValueOnce([candidate(1)]);
    renderModal();

    await userEvent.click(
      await screen.findByRole('button', { name: 'Try Again' })
    );

    expect(await importButton(1)).toBeEnabled();
  });

  it('refuses more files than one run takes', async () => {
    getImagingAttachmentCandidates.mockResolvedValue(
      Array.from({ length: 51 }, (_, index) => candidate(index + 1))
    );
    renderModal();

    expect(await importButton(51)).toBeDisabled();
    expect(
      screen.getByText('Choose up to 50 files at a time.')
    ).toBeInTheDocument();
  });

  it('starts over with a fresh list once a finished run is closed', async () => {
    getImagingAttachmentCandidates.mockResolvedValue([candidate(1)]);
    const { setOpen } = renderModal();
    await userEvent.click(await importButton(1));
    await screen.findByRole('button', { name: 'Find More' });

    setOpen(false);
    await waitFor(() =>
      expect(screen.queryByRole('button', { name: 'Find More' })).toBeNull()
    );
    getImagingAttachmentCandidates.mockResolvedValue([
      candidate(1, { imported: true }),
    ]);
    setOpen(true);

    expect(await importButton(0)).toBeDisabled();
    expect(getImagingAttachmentCandidates).toHaveBeenCalledTimes(2);
  });

  it('keeps a run going while closed and says when it ends', async () => {
    getImagingAttachmentCandidates.mockResolvedValue([candidate(1)]);
    const first = deferred<ImagingImportJob>();
    importImagingAttachment.mockImplementation(() => first.promise);
    const { setOpen } = renderModal();
    await userEvent.click(await importButton(1));
    await waitFor(() =>
      expect(importImagingAttachment).toHaveBeenCalledTimes(1)
    );

    setOpen(false);
    first.resolve(finished(4));

    await waitFor(() => expect(showNotification).toHaveBeenCalledTimes(1));
    expect(showNotification).toHaveBeenCalledWith(
      expect.objectContaining({ color: 'green' })
    );
    setOpen(true);
    const results = await screen.findByText('scan-1.zip');
    expect(
      within(results.parentElement as HTMLElement).getByText('Done')
    ).toBeInTheDocument();
  });

  it('says when a run that ended while closed imported nothing', async () => {
    getImagingAttachmentCandidates.mockResolvedValue([candidate(1)]);
    const first = deferred<ImagingImportJob>();
    importImagingAttachment.mockImplementation(() => first.promise);
    const { setOpen } = renderModal();
    await userEvent.click(await importButton(1));
    await waitFor(() =>
      expect(importImagingAttachment).toHaveBeenCalledTimes(1)
    );

    setOpen(false);
    first.resolve({
      ...finished(4),
      status: 'failed',
      error: 'unreadable',
      summary: null,
    });

    await waitFor(() =>
      expect(showNotification).toHaveBeenCalledWith(
        expect.objectContaining({
          color: 'red',
          message: 'imaging:scan.notifyFailed',
        })
      )
    );
  });

  it("keeps naming the run's patient after the page moves to another", async () => {
    getImagingAttachmentCandidates.mockResolvedValue([candidate(1)]);
    importImagingAttachment.mockResolvedValue(
      finished(4, { studies: [studyResult(4, { patient_mismatch: true })] })
    );
    const { setProps } = renderModal();
    await userEvent.click(await importButton(1));
    await screen.findByText(/doesn't match Ada Byron/);

    setProps({ patientId: 2, patientName: 'Grace Hopper' });

    expect(screen.getByText(/doesn't match Ada Byron/)).toBeInTheDocument();
    expect(screen.queryByText(/Grace Hopper/)).toBeNull();
  });
});
