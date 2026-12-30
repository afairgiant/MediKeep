import { useCallback, useEffect, useState } from 'react';
import {
  Alert,
  Button,
  Checkbox,
  Group,
  Loader,
  Modal,
  Stack,
  Text,
} from '@mantine/core';
import { useTranslation } from 'react-i18next';
import { apiService } from '../../../services/api';
import logger from '../../../services/logger';
import { IMAGING_MAX_RUN_FILES } from '../../../constants/imagingConstants';
import AttachmentBatchResults from './AttachmentBatchResults';
import AttachmentCandidateList from './AttachmentCandidateList';
import { useAttachmentBatchImport } from './useAttachmentBatchImport';
import { isAbort } from './useImagingImport';
import { useNotifyWhenClosed, type ImportOutcome } from './useNotifyWhenClosed';
import { useStudyTitles } from './useStudyTitles';
import type {
  ImagingAttachmentCandidate,
  ImagingStudy,
} from '../../../types/imaging';

interface ImagingAttachmentScanModalProps {
  isOpen: boolean;
  onClose: () => void;
  patientId: number | undefined;
  patientName: string;
  studies: ImagingStudy[];
  onImported: () => void;
  /** Opens a study's edit dialog, which shows above this one. */
  onEditStudy: (_studyId: number) => void;
  /** The study whose edit dialog is loading, if any. */
  loadingStudyId: number | null;
}

const api = apiService as unknown as {
  getImagingAttachmentCandidates: (
    _patientId: number | undefined,
    _signal: AbortSignal
  ) => Promise<ImagingAttachmentCandidate[]>;
};

const notImported = (candidates: ImagingAttachmentCandidate[]) =>
  new Set(candidates.filter(file => !file.imported).map(file => file.file_id));

