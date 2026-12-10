import { useCallback, useEffect, useRef, useState } from 'react';
import { apiService } from '../../../services/api';
import logger from '../../../services/logger';
import type {
  ImagingImportJob,
  ImagingImportSummary,
} from '../../../types/imaging';

type ImportPhase = 'idle' | 'uploading' | 'processing' | 'completed' | 'failed';

/** Why an import failed; `server` carries the server's own message in `detail`. */
type ImportErrorKind =
  | 'network'
  | 'tooLarge'
  | 'busy'
  | 'rateLimited'
  | 'lost'
  | 'pollFailed'
  | 'server';

export interface ImportError {
  kind: ImportErrorKind;
  detail: string | null;
}

/** The patient an import was started for, which may differ from the active one later. */
export interface ImportPatient {
  id: number | undefined;
  name: string;
}

interface ImagingImportState {
  phase: ImportPhase;
  uploadedBytes: number;
  totalBytes: number;
  job: ImagingImportJob | null;
  error: ImportError | null;
  patient: ImportPatient | null;
}

interface ApiError extends Error {
  status?: number;
  malformed?: boolean;
}

export interface ImagingApi {
  importImagingFile: (
    _file: File,
    _patientId: number | undefined,
    _options: {
      onProgress: (_loaded: number, _total: number) => void;
      signal: AbortSignal;
    }
  ) => Promise<ImagingImportJob>;
  importImagingAttachment: (
    _fileId: number,
    _signal: AbortSignal,
    _runId?: string
  ) => Promise<ImagingImportJob>;
  getImagingImportJob: (
    _jobId: string,
    _signal: AbortSignal
  ) => Promise<ImagingImportJob>;
}

const api = apiService as unknown as ImagingApi;

export const IMPORT_POLL_INTERVAL_MS = 1000;
/** Consecutive failed status checks tolerated before giving up on a job. */
export const MAX_POLL_FAILURES = 5;

const IDLE: ImagingImportState = {
  phase: 'idle',
  uploadedBytes: 0,
  totalBytes: 0,
  job: null,
  error: null,
  patient: null,
};

export const isAbort = (error: unknown) =>
  (error as Error)?.name === 'AbortError';

const UPLOAD_ERROR_KINDS: Record<number, ImportErrorKind> = {
  0: 'network',
  409: 'busy',
  413: 'tooLarge',
  429: 'rateLimited',
};

const NO_STATUS = -1;

// An attachment's 409 means it is out of reach, which the server's message explains
const ATTACHMENT_ERROR_KINDS: Record<number, ImportErrorKind> = {
  // fetch rejects without a status when the server could not be reached
  [NO_STATUS]: 'network',
  0: 'network',
  413: 'tooLarge',
  429: 'rateLimited',
};

const uploadError = (
  error: ApiError,
  kinds: Record<number, ImportErrorKind> = UPLOAD_ERROR_KINDS
): ImportError => ({
  kind: kinds[error.status ?? NO_STATUS] ?? 'server',
  // A response with no job has no message worth showing; the generic one applies
  detail: error.malformed ? null : (error.message ?? null),
});

const wait = (ms: number, signal: AbortSignal) =>
  new Promise<void>((resolve, reject) => {
    if (signal.aborted) {
      reject(new DOMException('Polling stopped', 'AbortError'));
      return;
    }
    const onAbort = () => {
      clearTimeout(timer);
      reject(new DOMException('Polling stopped', 'AbortError'));
    };
    const timer = setTimeout(() => {
      signal.removeEventListener('abort', onAbort);
      resolve();
    }, ms);
    signal.addEventListener('abort', onAbort, { once: true });
  });

/** Following a job stopped: it is gone from the server, or its status could not be read. */
export class ImportFollowError extends Error {
  kind: 'lost' | 'pollFailed';

  constructor(kind: 'lost' | 'pollFailed') {
    super('Stopped following an imaging import');
    this.name = 'ImportFollowError';
    this.kind = kind;
  }
}

/**
 * Polls a queued job until it completes or fails, reporting each change in progress.
 * Brief errors are retried; rejects with ImportFollowError once the job cannot be followed.
 */
export const followImportJob = async (
  first: ImagingImportJob,
  signal: AbortSignal,
  onChange?: (_job: ImagingImportJob) => void
): Promise<ImagingImportJob> => {
  let job = first;
  let failures = 0;
  while (job.status === 'queued' || job.status === 'running') {
    await wait(IMPORT_POLL_INTERVAL_MS, signal);
    try {
      const next = await api.getImagingImportJob(job.job_id, signal);
      failures = 0;
      const changed =
        next.status !== job.status ||
        next.processed_files !== job.processed_files ||
        next.total_files !== job.total_files;
      job = next;
      if (changed) onChange?.(next);
    } catch (error) {
      if (isAbort(error)) throw error;
      failures += 1;
      const lost = (error as ApiError).status === 404;
      if (lost || failures >= MAX_POLL_FAILURES) {
        logger.error('imaging_import_poll_error', {
          message: 'Stopped following an imaging import',
          status: (error as ApiError).status,
          failures,
          component: 'useImagingImport',
        });
        throw new ImportFollowError(lost ? 'lost' : 'pollFailed');
      }
    }
  }
  return job;
};

