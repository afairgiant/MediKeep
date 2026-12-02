import { Button, type ButtonProps } from '@mantine/core';
import { IconPhoto } from '@tabler/icons-react';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router-dom';
import { getImagingViewerPath } from '../../../constants/imagingConstants';

interface OpenViewerButtonProps extends Pick<ButtonProps, 'size' | 'variant'> {
  studyId: number;
}

/** A link to the study's viewer page, styled as a button. */
const OpenViewerButton = ({
  studyId,
  size,
  variant,
}: OpenViewerButtonProps) => {
  const { t } = useTranslation('imaging');
  return (
    <Button
      component={Link}
      to={getImagingViewerPath(studyId)}
      size={size}
      variant={variant}
      leftSection={
        <IconPhoto size={size === 'xs' ? 14 : 16} aria-hidden="true" />
      }
    >
      {t('viewer.open', 'Open Viewer')}
    </Button>
  );
};

export default OpenViewerButton;
