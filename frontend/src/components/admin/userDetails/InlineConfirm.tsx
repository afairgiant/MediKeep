import { useEffect, useId, useRef, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { Button, Group, Paper, Stack, Text } from '@mantine/core';

interface InlineConfirmProps {
  title: string;
  message?: string;
  confirmLabel: string;
  color?: string;
  confirmDisabled?: boolean;
  busy: boolean;
  onConfirm: () => void;
  onCancel: () => void;
  children?: ReactNode;
}

/**
 * A confirmation shown inside the dialog rather than as a second modal: Escape
 * would close both at once.
 */
const InlineConfirm = ({
  title,
  message,
  confirmLabel,
  color,
  confirmDisabled = false,
  busy,
  onConfirm,
  onCancel,
  children,
}: InlineConfirmProps) => {
  const { t } = useTranslation(['shared']);
  const titleId = useId();
  const panel = useRef<HTMLDivElement>(null);

  // The button that opened the step is gone, so focus moves here
  useEffect(() => {
    panel.current?.focus();
  }, []);

  return (
    <Paper
      ref={panel}
      withBorder
      p="sm"
      radius="md"
      tabIndex={-1}
      role="group"
      aria-labelledby={titleId}
    >
      <Stack gap="sm">
        <Text id={titleId} fw={600}>
          {title}
        </Text>
        {message && <Text>{message}</Text>}
        {children}
        <Group justify="flex-end">
          <Button variant="default" onClick={onCancel} disabled={busy}>
            {t('shared:fields.cancel')}
          </Button>
          <Button
            // Rebuilt when usable, with white text: see the token wizard's Next
            key={confirmDisabled ? 'inactive' : 'active'}
            c={confirmDisabled ? undefined : 'white'}
            color={color}
            disabled={confirmDisabled}
            loading={busy}
            onClick={onConfirm}
          >
            {confirmLabel}
          </Button>
        </Group>
      </Stack>
    </Paper>
  );
};

export default InlineConfirm;
