import { useEffect, useRef, useState } from 'react';
import {
  Alert,
  Badge,
  Button,
  Group,
  List,
  Modal,
  Progress,
  Select,
  Stack,
  Text,
} from '@mantine/core';
import { Dropzone, type FileRejection } from '@mantine/dropzone';
import { IconBodyScan, IconUpload, IconX } from '@tabler/icons-react';
import { useTranslation } from 'react-i18next';
import { apiService } from '../../../services/api';
import patientApiJs from '../../../services/api/patientApi';
import logger from '../../../services/logger';
import { formatFileSize } from '../../../utils/helpers';
import {
  notifyError as notifyErrorJs,
  notifySuccess as notifySuccessJs,
} from '../../../utils/notifyTranslated';
import {
  IMAGING_MAX_UPLOAD_BYTES,
  getStudyTitle,
} from '../../../constants/imagingConstants';
import { useImagingImport, type ImportError } from './useImagingImport';
import type {
  ImagingImportStudyResult,
  ImagingStudy,
} from '../../../types/imaging';

interface PatientOption {
  id: number;
  first_name: string;
  last_name: string;
}

interface ImagingImportModalProps {
  isOpen: boolean;
  onClose: () => void;
  patientId: number | undefined;
  patientName: string;
  studies: ImagingStudy[];
  onImported: () => void;
}

const patientApi = patientApiJs as unknown as {
  getAccessiblePatients: (
    _permission: string
  ) => Promise<{ patients: PatientOption[] }>;
};
type Notify = (_key: string, _options: { title: string }) => void;
const notifySuccess = notifySuccessJs as Notify;
const notifyError = notifyErrorJs as Notify;

const imagingApi = apiService as unknown as {
  moveImagingStudy: (
    _studyId: number,
    _targetPatientId: number
  ) => Promise<ImagingStudy>;
};

// The extensions also match by name: browsers often report no type for .dcm
const ACCEPT = {
  'application/zip': ['.zip'],
  'application/x-zip-compressed': ['.zip'],
  'application/dicom': ['.dcm'],
};

type Rejection = 'type' | { tooLarge: number };
type TitleSource = Pick<ImagingStudy, 'study_description' | 'modalities'>;

const fullName = (patient: PatientOption) =>
  `${patient.first_name} ${patient.last_name}`.trim();

const percent = (part: number, whole: number) =>
  whole > 0 ? Math.min(100, Math.round((part / whole) * 100)) : 0;

/** Lists the other patients the user can edit, for moving a mismatched study. */
const useMoveTargets = (patientId: number | undefined, enabled: boolean) => {
  const [targets, setTargets] = useState<PatientOption[]>([]);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    if (!enabled) return undefined;
    let active = true;
    setTargets([]);
    setFailed(false);
    patientApi
      .getAccessiblePatients('edit')
      .then(result => {
        if (!active) return;
        setTargets(
          (result?.patients ?? []).filter(patient => patient.id !== patientId)
        );
      })
      .catch((error: Error) => {
        if (!active) return;
        logger.error('imaging_move_targets_error', {
          message: 'Failed to load patients for moving a study',
          error: error?.message,
          component: 'ImagingImportModal',
        });
        setFailed(true);
      });
    return () => {
      active = false;
    };
  }, [patientId, enabled]);

  return { targets, failed };
};

interface MismatchProps {
  result: ImagingImportStudyResult;
  patientName: string;
  targets: PatientOption[];
  onMoved: () => void;
}

