import { useCallback, useEffect, useRef, useState } from 'react';
import { apiService } from '../../../services/api';
import logger from '../../../services/logger';
import type { ImagingImportJob } from '../../../types/imaging';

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
interface ImportPatient {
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

interface ImagingApi {
  importImagingFile: (
    _file: File,
    _patientId: number | undefined,
    _options: {
      onProgress: (_loaded: number, _total: number) => void;
      signal: AbortSignal;
    }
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

const isAbort = (error: unknown) => (error as Error)?.name === 'AbortError';

const UPLOAD_ERROR_KINDS: Record<number, ImportErrorKind> = {
  0: 'network',
  409: 'busy',
  413: 'tooLarge',
  429: 'rateLimited',
};

const uploadError = (error: ApiError): ImportError => ({
  kind: UPLOAD_ERROR_KINDS[error.status ?? -1] ?? 'server',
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

/**
 * Uploads one DICOM file or ZIP, then polls its import job until it finishes.
 * onFinished runs once per import that completed or may have completed.
 */
export const useImagingImport = (onFinished?: () => void) => {
  const [state, setState] = useState<ImagingImportState>(IDLE);
  const controllerRef = useRef<AbortController | null>(null);
  const onFinishedRef = useRef(onFinished);

  useEffect(() => {
    onFinishedRef.current = onFinished;
  }, [onFinished]);

  useEffect(() => () => controllerRef.current?.abort(), []);

  const start = useCallback(async (file: File, patient: ImportPatient) => {
    const fail = (error: ImportError) =>
      setState(prev => ({ ...prev, phase: 'failed', error }));

    /** Polls until the job ends; brief errors are retried, the job may still be running. */
    const follow = async (first: ImagingImportJob, signal: AbortSignal) => {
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
          if (changed) setState(prev => ({ ...prev, job: next }));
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
            fail({ kind: lost ? 'lost' : 'pollFailed', detail: null });
            // The job may have finished, so the list is worth reloading
            onFinishedRef.current?.();
            return;
          }
        }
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
    };

    controllerRef.current?.abort();
    const controller = new AbortController();
    controllerRef.current = controller;
    const { signal } = controller;
    setState({ ...IDLE, phase: 'uploading', totalBytes: file.size, patient });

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

    setState(prev => ({ ...prev, phase: 'processing', job }));
    try {
      await follow(job, signal);
    } catch (error) {
      if (!isAbort(error)) throw error;
    }
  }, []);

  /** Stops the upload; once uploaded, the import itself keeps running on the server. */
  const cancel = useCallback(() => {
    controllerRef.current?.abort();
    controllerRef.current = null;
    setState(IDLE);
  }, []);

  return { ...state, start, cancel };
};
