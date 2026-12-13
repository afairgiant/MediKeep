import { vi } from 'vitest';
import { exportService } from './exportService';
import { apiClient } from './apiClient';

vi.mock('./apiClient', () => ({
  apiClient: { get: vi.fn(), post: vi.fn() },
}));

vi.mock('./logger', () => ({
  default: { info: vi.fn(), error: vi.fn(), warn: vi.fn(), debug: vi.fn() },
}));

// apiClient returns the fetch Headers object, which only answers to .get()
function blobResponse(contentDisposition?: string) {
  const headers = new Headers();
  if (contentDisposition) {
    headers.set('Content-Disposition', contentDisposition);
  }
  return { data: new Blob(['{}']), status: 200, headers };
}

describe('exportService download filenames', () => {
  let download: ReturnType<typeof vi.spyOn>;

  beforeEach(() => {
    vi.clearAllMocks();
    download = vi
      .spyOn(exportService, '_downloadBlob')
      .mockImplementation(() => {});
  });

  afterEach(() => {
    download.mockRestore();
  });

  it("saves a single export under the server's filename", async () => {
    vi.mocked(apiClient.get).mockResolvedValue(
      blobResponse(
        'attachment; filename="medical_records_imaging_studies_1.json"'
      )
    );

    const result = await exportService.downloadExport({
      scope: 'imaging_studies',
      format: 'json',
      include_files: true,
    });

    expect(result.filename).toBe('medical_records_imaging_studies_1.json');
    expect(download).toHaveBeenCalledWith(
      expect.any(Blob),
      'medical_records_imaging_studies_1.json'
    );
  });

  it('falls back to a generated name when the server sends none', async () => {
    vi.mocked(apiClient.get).mockResolvedValue(blobResponse());

    const result = await exportService.downloadExport({
      scope: 'allergies',
      format: 'csv',
    });

    expect(result.filename).toMatch(/^medical_records_allergies_\d+_\d+\.csv$/);
  });

  it('falls back to a ZIP name when imaging files are included', async () => {
    vi.mocked(apiClient.get).mockResolvedValue(blobResponse());

    const result = await exportService.downloadExport({
      scope: 'imaging_studies',
      format: 'json',
      include_imaging_files: 'true',
    });

    expect(result.filename).toMatch(
      /^medical_records_imaging_studies_with_files_\d+_\d+\.zip$/
    );
  });

  it("saves a bulk export under the server's filename", async () => {
    vi.mocked(apiClient.post).mockResolvedValue(
      blobResponse('attachment; filename="medical_records_bulk_1.zip"')
    );

    const result = await exportService.downloadBulkExport({
      scopes: ['allergies'],
    });

    expect(result.filename).toBe('medical_records_bulk_1.zip');
  });
});
