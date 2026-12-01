import type { ReactNode } from 'react';
import { Box, Group, Text } from '@mantine/core';

interface DetailRowProps {
  label: string;
  children?: ReactNode;
  /** A button that changes this value. */
  action?: ReactNode;
  /** Why the action is unavailable. */
  note?: string;
}

/** One labelled value of a user, with the action that changes it. */
const DetailRow = ({ label, children, action, note }: DetailRowProps) => (
  <Group justify="space-between" align="flex-start" wrap="wrap" gap="xs">
    <Box style={{ flex: 1, minWidth: 160 }}>
      {/* As the field headers in the record view panels */}
      <Text fw={600} size="sm" c="dimmed">
        {label}
      </Text>
      <Box mt={2} style={{ overflowWrap: 'anywhere' }}>
        {children}
      </Box>
      {note && (
        <Text size="sm" c="dimmed">
          {note}
        </Text>
      )}
    </Box>
    {action}
  </Group>
);

export default DetailRow;
