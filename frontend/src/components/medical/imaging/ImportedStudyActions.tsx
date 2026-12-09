import { Group } from '@mantine/core';
import EditStudyButton from './EditStudyButton';
import OpenViewerButton from './OpenViewerButton';
import type { ImagingImportStudyResult } from '../../../types/imaging';

interface ImportedStudyActionsProps {
  result: ImagingImportStudyResult;
  onEdit: (_studyId: number) => void;
  /** The study whose edit dialog is loading, if any. */
  loadingStudyId: number | null;
  showViewer?: boolean;
}

/** Opens an imported study in the viewer, and in its edit dialog when the import made it. */
const ImportedStudyActions = ({
  result,
  onEdit,
  loadingStudyId,
  showViewer = true,
}: ImportedStudyActionsProps) => (
  <Group>
    {showViewer && <OpenViewerButton studyId={result.study_id} size="xs" />}
    {result.created && (
      <EditStudyButton
        studyId={result.study_id}
        onEdit={onEdit}
        loading={loadingStudyId === result.study_id}
      />
    )}
  </Group>
);

export default ImportedStudyActions;
