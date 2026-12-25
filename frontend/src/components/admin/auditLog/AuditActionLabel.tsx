import { Badge } from '@mantine/core';
import { useTranslation } from 'react-i18next';
import FailedSignInLabel from '../FailedSignInLabel';
import { ACTION_COLORS, auditActionLabel, type AuditEntry } from './auditEntry';

/** The badge naming what an entry did. */
const AuditActionLabel = ({ entry }: { entry: AuditEntry }) => {
  const { t } = useTranslation('admin');
  if (entry.action === 'login_failed') {
    // The reason goes below, so it cannot squeeze the badge out of sight
    return <FailedSignInLabel reason={entry.failure_reason} wrap />;
  }
  return (
    <Badge
      variant="light"
      color={ACTION_COLORS[entry.action] || 'gray'}
      size="sm"
    >
      {auditActionLabel(t, entry.action)}
    </Badge>
  );
};

export default AuditActionLabel;
