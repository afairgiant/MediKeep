import { vi, describe, it, expect, beforeEach, afterEach } from 'vitest';
import { act, renderHook } from '@testing-library/react';
import {
  attachmentFullyImported,
  useImagingImport,
  IMPORT_POLL_INTERVAL_MS,
  MAX_POLL_FAILURES,
} from '../useImagingImport';
import type { ImagingImportJob } from '../../../../types/imaging';

const { importImagingFile, importImagingAttachment, getImagingImportJob } =
  vi.hoisted(() => ({
    importImagingFile: vi.fn(),
    importImagingAttachment: vi.fn(),
    getImagingImportJob: vi.fn(),
  }));

vi.mock('../../../../services/api', () => ({
  apiService: {
    importImagingFile,
    importImagingAttachment,
    getImagingImportJob,
  },
}));
vi.mock('../../../../services/logger', () => ({
  default: { error: vi.fn(), info: vi.fn(), warn: vi.fn(), debug: vi.fn() },
}));

const job = (overrides: Partial<ImagingImportJob> = {}): ImagingImportJob => ({
  job_id: 'job-1',
  status: 'queued',
  patient_id: 1,
  total_files: 0,
  processed_files: 0,
  summary: null,
  error: null,
  ...overrides,
});

const summary = {
  studies: [],
  instances_added: 0,
  duplicates_skipped: 0,
  skipped: [],
  skipped_count: 0,
  failed_count: 0,
};

const file = new File(['dicom'], 'scan.zip', { type: 'application/zip' });
const ada = { id: 1, name: 'Ada Byron' };

const httpError = (status: number, message = 'boom') =>
  Object.assign(new Error(message), { status });

const tick = () =>
  act(async () => {
    await vi.advanceTimersByTimeAsync(IMPORT_POLL_INTERVAL_MS);
  });

type HookResult = { current: ReturnType<typeof useImagingImport> };

const startImport = (result: HookResult) =>
  act(async () => {
    result.current.start(file, ada);
  });