const MismatchNotice = ({
  result,
  patientName,
  targets,
  onMoved,
}: MismatchProps) => {
  const { t } = useTranslation(['imaging', 'shared']);
  const [targetId, setTargetId] = useState<string | null>(null);
  const [moving, setMoving] = useState(false);
  const [movedTo, setMovedTo] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);

  if (movedTo) {
    return (
      <Text size="sm" c="dimmed">
        {t('import.movedTo', 'Moved to {{name}}.', { name: movedTo })}
      </Text>
    );
  }

  const handleMove = async () => {
    const target = targets.find(patient => String(patient.id) === targetId);
    if (!target) return;
    setMoving(true);
    setFailed(false);
    try {
      await imagingApi.moveImagingStudy(result.study_id, target.id);
      setMovedTo(fullName(target));
      onMoved();
    } catch (moveError) {
      logger.error('imaging_study_move_error', {
        message: 'Failed to move an imported study',
        status: (moveError as { status?: number })?.status,
        component: 'ImagingImportModal',
      });
      setFailed(true);
    } finally {
      setMoving(false);
    }
  };

  return (
    <Alert color="yellow" variant="light">
      <Stack gap="xs">
        <Text size="sm">
          {t(
            'import.mismatch',
            "The patient name or birth date in these files doesn't match {{name}}. It was imported anyway; move it if it belongs to someone else.",
            { name: patientName }
          )}
        </Text>
        {targets.length > 0 && (
          <Group gap="xs" align="flex-end">
            <Select
              aria-label={t('import.moveTo', 'Move to')}
              placeholder={t('import.moveTo', 'Move to')}
              data={targets.map(patient => ({
                value: String(patient.id),
                label: fullName(patient),
              }))}
              value={targetId}
              onChange={setTargetId}
              comboboxProps={{ withinPortal: true, zIndex: 3000 }}
              size="xs"
            />
            <Button
              size="xs"
              onClick={handleMove}
              loading={moving}
              disabled={!targetId}
            >
              {t('import.move', 'Move')}
            </Button>
          </Group>
        )}
        {failed && (
          <Text size="sm" c="red">
            {t(
              'import.moveFailed',
              'The study could not be moved. Try again in a moment.'
            )}
          </Text>
        )}
      </Stack>
    </Alert>
  );
};

