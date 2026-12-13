/**
 * BloodDonationSource component
 * Marks a Vitals reading that comes from a blood donation and opens that donation
 */

import { Badge } from '@mantine/core';
import { IconDroplet } from '@tabler/icons-react';
import { useTranslation } from 'react-i18next';
import { useNavigate } from 'react-router-dom';

import { navigateToEntity } from '../../../utils/linkNavigation';

interface BloodDonationSourceProps {
  donationId: number;
}

const BloodDonationSource = ({ donationId }: BloodDonationSourceProps) => {
  const { t } = useTranslation('vitals');
  const navigate = useNavigate();
  const openLabel = t(
    'fromBloodDonation.open',
    'Open the blood donation this reading comes from'
  );

  return (
    <Badge
      component="button"
      type="button"
      variant="light"
      color="red"
      size="sm"
      leftSection={<IconDroplet size={12} />}
      style={{ cursor: 'pointer' }}
      title={openLabel}
      aria-label={openLabel}
      onClick={event => {
        event.stopPropagation();
        navigateToEntity('blood_donation', donationId, navigate);
      }}
    >
      {t('fromBloodDonation.label', 'Blood donation')}
    </Badge>
  );
};

export default BloodDonationSource;
