import { Badge, Checkbox, Group, Stack, Text } from '@mantine/core';
import { useTranslation } from 'react-i18next';
import { useDateFormat } from '../../../hooks/useDateFormat';
import { formatFileSize } from '../../../utils/helpers';
import { categoryLabelKey } from '../../settings/mcp/mcpAccess';
import type { ImagingAttachmentCandidate } from '../../../types/imaging';

interface AttachmentCandidateListProps {
  candidates: ImagingAttachmentCandidate[];
  selected: Set<number>;
  onToggle: (_fileId: number) => void;
  onToggleAll: () => void;
}

/** Attachments to choose from, each with the record it belongs to. */
const AttachmentCandidateList = ({
  candidates,
  selected,
  onToggle,
  onToggleAll,
}: AttachmentCandidateListProps) => {
  const { t } = useTranslation(['imaging', 'shared']);
  const { formatLongDate } = useDateFormat() as {
    formatLongDate: (_date: string) => string;
  };

  const recordLabel = (file: ImagingAttachmentCandidate) => {
    const type = t(categoryLabelKey(file.record_type), {
      defaultValue: file.record_type,
    });
    const parts = [
      file.record_name
        ? t('scan.recordLabel', '{{type}}: {{name}}', {
            type,
            name: file.record_name,
          })
        : type,
    ];
    if (file.record_date) parts.push(formatLongDate(file.record_date));
    if (file.file_size != null) parts.push(formatFileSize(file.file_size));
    return parts.join(' · ');
  };

  const allSelected = selected.size === candidates.length;

  return (
    <Stack gap="sm">
      {candidates.length > 1 && (
        <Checkbox
          label={t('scan.selectAll', 'Select all')}
          checked={allSelected}
          indeterminate={selected.size > 0 && !allSelected}
          onChange={onToggleAll}
        />
      )}
      {candidates.map(file => (
        <Checkbox
          key={file.file_id}
          checked={selected.has(file.file_id)}
          onChange={() => onToggle(file.file_id)}
          label={
            <Group gap="xs">
              <Text size="sm" fw={500}>
                {file.file_name}
              </Text>
              {file.imported && (
                <Badge size="sm" variant="light" color="gray">
                  {t('scan.imported', 'Already imported')}
                </Badge>
              )}
            </Group>
          }
          description={recordLabel(file)}
        />
      ))}
    </Stack>
  );
};

export default AttachmentCandidateList;