/** True when the import left nothing in the attachment but CD viewer and index files. */
export const attachmentFullyImported = (summary: ImagingImportSummary) =>
  summary.skipped.length === summary.skipped_count &&
  summary.skipped.every(file => file.reason === 'ignored');

/** Why an attachment import could not start. */
export const attachmentImportError = (error: unknown): ImportError =>
  uploadError(error as ApiError, ATTACHMENT_ERROR_KINDS);

/**
 * Uploads one DICOM file or ZIP, or imports a stored attachment, then polls the import
 * job until it finishes. onFinished runs once per import that completed or may have
 * completed.
 */
export const useImagingImport = (onFinished?: () => void) => {
  const [state, setState] = useState<ImagingImportState>(IDLE);
  const controllerRef = useRef<AbortController | null>(null);
  const onFinishedRef = useRef(onFinished);

  useEffect(() => {
    onFinishedRef.current = onFinished;
  }, [onFinished]);

  useEffect(() => () => controllerRef.current?.abort(), []);

  const fail = useCallback(
    (error: ImportError) =>
      setState(prev => ({ ...prev, phase: 'failed', error })),
    []
  );

  /** Polls until the job ends; a job that may have finished still reloads the list. */
  const follow = useCallback(
    async (first: ImagingImportJob, signal: AbortSignal) => {
      let job: ImagingImportJob;
      try {
        job = await followImportJob(first, signal, next =>
          setState(prev => ({ ...prev, job: next }))
        );
      } catch (error) {
        if (!(error instanceof ImportFollowError)) throw error;
        fail({ kind: error.kind, detail: null });
        onFinishedRef.current?.();
        return;
      }

      if (job.status === 'completed') {
        setState(prev => ({ ...prev, phase: 'completed', job }));
        onFinishedRef.current?.();
      } else {
        setState(prev => ({
          ...prev,
          phase: 'failed',
          job,
          error: { kind: 'server', detail: job.error },
        }));
      }
    },
    [fail]
  );

  /** Follows a queued job; stopping it only stops the polling. */
  const track = useCallback(
    async (job: ImagingImportJob, signal: AbortSignal) => {
      setState(prev => ({ ...prev, phase: 'processing', job }));
      try {
        await follow(job, signal);
      } catch (error) {
        if (!isAbort(error)) throw error;
      }
    },
    [follow]
  );

  /** Replaces any import in progress with a new one; returns its abort signal. */
  const begin = useCallback((patient: ImportPatient, totalBytes: number) => {
    controllerRef.current?.abort();
    const controller = new AbortController();
    controllerRef.current = controller;
    setState({ ...IDLE, phase: 'uploading', totalBytes, patient });
    return controller.signal;
  }, []);

  const start = useCallback(
    async (file: File, patient: ImportPatient) => {
      const signal = begin(patient, file.size);

      // Progress events fire many times a second; the bar only needs whole percents
      let shownPercent = -1;
      let job: ImagingImportJob;
      try {
        job = await api.importImagingFile(file, patient.id, {
          onProgress: (loaded, total) => {
            const percent = total > 0 ? Math.floor((loaded / total) * 100) : 0;
            if (percent === shownPercent) return;
            shownPercent = percent;
            setState(prev => ({
              ...prev,
              uploadedBytes: loaded,
              totalBytes: total,
            }));
          },
          signal,
        });
      } catch (error) {
        if (isAbort(error)) return;
        logger.error('imaging_import_upload_error', {
          message: 'Imaging upload failed',
          status: (error as ApiError).status,
          component: 'useImagingImport',
        });
        fail(uploadError(error as ApiError));
        return;
      }

      await track(job, signal);
    },
    [begin, fail, track]
  );

  /** Imports a stored attachment; the 'uploading' phase lasts while the server fetches it. */
  const startFromAttachment = useCallback(
    async (fileId: number, patient: ImportPatient) => {
      const signal = begin(patient, 0);
      let job: ImagingImportJob;
      try {
        job = await api.importImagingAttachment(fileId, signal);
      } catch (error) {
        if (isAbort(error)) return;
        logger.error('imaging_attachment_import_error', {
          message: 'Imaging import of an attachment could not start',
          status: (error as ApiError).status,
          component: 'useImagingImport',
        });
        fail(attachmentImportError(error));
        return;
      }
      await track(job, signal);
    },
    [begin, fail, track]
  );

  /** Stops the upload; once uploaded, the import itself keeps running on the server. */
  const cancel = useCallback(() => {
    controllerRef.current?.abort();
    controllerRef.current = null;
    setState(IDLE);
  }, []);

  return { ...state, start, startFromAttachment, cancel };
};
