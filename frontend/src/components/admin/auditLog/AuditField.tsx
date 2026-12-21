import type { ReactNode } from 'react';
import { Text } from '@mantine/core';

interface AuditFieldProps {
  label: string;
  children: ReactNode;
}

/** A labelled value in the audit record dialog. */
const AuditField = ({ label, children }: AuditFieldProps) => (
  <div>
    <Text fw={600} size="sm" c="dimmed">
      {label}
    </Text>
    {children}
  </div>
);

export default AuditField;
