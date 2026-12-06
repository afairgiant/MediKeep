import { useCallback, useEffect, useRef, useState } from 'react';
import {
  Alert,
  Button,
  Checkbox,
  Group,
  Modal,
  Progress,
  Stack,
  Text,
} from '@mantine/core';
import { useTranslation } from 'react-i18next';
import { apiService } from '../../../services/api';
import logger from '../../../services/logger';
import { useCurrentPatient } from '../../../hooks/useGlobalData';
import {
  IMAGING_LINKED_RECORD_TYPES,
  getStudyTitle,
} from '../../../constants/imagingConstants';
import ImagingImportProgress from './ImagingImportProgress';
import ImagingImportSummary from './ImagingImportSummary';
import OpenViewerButton from './OpenViewerButton';
import { importErrorMessage } from './importErrorMessage';
import { useImagingImport } from './useImagingImport';
import type { ImagingStudy } from '../../../types/imaging';

export interface ConvertibleFile {
  id: number;
  file_name: string;
}

interface ConvertToImagingModalProps {
  /** The attachment to convert; the dialog is open while this is set. */
  file: ConvertibleFile | null;
  /** The type of record the attachment belongs to, e.g. procedure. */
  entityType: string;
  onClose: () => void;
  /** Runs when the record's attachments may have changed. */
  onFilesChanged: () => void;
}

type Removal = 'none' | 'removing' | 'removed' | 'failed' | 'kept';

const api = apiService as unknown as {
  getImagingStudy: (_studyId: number) => Promise<ImagingStudy>;
  deleteEntityFile: (_fileId: number) => Promise<unknown>;
};

const currentPatientHook = useCurrentPatient as unknown as (
  _autoFetch: boolean
) => {
  patient: { id: number; first_name?: string; last_name?: string } | null;
};

