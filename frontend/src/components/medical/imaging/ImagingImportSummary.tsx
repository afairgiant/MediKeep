import { useEffect, useState, type ReactNode } from 'react';
import {
  Alert,
  Badge,
  Button,
  Group,
  List,
  Select,
  Stack,
  Text,
} from '@mantine/core';
import { useTranslation } from 'react-i18next';
import { apiService } from '../../../services/api';
import patientApiJs from '../../../services/api/patientApi';
import logger from '../../../services/logger';
import type {
  ImagingImportStudyResult,
  ImagingImportSummary as Summary,
  ImagingStudy,
} from '../../../types/imaging';

interface PatientOption {
  id: number;
  first_name: string;
  last_name: string;
}

const patientApi = patientApiJs as unknown as {
  getAccessiblePatients: (
    _permission: string
  ) => Promise<{ patients: PatientOption[] }>;
};

const imagingApi = apiService as unknown as {
  moveImagingStudy: (
    _studyId: number,
    _targetPatientId: number
  ) => Promise<ImagingStudy>;
};

const fullName = (patient: PatientOption) =>
  `${patient.first_name} ${patient.last_name}`.trim();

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
          component: 'ImagingImportSummary',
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
        component: 'ImagingImportSummary',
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
              comboboxProps={{ withinPortal: true, zIndex: 3100 }}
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

interface ImagingImportSummaryProps {
  summary: Summary;
  /** The patient the files were imported into. */
  patientId: number | undefined;
  patientName: string;
  studyTitle: (_studyId: number) => string;
  onMoved: () => void;
  /** Shown under each study, e.g. a link to its viewer. */
  studyAction?: (_result: ImagingImportStudyResult) => ReactNode;
}

/** What a finished import added and skipped, with a way to move a mismatched study. */
const ImagingImportSummary = ({
  summary,
  patientId,
  patientName,
  studyTitle,
  onMoved,
  studyAction,
}: ImagingImportSummaryProps) => {
  const { t } = useTranslation(['imaging', 'shared']);
  const hasMismatch = summary.studies.some(item => item.patient_mismatch);
  const { targets, failed: targetsFailed } = useMoveTargets(
    patientId,
    hasMismatch
  );

  return (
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
            {t('import.duplicates', 'Already imported, skipped: {{number}}', {
              number: summary.duplicates_skipped,
            })}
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
          {t('import.nothingAdded', 'No new images were found in this upload.')}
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
              patientName={patientName}
              targets={targets}
              onMoved={onMoved}
            />
          )}
          {studyAction?.(result)}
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
    </>
  );
};

export default ImagingImportSummary;
