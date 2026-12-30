import type { ComponentType } from 'react';
import { vi } from 'vitest';
import userEvent from '@testing-library/user-event';
import '@testing-library/jest-dom';

import render, { screen, waitFor } from '../../../test-utils/render';
import DocumentManagerWithProgressJs from '../DocumentManagerWithProgress';
import { apiService } from '../../../services/api';
import { reloadLinkCounts } from '../../../utils/linkCountStore';

vi.mock('../../../services/api', () => ({
  apiService: {
    getEntityFiles: vi.fn(),
    deleteEntityFile: vi.fn(),
    importImagingAttachment: vi.fn(),
    getImagingImportJob: vi.fn(),
    getImagingStudy: vi.fn(),
    getImagingStudyLinks: vi.fn(() => Promise.resolve([])),
    getRecordEncounterLinks: vi.fn(() => Promise.resolve([])),
    checkPaperlessSyncStatus: vi.fn(() => Promise.resolve({})),
    checkPapraSyncStatus: vi.fn(() => Promise.resolve({})),
    updateProcessingFiles: vi.fn(() => Promise.resolve({})),
  },
}));

vi.mock('../../../services/api/paperlessApi.jsx', () => ({
  getPaperlessSettings: vi.fn(() =>
    Promise.resolve({
      paperless_enabled: false,
      default_storage_backend: 'local',
    })
  ),
  linkPaperlessDocument: vi.fn(),
}));

vi.mock('../../../services/api/papraApi.jsx', () => ({
  linkPapraDocument: vi.fn(),
}));

vi.mock('../../../hooks/useGlobalData', async importOriginal => ({
  ...(await importOriginal<object>()),
  useCurrentPatient: () => ({
    patient: { id: 1, first_name: 'Ada', last_name: 'Byron' },
  }),
  usePractitioners: () => ({ practitioners: [] }),
}));

vi.mock('../../../utils/linkCountStore', async importOriginal => ({
  ...(await importOriginal<object>()),
  reloadLinkCounts: vi.fn(),
}));

vi.mock('../../../services/logger', () => ({
  default: { debug: vi.fn(), info: vi.fn(), warn: vi.fn(), error: vi.fn() },
}));

const DocumentManagerWithProgress =
  DocumentManagerWithProgressJs as unknown as ComponentType<{
    entityType: string;
    entityId: number;
    mode: string;
  }>;

const api = apiService as unknown as Record<string, ReturnType<typeof vi.fn>>;

const renderManager = (mode: string) =>
  render(
    <DocumentManagerWithProgress
      entityType="procedure"
      entityId={1}
      mode={mode}
    />
  );

describe('DocumentManagerWithProgress - imaging attachments', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    api.getEntityFiles.mockResolvedValue([
      {
        id: 7,
        entity_type: 'procedure',
        entity_id: 1,
        file_name: 'cd.zip',
        file_type: 'application/zip',
        file_path: 'uploads/files/cd.zip',
        storage_backend: 'local',
      },
    ]);
    api.importImagingAttachment.mockResolvedValue({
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
            instances_added: 3,
            patient_mismatch: false,
          },
        ],
        instances_added: 3,
        duplicates_skipped: 0,
        skipped: [],
        skipped_count: 0,
        failed_count: 0,
      },
    });
    api.getImagingStudy.mockResolvedValue({
      id: 4,
      title: null,
      study_description: 'CT Chest',
      modalities: ['CT'],
    });
  });

  it('is not offered on the read-only view', async () => {
    renderManager('view');

    expect(await screen.findByText('cd.zip')).toBeInTheDocument();
    expect(screen.queryByTitle('Make an imaging study')).toBeNull();
  });

  it('converts from the edit form, opens the new study and reloads the attachments and link counts', async () => {
    const user = userEvent.setup();
    renderManager('edit');

    await user.click(await screen.findByTitle('Make an imaging study'));
    await user.click(await screen.findByRole('button', { name: /import/i }));

    expect(await screen.findByText('Edit Imaging Study')).toBeInTheDocument();
    expect(screen.getAllByText('CT Chest').length).toBeGreaterThan(0);
    expect(api.importImagingAttachment).toHaveBeenCalledWith(
      7,
      expect.any(AbortSignal)
    );
    await waitFor(() => expect(api.getEntityFiles).toHaveBeenCalledTimes(2));
    expect(reloadLinkCounts).toHaveBeenCalled();
  });
});
