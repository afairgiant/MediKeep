import type { ComponentType, ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import BaseMedicalCardJs from '../base/BaseMedicalCard';
import OpenViewerButton from './OpenViewerButton';
import { useDateFormat } from '../../../hooks/useDateFormat';
import { formatFileSize } from '../../../utils/helpers';
import logger from '../../../services/logger';
import {
  getModalityColor,
  getModalityLabel,
  getStudyTitle,
} from '../../../constants/imagingConstants';
import type { ImagingStudy } from '../../../types/imaging';

// BaseMedicalCard is untyped JS; this declares the props this card passes
const BaseMedicalCard = BaseMedicalCardJs as unknown as ComponentType<{
  title: string;
  subtitle: string;
  badges: { label: string; color: string }[];
  fields: { label: string; value: string | null }[];
  notes: string | null;
  tags: string[];
  onView: () => void;
  onEdit: () => void;
  onDelete: () => void;
  disableActions: boolean;
  disableActionsTooltip?: string;
  onError: (_error: Error) => void;
  actions?: ReactNode;
}>;

interface ImagingStudyCardProps {
  study: ImagingStudy;
  onView: (_study: ImagingStudy) => void;
  onEdit: (_study: ImagingStudy) => void;
  onDelete: (_studyId: number) => void;
  disableActions?: boolean;
  disableActionsTooltip?: string;
}

const ImagingStudyCard = ({
  study,
  onView,
  onEdit,
  onDelete,
  disableActions = false,
  disableActionsTooltip,
}: ImagingStudyCardProps) => {
  const { t } = useTranslation(['imaging', 'shared']);
  const { formatLongDate } = useDateFormat() as {
    formatLongDate: (_date: string) => string;
  };

  const handleError = (error: Error) => {
    logger.error('imaging_study_card_error', {
      message: 'Error in ImagingStudyCard',
      studyId: study.id,
      error: error.message,
      component: 'ImagingStudyCard',
    });
  };

  const fields = [
    { label: t('fields.bodyPart', 'Body Part'), value: study.body_part },
    {
      label: t('fields.institution', 'Institution'),
      value: study.institution_name,
    },
    { label: t('fields.series', 'Series'), value: String(study.series_count) },
    {
      label: t('fields.images', 'Images'),
      value: String(study.instance_count),
    },
    {
      label: t('fields.size', 'Size'),
      value: formatFileSize(study.total_size),
    },
  ].filter(field => field.value);

  return (
    <BaseMedicalCard
      title={getStudyTitle(study, t)}
      subtitle={
        study.study_date
          ? formatLongDate(study.study_date)
          : t('shared:labels.notSpecified', 'Not specified')
      }
      badges={(study.modalities ?? []).map(code => ({
        label: getModalityLabel(code, t),
        color: getModalityColor(code),
      }))}
      fields={fields}
      notes={study.notes}
      tags={study.tags ?? []}
      onView={() => onView(study)}
      onEdit={() => onEdit(study)}
      onDelete={() => onDelete(study.id)}
      disableActions={disableActions}
      disableActionsTooltip={disableActionsTooltip}
      onError={handleError}
      actions={
        <OpenViewerButton studyId={study.id} variant="filled" size="xs" />
      }
    />
  );
};

export default ImagingStudyCard;
