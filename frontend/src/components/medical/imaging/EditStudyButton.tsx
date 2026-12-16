import { Button } from '@mantine/core';
import { IconEdit } from '@tabler/icons-react';
import { useTranslation } from 'react-i18next';

interface EditStudyButtonProps {
  studyId: number;
  onEdit: (_studyId: number) => void;
  loading: boolean;
}

/** Opens a study's edit dialog from an import summary. */
const EditStudyButton = ({
  studyId,
  onEdit,
  loading,
}: EditStudyButtonProps) => {
  const { t } = useTranslation('shared');
  return (
    <Button
      size="xs"
      variant="default"
      loading={loading}
      onClick={() => onEdit(studyId)}
      leftSection={<IconEdit size={14} aria-hidden="true" />}
    >
      {t('buttons.edit', 'Edit')}
    </Button>
  );
};

export default EditStudyButton;