/** Lists a patient's attachments that look like imaging files and imports the chosen ones. */
const ImagingAttachmentScanModal = ({
  isOpen,
  onClose,
  patientId,
  patientName,
  studies,
  onImported,
  onEditStudy,
  loadingStudyId,
}: ImagingAttachmentScanModalProps) => {
  const { t } = useTranslation(['imaging', 'shared']);
  const [candidates, setCandidates] = useState<
    ImagingAttachmentCandidate[] | null
  >(null);
  const [loadFailed, setLoadFailed] = useState(false);
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [removeAttachments, setRemoveAttachments] = useState(false);
  const [loadCount, setLoadCount] = useState(0);
  const { items, running, stopping, patient, run, stop, reset } =
    useAttachmentBatchImport(onImported);
  const { studyTitle, clear: clearTitles } = useStudyTitles(
    items.flatMap(
      item => item.job?.summary?.studies.map(result => result.study_id) ?? []
    ),
    studies
  );

  const choosing = items.length === 0;

  let outcome: ImportOutcome = null;
  if (!running && !choosing) {
    outcome = items.some(item => item.status === 'completed')
      ? 'done'
      : 'failed';
  }
  useNotifyWhenClosed(
    isOpen,
    outcome,
    'imaging:scan.title',
    'imaging:scan.notifyDone',
    'imaging:scan.notifyFailed'
  );

  useEffect(() => {
    if (!isOpen || !choosing) return undefined;
    const controller = new AbortController();
    setCandidates(null);
    setLoadFailed(false);
    api
      .getImagingAttachmentCandidates(patientId, controller.signal)
      .then(found => {
        if (controller.signal.aborted) return;
        setCandidates(found);
        setSelected(notImported(found));
      })
      .catch((error: { name?: string; status?: number }) => {
        if (controller.signal.aborted || isAbort(error)) return;
        logger.error('imaging_attachment_candidates_error', {
          message: 'Failed to find attachments to import',
          status: error?.status,
          component: 'ImagingAttachmentScanModal',
        });
        setLoadFailed(true);
      });
    return () => controller.abort();
  }, [isOpen, choosing, patientId, loadCount]);

  const toggle = useCallback((fileId: number) => {
    setSelected(prev => {
      const next = new Set(prev);
      if (next.has(fileId)) next.delete(fileId);
      else next.add(fileId);
      return next;
    });
  }, []);

  const toggleAll = useCallback(() => {
    setSelected(prev =>
      prev.size === (candidates?.length ?? 0)
        ? new Set()
        : new Set(candidates?.map(file => file.file_id))
    );
  }, [candidates]);

  const startOver = useCallback(() => {
    reset();
    clearTitles();
    setRemoveAttachments(false);
  }, [reset, clearTitles]);

  // A finished run starts over next time; one still running keeps going
  const handleClosed = () => {
    if (!running) startOver();
  };

  const handleImport = () => {
    const chosen = (candidates ?? []).filter(file =>
      selected.has(file.file_id)
    );
    if (chosen.length > 0) {
      run(chosen, removeAttachments, { id: patientId, name: patientName });
    }
  };

  const tooMany = selected.size > IMAGING_MAX_RUN_FILES;

  const renderChoosing = () => {
    if (loadFailed) {
      return (
        <>
          <Alert color="red" variant="light">
            {t(
              'scan.loadError',
              'The attachments could not be checked. Try again in a moment.'
            )}
          </Alert>
          <Group justify="flex-end">
            <Button onClick={() => setLoadCount(count => count + 1)}>
              {t('scan.retry', 'Try Again')}
            </Button>
          </Group>
        </>
      );
    }
    if (candidates === null) {
      return (
        <Group gap="sm">
          <Loader size="sm" />
          <Text size="sm">
            {t('scan.loading', 'Looking through the attachments...')}
          </Text>
        </Group>
      );
    }
    if (candidates.length === 0) {
      return (
        <>
          <Text size="sm">
            {t('scan.empty', 'No attachments look like imaging files.')}
          </Text>
          <Group justify="flex-end">
            <Button onClick={onClose}>{t('import.close', 'Done')}</Button>
          </Group>
        </>
      );
    }
    return (
      <>
        <Text size="sm">
          {t(
            'scan.intro',
            'These attachments look like imaging files. The images in the ones you choose are added to Imaging Studies, and linked to their record when it is a procedure, visit, condition or lab result.'
          )}
        </Text>
        <AttachmentCandidateList
          candidates={candidates}
          selected={selected}
          onToggle={toggle}
          onToggleAll={toggleAll}
        />
        <Checkbox
          label={t(
            'scan.removeAttachments',
            'Remove each attachment once its images are imported'
          )}
          checked={removeAttachments}
          onChange={event => setRemoveAttachments(event.currentTarget.checked)}
        />
        {tooMany && (
          <Text size="sm" c="red">
            {t('scan.tooMany', 'Choose up to {{max}} files at a time.', {
              max: IMAGING_MAX_RUN_FILES,
            })}
          </Text>
        )}
        <Group justify="flex-end">
          <Button variant="default" onClick={onClose}>
            {t('shared:fields.cancel', 'Cancel')}
          </Button>
          <Button
            onClick={handleImport}
            disabled={selected.size === 0 || tooMany}
          >
            {t('scan.start', 'Import Selected ({{number}})', {
              number: selected.size,
            })}
          </Button>
        </Group>
      </>
    );
  };

  return (
    <Modal
      opened={isOpen}
      onClose={onClose}
      onExitTransitionEnd={handleClosed}
      title={t('scan.title', 'Find Imaging in Attachments')}
      size="lg"
      centered
      zIndex={2000}
      closeOnClickOutside={choosing}
    >
      <Stack gap="md">
        {choosing ? (
          renderChoosing()
        ) : (
          <>
            <AttachmentBatchResults
              items={items}
              patientId={patient?.id ?? patientId}
              patientName={patient?.name ?? patientName}
              studyTitle={studyTitle}
              onMoved={onImported}
              onEditStudy={onEditStudy}
              loadingStudyId={loadingStudyId}
              running={running}
            />
            <Group justify="flex-end">
              {running ? (
                <Button variant="default" onClick={stop} disabled={stopping}>
                  {t('scan.stop', 'Stop After This File')}
                </Button>
              ) : (
                <Button variant="default" onClick={startOver}>
                  {t('scan.findMore', 'Find More')}
                </Button>
              )}
              <Button onClick={onClose}>{t('import.close', 'Done')}</Button>
            </Group>
          </>
        )}
      </Stack>
    </Modal>
  );
};

export default ImagingAttachmentScanModal;