describe('useImagingImport', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.useFakeTimers();
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it('uploads with progress, polls the job and reports the finished import', async () => {
    importImagingFile.mockImplementation(async (_file, _patient, options) => {
      options.onProgress(5, 10);
      return job();
    });
    getImagingImportJob
      .mockResolvedValueOnce(
        job({ status: 'running', total_files: 4, processed_files: 2 })
      )
      .mockResolvedValueOnce(job({ status: 'completed', summary }));
    const onFinished = vi.fn();
    const { result } = renderHook(() => useImagingImport(onFinished));

    await startImport(result);
    expect(importImagingFile).toHaveBeenCalledWith(file, 1, expect.anything());
    expect(result.current.uploadedBytes).toBe(5);
    expect(result.current.phase).toBe('processing');
    expect(result.current.patient).toEqual(ada);

    await tick();
    expect(result.current.job?.processed_files).toBe(2);

    await tick();
    expect(result.current.phase).toBe('completed');
    expect(result.current.job?.summary).toEqual(summary);
    expect(onFinished).toHaveBeenCalledTimes(1);
  });

  it('keeps following the job through a brief polling error', async () => {
    importImagingFile.mockResolvedValue(job());
    getImagingImportJob
      .mockRejectedValueOnce(httpError(502))
      .mockResolvedValueOnce(job({ status: 'completed', summary }));
    const onFinished = vi.fn();
    const { result } = renderHook(() => useImagingImport(onFinished));

    await startImport(result);
    await tick();
    expect(result.current.phase).toBe('processing');
    await tick();

    expect(result.current.phase).toBe('completed');
    expect(onFinished).toHaveBeenCalledTimes(1);
  });

  it('gives up after repeated polling errors and reloads the list anyway', async () => {
    importImagingFile.mockResolvedValue(job());
    getImagingImportJob.mockRejectedValue(httpError(502));
    const onFinished = vi.fn();
    const { result } = renderHook(() => useImagingImport(onFinished));

    await startImport(result);
    for (let i = 0; i < MAX_POLL_FAILURES; i++) await tick();

    expect(getImagingImportJob).toHaveBeenCalledTimes(MAX_POLL_FAILURES);
    expect(result.current.phase).toBe('failed');
    expect(result.current.error).toEqual({ kind: 'pollFailed', detail: null });
    expect(onFinished).toHaveBeenCalledTimes(1);
  });

  it('stops at once when the server no longer knows the job', async () => {
    importImagingFile.mockResolvedValue(job());
    getImagingImportJob.mockRejectedValue(httpError(404));
    const { result } = renderHook(() => useImagingImport());

    await startImport(result);
    await tick();

    expect(result.current.error).toEqual({ kind: 'lost', detail: null });
  });

  it("shows the server's error for a job that failed", async () => {
    importImagingFile.mockResolvedValue(
      job({ status: 'failed', error: 'The ZIP archive is corrupt' })
    );
    const onFinished = vi.fn();
    const { result } = renderHook(() => useImagingImport(onFinished));

    await act(async () => {
      await result.current.start(file, ada);
    });

    expect(result.current.phase).toBe('failed');
    expect(result.current.error).toEqual({
      kind: 'server',
      detail: 'The ZIP archive is corrupt',
    });
    expect(onFinished).not.toHaveBeenCalled();
  });

  it.each([
    [0, 'network'],
    [409, 'busy'],
    [413, 'tooLarge'],
    [429, 'rateLimited'],
    [400, 'server'],
  ])(
    'classifies an upload refused with status %i as %s',
    async (status, kind) => {
      importImagingFile.mockRejectedValue(httpError(status, 'Upload refused'));
      const { result } = renderHook(() => useImagingImport());

      await act(async () => {
        await result.current.start(file, ada);
      });

      expect(result.current.phase).toBe('failed');
      expect(result.current.error).toEqual({ kind, detail: 'Upload refused' });
    }
  );

  it('shows the generic failure for a response with no job', async () => {
    importImagingFile.mockRejectedValue(
      Object.assign(new Error('The import response had no job'), {
        status: 200,
        malformed: true,
      })
    );
    const { result } = renderHook(() => useImagingImport());

    await act(async () => {
      await result.current.start(file, ada);
    });

    expect(result.current.error).toEqual({ kind: 'server', detail: null });
  });

  it('goes back to idle when the upload is cancelled', async () => {
    importImagingFile.mockImplementation(
      (_file, _patient, { signal }: { signal: AbortSignal }) =>
        new Promise((_resolve, reject) => {
          signal.addEventListener('abort', () =>
            reject(new DOMException('Upload aborted', 'AbortError'))
          );
        })
    );
    const { result } = renderHook(() => useImagingImport());

    act(() => {
      result.current.start(file, ada);
    });
    expect(result.current.phase).toBe('uploading');

    await act(async () => {
      result.current.cancel();
    });

    expect(result.current.phase).toBe('idle');
    expect(result.current.error).toBeNull();
    expect(result.current.patient).toBeNull();
  });

  it('stops polling once unmounted', async () => {
    importImagingFile.mockResolvedValue(job());
    getImagingImportJob.mockResolvedValue(job({ status: 'running' }));
    const { result, unmount } = renderHook(() => useImagingImport());

    await startImport(result);
    unmount();
    await vi.advanceTimersByTimeAsync(IMPORT_POLL_INTERVAL_MS * 3);

    expect(getImagingImportJob).not.toHaveBeenCalled();
  });

  it('removes its abort listener after each wait', async () => {
    const added = vi.spyOn(AbortSignal.prototype, 'addEventListener');
    const removed = vi.spyOn(AbortSignal.prototype, 'removeEventListener');
    importImagingFile.mockResolvedValue(job());
    getImagingImportJob
      .mockResolvedValueOnce(job({ status: 'running' }))
      .mockResolvedValueOnce(job({ status: 'running' }))
      .mockResolvedValueOnce(job({ status: 'completed', summary }));
    const { result } = renderHook(() => useImagingImport());

    await startImport(result);
    for (let i = 0; i < 3; i++) await tick();

    expect(result.current.phase).toBe('completed');
    expect(added).toHaveBeenCalledTimes(3);
    expect(removed).toHaveBeenCalledTimes(3);
    added.mockRestore();
    removed.mockRestore();
  });

  describe('from an attachment', () => {
    const startFromAttachment = (result: HookResult) =>
      act(async () => {
        result.current.startFromAttachment(9, ada);
      });

    it('follows the job the server queued, without uploading', async () => {
      importImagingAttachment.mockResolvedValue(job());
      getImagingImportJob.mockResolvedValueOnce(
        job({ status: 'completed', summary })
      );
      const onFinished = vi.fn();
      const { result } = renderHook(() => useImagingImport(onFinished));

      await startFromAttachment(result);
      expect(importImagingAttachment).toHaveBeenCalledWith(
        9,
        expect.any(AbortSignal)
      );
      expect(importImagingFile).not.toHaveBeenCalled();
      expect(result.current.phase).toBe('processing');
      expect(result.current.patient).toEqual(ada);

      await tick();
      expect(result.current.phase).toBe('completed');
      expect(onFinished).toHaveBeenCalledTimes(1);
    });

    it.each([
      [409, 'server', 'Stored elsewhere'],
      [413, 'tooLarge', 'Stored elsewhere'],
      [429, 'rateLimited', 'Stored elsewhere'],
    ])('reports a %i refusal as %s', async (status, kind, message) => {
      importImagingAttachment.mockRejectedValue(httpError(status, message));
      const { result } = renderHook(() => useImagingImport());

      await startFromAttachment(result);

      expect(result.current.phase).toBe('failed');
      expect(result.current.error).toEqual({ kind, detail: message });
    });

    it('reports a request that never reached the server as a network error', async () => {
      importImagingAttachment.mockRejectedValue(
        new TypeError('Failed to fetch')
      );
      const { result } = renderHook(() => useImagingImport());

      await startFromAttachment(result);

      expect(result.current.phase).toBe('failed');
      expect(result.current.error?.kind).toBe('network');
    });
  });
});

describe('attachmentFullyImported', () => {
  const ignored = { name: 'DICOMDIR', reason: 'ignored' };

  it('holds when nothing or only CD viewer and index files were left out', () => {
    expect(attachmentFullyImported(summary)).toBe(true);
    expect(
      attachmentFullyImported({
        ...summary,
        skipped: [ignored],
        skipped_count: 1,
      })
    ).toBe(true);
  });

  it('fails when any other file was left out', () => {
    expect(
      attachmentFullyImported({
        ...summary,
        skipped: [ignored, { name: 'report.pdf', reason: 'not_dicom' }],
        skipped_count: 2,
      })
    ).toBe(false);
  });

  it('fails when the server listed only some of what it left out', () => {
    expect(
      attachmentFullyImported({
        ...summary,
        skipped: [ignored],
        skipped_count: 2,
      })
    ).toBe(false);
  });
});
