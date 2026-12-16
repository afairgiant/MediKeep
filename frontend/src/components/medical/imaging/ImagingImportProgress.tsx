import { Progress, Stack, Text } from '@mantine/core';
import { useTranslation } from 'react-i18next';
import type { ImagingImportJob } from '../../../types/imaging';

const percent = (part: number, whole: number) =>
  whole > 0 ? Math.min(100, Math.round((part / whole) * 100)) : 0;

/** Progress of an import job the server is working on. */
const ImagingImportProgress = ({ job }: { job: ImagingImportJob | null }) => {
  const { t } = useTranslation('imaging');
  const counting = !!job && job.total_files > 0;
  return (
    <Stack gap="xs">
      <Text size="sm">
        {counting
          ? t('import.processing', 'Reading files: {{done}} of {{total}}', {
              done: job.processed_files,
              total: job.total_files,
            })
          : t('import.queued', 'Preparing the import...')}
      </Text>
      <Progress
        value={counting ? percent(job.processed_files, job.total_files) : 100}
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
  );
};

export default ImagingImportProgress;
