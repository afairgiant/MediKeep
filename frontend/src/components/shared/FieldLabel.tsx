import type { ReactNode } from 'react';
import { Text, type MantineSpacing } from '@mantine/core';

interface FieldLabelProps {
  children: ReactNode;
  mb?: MantineSpacing;
}

/** The header above a field's value in the record view panels. */
const FieldLabel = ({ children, mb }: FieldLabelProps) => (
  <Text fw={600} size="sm" c="dimmed" mb={mb}>
    {children}
  </Text>
);

export default FieldLabel;
