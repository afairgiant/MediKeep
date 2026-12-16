import { Alert, Badge, Divider, Group, Stack, Text } from '@mantine/core';
import { useTranslation } from 'react-i18next';
import ImagingImportProgress from './ImagingImportProgress';
import ImagingImportSummary from './ImagingImportSummary';
import AttachmentRemovalNotice from './AttachmentRemovalNotice';
import ImportedStudyActions from './ImportedStudyActions';
import { importErrorMessage } from './importErrorMessage';
import type { BatchItem, BatchItemStatus } from './useAttachmentBatchImport';

const STATUS_COLORS: Record<BatchItemStatus, string> = {
  waiting: 'gray',
  starting: 'blue',
  importing: 'blue',
  completed: 'green',
  failed: 'red',
  stopped: 'gray',
};

interface AttachmentBatchResultsProps {
  items: BatchItem[];
  patientId: number | undefined;
  patientName: string;
  studyTitle: (_studyId: number) => string;
  onMoved: () => void;
  onEditStudy: (_studyId: number) => void;
  loadingStudyId: number | null;
  /** Leaving the page would stop the run, so the viewer links wait for it. */
  running: boolean;
}

/** Each attachment of a run: its progress, then what its import added. */
const AttachmentBatchResults = ({
  items,
  patientId,
  patientName,
  studyTitle,
  onMoved,
  onEditStudy,
  loadingStudyId,
  running,
}: AttachmentBatchResultsProps) => {
  const { t } = useTranslation(['imaging', 'shared']);

  const statusLabel = (status: BatchItemStatus) =>
    ({
      waiting: t('scan.status.waiting', 'Waiting'),
      starting: t('scan.status.importing', 'Importing'),
      importing: t('scan.status.importing', 'Importing'),
      completed: t('scan.status.completed', 'Done'),
      failed: t('scan.status.failed', 'Failed'),
      stopped: t('scan.status.stopped', 'Not imported'),
    })[status];

  return (
    <Stack gap="md">
      {items.map((item, index) => (
        <Stack key={item.file.file_id} gap="xs">
          {index > 0 && <Divider />}
          <Group gap="xs">
            <Text size="sm" fw={600}>
              {item.file.file_name}
            </Text>
            <Badge size="sm" variant="light" color={STATUS_COLORS[item.status]}>
              {statusLabel(item.status)}
            </Badge>
          </Group>

          {item.status === 'starting' && (
            <Text size="sm" c="dimmed">
              {t('convert.fetching', 'Getting the file ready...')}
            </Text>
          )}
          {item.status === 'importing' && (
            <ImagingImportProgress job={item.job} />
          )}
          {item.status === 'failed' && item.error && (
            <Alert color="red" variant="light">
              {importErrorMessage(item.error, t)}
            </Alert>
          )}

          {item.status === 'completed' && item.job?.summary && (
            <ImagingImportSummary
              summary={item.job.summary}
              patientId={item.job.patient_id ?? patientId}
              patientName={patientName}
              studyTitle={studyTitle}
              onMoved={onMoved}
              studyAction={result => (
                <ImportedStudyActions
                  result={result}
                  onEdit={onEditStudy}
                  loadingStudyId={loadingStudyId}
                  showViewer={!running}
                />
              )}
            />
          )}

          <AttachmentRemovalNotice removal={item.removal} />
        </Stack>
      ))}
    </Stack>
  );
};

export default AttachmentBatchResults;
