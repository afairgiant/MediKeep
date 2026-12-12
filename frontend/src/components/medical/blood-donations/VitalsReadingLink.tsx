/**
 * VitalsReadingLink component
 * Button that opens the Vitals reading kept in step with a blood donation
 */

import { Button } from '@mantine/core';
import { IconHeartbeat } from '@tabler/icons-react';
import { useTranslation } from 'react-i18next';
import { useNavigate } from 'react-router-dom';

import { navigateToEntity } from '../../../utils/linkNavigation';

interface VitalsReadingLinkProps {
  readingId: number;
}

const VitalsReadingLink = ({ readingId }: VitalsReadingLinkProps) => {
  const { t } = useTranslation('medical');
  const navigate = useNavigate();

  return (
    <Button
      variant="light"
      leftSection={<IconHeartbeat size={16} aria-hidden="true" />}
      onClick={() => navigateToEntity('vitals', readingId, navigate)}
    >
      {t('bloodDonations.viewModal.viewInVitals', 'View in Vital Signs')}
    </Button>
  );
};

export default VitalsReadingLink;