/** Imports a stored .dcm or .zip attachment as an imaging study. */
const ConvertToImagingModal = ({
  file,
  entityType,
  onClose,
  onFilesChanged,
}: ConvertToImagingModalProps) => {
  const { t } = useTranslation(['imaging', 'shared']);
  const { patient: currentPatient } = currentPatientHook(false);
  const { phase, job, error, patient, startFromAttachment, cancel } =
    useImagingImport(onFilesChanged);
  const [removeAttachment, setRemoveAttachment] = useState(false);
  const [removal, setRemoval] = useState<Removal>('none');
  const [studies, setStudies] = useState<Record<number, ImagingStudy>>({});
  // The file being converted stays named after the dialog's file prop is cleared
  const [converting, setConverting] = useState<ConvertibleFile | null>(null);
  const removalStartedRef = useRef<string | null>(null);

  const summary = phase === 'completed' ? job?.summary : null;
  const shown = converting ?? file;
  const linksToRecord = IMAGING_LINKED_RECORD_TYPES.includes(entityType);
  const patientName = [currentPatient?.first_name, currentPatient?.last_name]
    .filter(Boolean)
    .join(' ');

  useEffect(() => {
    if (!summary || !job) return undefined;
    let active = true;
    Promise.all(
      summary.studies.map(result => api.getImagingStudy(result.study_id))
    )
      .then(loaded => {
        if (active) {
          setStudies(
            Object.fromEntries(loaded.map(study => [study.id, study]))
          );
        }
      })
      .catch(() => {
        // Titles fall back to a generic name; the study itself was imported
      });
    return () => {
      active = false;
    };
  }, [summary, job]);

  // The attachment goes only once a study holds its images
  useEffect(() => {
    if (!summary || !job || !converting || !removeAttachment) return;
    if (summary.studies.length === 0) return;
    const jobId = job.job_id;
    if (removalStartedRef.current === jobId) return;
    removalStartedRef.current = jobId;
    // Images the import could not read exist only in the attachment
    if (summary.failed_count > 0) {
      setRemoval('kept');
      return;
    }
    setRemoval('removing');
    // A reset clears the ref, so a late result never reaches the next conversion
    const current = () => removalStartedRef.current === jobId;
    api
      .deleteEntityFile(converting.id)
      .then(() => {
        onFilesChanged();
        if (current()) setRemoval('removed');
      })
      .catch((removeError: { status?: number }) => {
        logger.error('imaging_attachment_remove_error', {
          message: 'An imported attachment could not be removed',
          status: removeError?.status,
          component: 'ConvertToImagingModal',
        });
        if (current()) setRemoval('failed');
      });
  }, [summary, job, converting, removeAttachment, onFilesChanged]);

  const reset = useCallback(() => {
    cancel();
    removalStartedRef.current = null;
    setConverting(null);
    setRemoveAttachment(false);
    setRemoval('none');
    setStudies({});
  }, [cancel]);

  // An import still running for another attachment is left to finish unseen
  useEffect(() => {
    if (file && converting && file.id !== converting.id) reset();
  }, [file, converting, reset]);

  // A finished conversion starts over next time; one still running keeps going
  const handleClosed = () => {
    if (phase === 'completed' || phase === 'failed') reset();
  };

  const handleConvert = () => {
    if (!file) return;
    setConverting(file);
    startFromAttachment(file.id, {
      id: currentPatient?.id,
      name: patientName,
    });
  };

  const studyTitle = (studyId: number) => {
    const study = studies[studyId];
    return study ? getStudyTitle(study, t) : t('untitled', 'Untitled study');
  };

  return (
    <Modal
      opened={file !== null}
      onClose={onClose}
      onExitTransitionEnd={handleClosed}
      title={t('convert.title', 'Make an Imaging Study')}
      size="lg"
      centered
      zIndex={3001}
      closeOnClickOutside={phase === 'idle'}
    >
      <Stack gap="md">
        {phase === 'idle' && (
          <>
            <Text size="sm">
              {linksToRecord
                ? t(
                    'convert.introLinked',
                    'The images in {{name}} will be added to Imaging Studies and linked to this record.',
                    { name: shown?.file_name }
                  )
                : t(
                    'convert.intro',
                    'The images in {{name}} will be added to Imaging Studies.',
                    { name: shown?.file_name }
                  )}
            </Text>
            <Checkbox
              label={t(
                'convert.removeAttachment',
                'Remove the attachment once its images are imported'
              )}
              checked={removeAttachment}
              onChange={event =>
                setRemoveAttachment(event.currentTarget.checked)
              }
            />
            <Group justify="flex-end">
              <Button variant="default" onClick={onClose}>
                {t('shared:fields.cancel', 'Cancel')}
              </Button>
              <Button onClick={handleConvert}>
                {t('convert.start', 'Import Images')}
              </Button>
            </Group>
          </>
        )}

        {phase === 'uploading' && (
          <Stack gap="xs">
            <Text size="sm">
              {t('convert.fetching', 'Getting the file ready...')}
            </Text>
            <Progress
              value={100}
              aria-label={t('import.importProgress', 'Import progress')}
              striped
              animated
            />
          </Stack>
        )}

        {phase === 'processing' && <ImagingImportProgress job={job} />}

        {phase === 'failed' && (
          <>
            <Alert color="red" variant="light">
              {importErrorMessage(error, t)}
            </Alert>
            <Group justify="flex-end">
              <Button onClick={onClose}>{t('import.close', 'Done')}</Button>
            </Group>
          </>
        )}

        {summary && (
          <>
            <ImagingImportSummary
              summary={summary}
              patientId={job?.patient_id ?? patient?.id}
              patientName={patient?.name ?? patientName}
              studyTitle={studyTitle}
              onMoved={onFilesChanged}
              studyAction={studyId => (
                <Group>
                  <OpenViewerButton studyId={studyId} size="xs" />
                </Group>
              )}
            />
            {removal === 'removing' && (
              <Text size="sm" c="dimmed">
                {t('convert.removing', 'Removing the attachment...')}
              </Text>
            )}
            {removal === 'removed' && (
              <Text size="sm" c="dimmed">
                {t('convert.removed', 'The attachment was removed.')}
              </Text>
            )}
            {removal === 'kept' && (
              <Alert color="yellow" variant="light">
                {t(
                  'convert.keptFailed',
                  "Some files in the attachment couldn't be imported, so it was kept."
                )}
              </Alert>
            )}
            {removal === 'failed' && (
              <Alert color="yellow" variant="light">
                {t(
                  'convert.removeFailed',
                  "The images were imported, but the attachment couldn't be removed. You can delete it from the record."
                )}
              </Alert>
            )}
            <Group justify="flex-end">
              <Button onClick={onClose}>{t('import.close', 'Done')}</Button>
            </Group>
          </>
        )}
      </Stack>
    </Modal>
  );
};

export default ConvertToImagingModal;