const ImagingImportModal = ({
  isOpen,
  onClose,
  patientId,
  patientName,
  studies,
  onImported,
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
  const [titleSources, setTitleSources] = useState<Record<number, TitleSource>>(
    {}
  );
  const isOpenRef = useRef(isOpen);

  const summary = phase === 'completed' ? job?.summary : null;
  const counting = !!job && job.total_files > 0;
  const hasMismatch = !!summary?.studies.some(item => item.patient_mismatch);
  const { targets, failed: targetsFailed } = useMoveTargets(
    job?.patient_id ?? patient?.id,
    hasMismatch
  );

  useEffect(() => {
    isOpenRef.current = isOpen;
  }, [isOpen]);

  // Kept once seen: a study leaves the page's list when it is moved
  useEffect(() => {
    if (!summary) return;
    setTitleSources(prev => {
      const next = { ...prev };
      let changed = false;
      summary.studies.forEach(({ study_id: id }) => {
        const study = studies.find(item => item.id === id);
        if (study && !(id in next)) {
          next[id] = {
            study_description: study.study_description,
            modalities: study.modalities,
          };
          changed = true;
        }
      });
      return changed ? next : prev;
    });
  }, [summary, studies]);

  // An import that ends while the window is closed would otherwise end unseen
  useEffect(() => {
    if (isOpenRef.current) return;
    const options = { title: 'imaging:import.title' };
    if (phase === 'completed')
      notifySuccess('imaging:import.notifyDone', options);
    if (phase === 'failed') notifyError('imaging:import.notifyFailed', options);
  }, [phase]);

  const clearImport = () => {
    cancel();
    setTitleSources({});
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

  const studyTitle = (studyId: number) => {
    const source = titleSources[studyId];
    return source ? getStudyTitle(source, t) : t('untitled', 'Untitled study');
  };

  const errorMessage = (importError: ImportError | null) => {
    switch (importError?.kind) {
      case 'network':
        return t(
          'import.networkError',
          'The upload could not reach the server. Check your connection and try again.'
        );
      case 'tooLarge':
        return t(
          'import.serverTooLarge',
          "This file is larger than the server's import limit."
        );
      case 'busy':
        return t(
          'import.busy',
          'Another import or a backup restore is running. Try again when it finishes.'
        );
      case 'rateLimited':
        return t(
          'import.rateLimited',
          'Too many imports in the last hour. Try again later.'
        );
      case 'lost':
        return t(
          'import.lost',
          'The server no longer has this import. Check the list; it may have finished.'
        );
      case 'pollFailed':
        return t(
          'import.pollFailed',
          'Lost contact with the server. The import may still finish; check the list in a few minutes.'
        );
      default:
        return importError?.detail || t('import.failed', 'The import failed.');
    }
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

        {phase === 'processing' && (
          <Stack gap="xs">
            <Text size="sm">
              {counting
                ? t(
                    'import.processing',
                    'Reading files: {{done}} of {{total}}',
                    {
                      done: job.processed_files,
                      total: job.total_files,
                    }
                  )
                : t('import.queued', 'Preparing the import...')}
            </Text>
            <Progress
              value={
                counting ? percent(job.processed_files, job.total_files) : 100
              }
              aria-label={t('import.importProgress', 'Import progress')}
              striped
              animated
            />
            <Text size="sm" c="dimmed">
              {t(
                'import.keepsRunning',
                'You can close this window. The import keeps running and the list updates when it finishes.'
              )}
            </Text>
          </Stack>
        )}

        {phase === 'failed' && (
          <>
            <Alert color="red" variant="light">
              {errorMessage(error)}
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
            <Text fw={600}>{t('import.done', 'Import complete')}</Text>
            <List size="sm" spacing={4}>
              <List.Item>
                {t('import.imagesAdded', 'New images: {{number}}', {
                  number: summary.instances_added,
                })}
              </List.Item>
              {summary.duplicates_skipped > 0 && (
                <List.Item>
                  {t(
                    'import.duplicates',
                    'Already imported, skipped: {{number}}',
                    { number: summary.duplicates_skipped }
                  )}
                </List.Item>
              )}
              {summary.skipped_count > 0 && (
                <List.Item>
                  {t('import.skippedFiles', 'Files skipped: {{number}}', {
                    number: summary.skipped_count,
                  })}
                </List.Item>
              )}
            </List>

            {summary.studies.length === 0 && (
              <Alert color="yellow" variant="light">
                {t(
                  'import.nothingAdded',
                  'No new images were found in this upload.'
                )}
              </Alert>
            )}

            {summary.studies.map(result => (
              <Stack key={result.study_id} gap="xs">
                <Group gap="xs">
                  <Text size="sm" fw={500}>
                    {studyTitle(result.study_id)}
                  </Text>
                  <Badge size="sm" variant="light">
                    {result.created
                      ? t('import.newStudy', 'New study')
                      : t('import.addedToStudy', 'Added to existing study')}
                  </Badge>
                  <Text size="sm" c="dimmed">
                    {t('import.studyImages', 'Images: {{number}}', {
                      number: result.instances_added,
                    })}
                  </Text>
                </Group>
                {result.patient_mismatch && (
                  <MismatchNotice
                    result={result}
                    patientName={patient?.name ?? patientName}
                    targets={targets}
                    onMoved={onImported}
                  />
                )}
              </Stack>
            ))}

            {hasMismatch && targetsFailed && (
              <Text size="sm" c="red">
                {t(
                  'import.moveTargetsError',
                  'Your other family members could not be loaded, so the study cannot be moved from here.'
                )}
              </Text>
            )}

            {summary.skipped.length > 0 && (
              <Stack gap={4}>
                <Text size="sm" fw={500}>
                  {t('import.skippedList', 'Skipped files')}
                </Text>
                <List size="sm" spacing={2}>
                  {summary.skipped.map((file, index) => (
                    // Names can repeat across folders in a ZIP
                    <List.Item key={`${index}-${file.name}`}>
                      {file.name}:{' '}
                      {t(`import.skipReasons.${file.reason}`, file.reason)}
                    </List.Item>
                  ))}
                </List>
                {summary.skipped_count > summary.skipped.length && (
                  <Text size="sm" c="dimmed">
                    {t('import.moreSkipped', 'Not listed: {{number}}', {
                      number: summary.skipped_count - summary.skipped.length,
                    })}
                  </Text>
                )}
              </Stack>
            )}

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
