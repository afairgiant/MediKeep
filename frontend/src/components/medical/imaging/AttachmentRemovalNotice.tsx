import { Alert, Text } from '@mantine/core';
import { useTranslation } from 'react-i18next';

/** What became of an attachment once its images were in: removed only when asked. */
export type AttachmentRemoval =
  | 'none'
  | 'removing'
  | 'removed'
  | 'failed'
  | 'kept';

/** Says whether an imported attachment was removed, or why it was kept. */
const AttachmentRemovalNotice = ({
  removal,
}: {
  removal: AttachmentRemoval;
}) => {
  const { t } = useTranslation('imaging');

  switch (removal) {
    case 'removing':
      return (
        <Text size="sm" c="dimmed">
          {t('convert.removing', 'Removing the attachment...')}
        </Text>
      );
    case 'removed':
      return (
        <Text size="sm" c="dimmed">
          {t('convert.removed', 'The attachment was removed.')}
        </Text>
      );
    case 'kept':
      return (
        <Alert color="yellow" variant="light">
          {t(
            'convert.keptFailed',
            "Some files in the attachment couldn't be imported, so it was kept."
          )}
        </Alert>
      );
    case 'failed':
      return (
        <Alert color="yellow" variant="light">
          {t(
            'convert.removeFailed',
            "The images were imported, but the attachment couldn't be removed. You can delete it from the record."
          )}
        </Alert>
      );
    default:
      return null;
  }
};

export default AttachmentRemovalNotice;
