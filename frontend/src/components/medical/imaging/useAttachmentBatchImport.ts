import { useCallback, useEffect, useRef, useState } from 'react';
import { apiService } from '../../../services/api';
import logger from '../../../services/logger';
import type { AttachmentRemoval } from './AttachmentRemovalNotice';
import {
  ImportFollowError,
  attachmentFullyImported,
  attachmentImportError,
  followImportJob,
  isAbort,
  type ImagingApi,
  type ImportError,
  type ImportPatient,
} from './useImagingImport';
import type {
  ImagingAttachmentCandidate,
  ImagingImportJob,
} from '../../../types/imaging';

export type BatchItemStatus =
  | 'waiting'
  | 'starting'
  | 'importing'
  | 'completed'
  | 'failed'
  | 'stopped';

export interface BatchItem {
  file: ImagingAttachmentCandidate;
  status: BatchItemStatus;
  job: ImagingImportJob | null;
  error: ImportError | null;
  removal: AttachmentRemoval;
}

interface BatchApi extends Pick<ImagingApi, 'importImagingAttachment'> {
  startImagingAttachmentRun: (
    _fileIds: number[],
    _signal: AbortSignal
  ) => Promise<{ run_id: string }>;
  deleteEntityFile: (_fileId: number) => Promise<unknown>;
}

const api = apiService as unknown as BatchApi;

/**
 * Imports attachments one after another under one run, which counts once against the
 * import limit. onImported runs after each file whose import completed or may have.
 */
export const useAttachmentBatchImport = (onImported?: () => void) => {
  const [items, setItems] = useState<BatchItem[]>([]);
  const [running, setRunning] = useState(false);
  const [stopping, setStopping] = useState(false);
  // The page's patient can change while a run goes on; its results stay with the first
  const [patient, setPatient] = useState<ImportPatient | null>(null);
  const controllerRef = useRef<AbortController | null>(null);
  const stopRef = useRef(false);
  const onImportedRef = useRef(onImported);

  useEffect(() => {
    onImportedRef.current = onImported;
  }, [onImported]);

  useEffect(() => () => controllerRef.current?.abort(), []);

  const update = useCallback(
    (fileId: number, change: Partial<BatchItem>) =>
      setItems(prev =>
        prev.map(item =>
          item.file.file_id === fileId ? { ...item, ...change } : item
        )
      ),
    []
  );

  const removeAttachment = useCallback(
    async (fileId: number, job: ImagingImportJob) => {
      const summary = job.summary;
      if (!summary || summary.studies.length === 0) return;
      // Anything the import left out, image or not, exists only in the attachment
      if (!attachmentFullyImported(summary)) {
        update(fileId, { removal: 'kept' });
        return;
      }
      update(fileId, { removal: 'removing' });
      try {
        await api.deleteEntityFile(fileId);
        update(fileId, { removal: 'removed' });
      } catch (error) {
        logger.error('imaging_attachment_remove_error', {
          message: 'An imported attachment could not be removed',
          status: (error as { status?: number })?.status,
          component: 'useAttachmentBatchImport',
        });
        update(fileId, { removal: 'failed' });
      }
    },
    [update]
  );

  /** Imports one file of the run; resolves once it has finished either way. */
  const importOne = useCallback(
    async (
      fileId: number,
      runId: string,
      removeAfter: boolean,
      signal: AbortSignal
    ) => {
      update(fileId, { status: 'starting' });
      let job: ImagingImportJob;
      try {
        job = await api.importImagingAttachment(fileId, signal, runId);
      } catch (error) {
        if (isAbort(error)) throw error;
        logger.error('imaging_attachment_import_error', {
          message: 'Imaging import of an attachment could not start',
          status: (error as { status?: number })?.status,
          component: 'useAttachmentBatchImport',
        });
        update(fileId, {
          status: 'failed',
          error: attachmentImportError(error),
        });
        return;
      }

      update(fileId, { status: 'importing', job });
      try {
        job = await followImportJob(job, signal, next =>
          update(fileId, { job: next })
        );
      } catch (error) {
        if (!(error instanceof ImportFollowError)) throw error;
        update(fileId, {
          status: 'failed',
          error: { kind: error.kind, detail: null },
        });
        onImportedRef.current?.();
        return;
      }

      if (job.status !== 'completed') {
        update(fileId, {
          status: 'failed',
          job,
          error: { kind: 'server', detail: job.error },
        });
        return;
      }
      update(fileId, { status: 'completed', job });
      onImportedRef.current?.();
      if (removeAfter) await removeAttachment(fileId, job);
    },
    [update, removeAttachment]
  );

  const run = useCallback(
    async (
      files: ImagingAttachmentCandidate[],
      removeAfter: boolean,
      runPatient: ImportPatient
    ) => {
      controllerRef.current?.abort();
      const controller = new AbortController();
      controllerRef.current = controller;
      const { signal } = controller;
      stopRef.current = false;
      setStopping(false);
      setRunning(true);
      setPatient(runPatient);
      setItems(
        files.map(file => ({
          file,
          status: 'waiting',
          job: null,
          error: null,
          removal: 'none',
        }))
      );

      try {
        let runId: string;
        try {
          ({ run_id: runId } = await api.startImagingAttachmentRun(
            files.map(file => file.file_id),
            signal
          ));
        } catch (error) {
          if (isAbort(error)) throw error;
          logger.error('imaging_attachment_run_error', {
            message: 'An imaging import run could not start',
            status: (error as { status?: number })?.status,
            component: 'useAttachmentBatchImport',
          });
          const failure = attachmentImportError(error);
          setItems(prev =>
            prev.map(item => ({ ...item, status: 'failed', error: failure }))
          );
          return;
        }

        for (const file of files) {
          if (stopRef.current) {
            update(file.file_id, { status: 'stopped' });
          } else {
            await importOne(file.file_id, runId, removeAfter, signal);
          }
        }
      } catch (error) {
        if (!isAbort(error)) throw error;
      } finally {
        if (controllerRef.current === controller) {
          controllerRef.current = null;
          setRunning(false);
        }
      }
    },
    [importOne, update]
  );

  /** Starts no more files; the one importing now is still followed to its end. */
  const stop = useCallback(() => {
    stopRef.current = true;
    setStopping(true);
  }, []);

  /** Forgets the run; an import already queued keeps going on the server. */
  const reset = useCallback(() => {
    controllerRef.current?.abort();
    controllerRef.current = null;
    stopRef.current = false;
    setStopping(false);
    setRunning(false);
    setPatient(null);
    setItems([]);
  }, []);

  return { items, running, stopping, patient, run, stop, reset };
};
