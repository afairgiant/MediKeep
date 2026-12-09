import { useState } from 'react';
import {
  Alert,
  Button,
  Group,
  Modal,
  Progress,
  Stack,
  Text,
} from '@mantine/core';
import { Dropzone, type FileRejection } from '@mantine/dropzone';
import { IconBodyScan, IconUpload, IconX } from '@tabler/icons-react';
import { useTranslation } from 'react-i18next';
import { formatFileSize } from '../../../utils/helpers';
import { IMAGING_MAX_UPLOAD_BYTES } from '../../../constants/imagingConstants';
import ImagingImportProgress from './ImagingImportProgress';
import ImagingImportSummary from './ImagingImportSummary';
import EditStudyButton from './EditStudyButton';
import { importErrorMessage } from './importErrorMessage';
import { useImagingImport } from './useImagingImport';
import { useNotifyWhenClosed, type ImportOutcome } from './useNotifyWhenClosed';
import { useEditAfterImport } from './useImagingStudyEditor';
import { useStudyTitles } from './useStudyTitles';
import type { ImagingStudy } from '../../../types/imaging';

interface ImagingImportModalProps {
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

// The extensions also match by name: browsers often report no type for .dcm
const ACCEPT = {
  'application/zip': ['.zip'],
  'application/x-zip-compressed': ['.zip'],
  'application/dicom': ['.dcm'],
};

type Rejection = 'type' | { tooLarge: number };

const percent = (part: number, whole: number) =>
  whole > 0 ? Math.min(100, Math.round((part / whole) * 100)) : 0;

const ImagingImportModal = ({
  isOpen,
  onClose,
  patientId,
  patientName,
  studies,
  onImported,
  onEditStudy,
  loadingStudyId,
}: ImagingImportModalProps) => {
  const { t } = useTranslation(['imaging', 'shared']);
  const {
    phase,
    uploadedBytes,
    totalBytes,
    job,
    error,
    patient,
    start,
    cancel,
  } = useImagingImport(onImported);
  const [rejection, setRejection] = useState<Rejection | null>(null);

  const summary = phase === 'completed' ? job?.summary : null;
  const { studyTitle, clear: clearTitles } = useStudyTitles(
    summary?.studies.map(result => result.study_id) ?? [],
    studies
  );

  useEditAfterImport(job?.job_id, summary, isOpen, onEditStudy);

  let outcome: ImportOutcome = null;
  if (phase === 'completed') outcome = 'done';
  if (phase === 'failed') outcome = 'failed';
  useNotifyWhenClosed(
    isOpen,
    outcome,
    'imaging:import.title',
    'imaging:import.notifyDone',
    'imaging:import.notifyFailed'
  );

  const clearImport = () => {
    cancel();
    clearTitles();
  };

  // A finished import starts over next time; one still running keeps its progress
  const handleClosed = () => {
    setRejection(null);
    if (phase === 'completed' || phase === 'failed') clearImport();
  };

  const handleDrop = (files: File[]) => {
    setRejection(null);
    if (files[0]) start(files[0], { id: patientId, name: patientName });
  };

  const handleReject = (rejections: FileRejection[]) => {
    const tooLarge = rejections.find(item =>
      item.errors.some(err => err.code === 'file-too-large')
    );
    setRejection(tooLarge ? { tooLarge: tooLarge.file.size } : 'type');
  };

  return (
    <Modal
      opened={isOpen}
      onClose={onClose}
      onExitTransitionEnd={handleClosed}
      title={t('import.title', 'Import Imaging Files')}
      size="lg"
      centered
      zIndex={2000}
      closeOnClickOutside={phase === 'idle'}
    >
      <Stack gap="md">
        {phase === 'idle' && (
          <>
            <Dropzone
              onDrop={handleDrop}
              onReject={handleReject}
              accept={ACCEPT}
              maxSize={IMAGING_MAX_UPLOAD_BYTES}
              multiple={false}
            >
              <Stack align="center" gap="xs" py="lg">
                <Dropzone.Accept>
                  <IconUpload size={40} />
                </Dropzone.Accept>
                <Dropzone.Reject>
                  <IconX size={40} />
                </Dropzone.Reject>
                <Dropzone.Idle>
                  <IconBodyScan size={40} />
                </Dropzone.Idle>
                <Text fw={500}>
                  {t(
                    'import.dropzone',
                    'Drop a .zip or .dcm file here, or click to choose one'
                  )}
                </Text>
                <Text size="sm" c="dimmed" ta="center">
                  {t(
                    'import.hint',
                    'Images from a CD usually come as a folder. Zip the folder, then import the zip.'
                  )}
                </Text>
              </Stack>
            </Dropzone>
            {rejection && (
              <Alert color="red" variant="light">
                {rejection === 'type'
                  ? t('import.wrongType', 'Choose one .zip or .dcm file.')
                  : t(
                      'import.tooLarge',
                      'This file is {{size}}. The import limit is {{limit}}.',
                      {
                        size: formatFileSize(rejection.tooLarge),
                        limit: formatFileSize(IMAGING_MAX_UPLOAD_BYTES),
                      }
                    )}
              </Alert>
            )}
          </>
        )}

        {phase === 'uploading' && (
          <Stack gap="xs">
            <Text size="sm">
              {t('import.uploading', 'Uploading {{done}} of {{total}}', {
                done: formatFileSize(uploadedBytes),
                total: formatFileSize(totalBytes),
              })}
            </Text>
            <Progress
              value={percent(uploadedBytes, totalBytes)}
              aria-label={t('import.uploadProgress', 'Upload progress')}
              animated
            />
            <Group justify="flex-end">
              <Button variant="default" onClick={cancel}>
                {t('shared:fields.cancel', 'Cancel')}
              </Button>
            </Group>
          </Stack>
        )}

        {phase === 'processing' && <ImagingImportProgress job={job} />}

        {phase === 'failed' && (
          <>
            <Alert color="red" variant="light">
              {importErrorMessage(error, t)}
            </Alert>
            <Group justify="flex-end">
              <Button onClick={clearImport}>
                {t('import.tryAgain', 'Try Again')}
              </Button>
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
              onMoved={onImported}
              studyAction={result =>
                result.created && (
                  <Group>
                    <EditStudyButton
                      studyId={result.study_id}
                      onEdit={onEditStudy}
                      loading={loadingStudyId === result.study_id}
                    />
                  </Group>
                )
              }
            />

            <Group justify="flex-end">
              <Button variant="default" onClick={clearImport}>
                {t('import.another', 'Import Another File')}
              </Button>
              <Button onClick={onClose}>{t('import.close', 'Done')}</Button>
            </Group>
          </>
        )}
      </Stack>
    </Modal>
  );
};

export default ImagingImportModal;
