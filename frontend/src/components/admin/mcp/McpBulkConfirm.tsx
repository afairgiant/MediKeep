import { useTranslation } from 'react-i18next';
import { Button, Group, Modal, Stack, Text } from '@mantine/core';

export type McpBulkAction = 'allow' | 'disallow' | 'revoke';

// Allowing is not confirmed
export interface McpPendingAction {
  action: Exclude<McpBulkAction, 'allow'>;
  user_ids: number[];
}

interface McpBulkConfirmProps {
  pending: McpPendingAction;
  busy: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}

/** Confirms an action on the selected users, saying what it does. */
const McpBulkConfirm = ({
  pending,
  busy,
  onConfirm,
  onCancel,
}: McpBulkConfirmProps) => {
  const { t } = useTranslation(['admin', 'shared']);
  const { action, user_ids } = pending;
  const label = t(`mcp.users.actions.${action}`);

  return (
    <Modal
      opened
      onClose={() => {
        if (!busy) onCancel();
      }}
      closeOnEscape={!busy}
      title={label}
      centered
      // Above the admin sidebar
      zIndex={2000}
    >
      <Stack>
        <Text>
          {t(`mcp.users.confirm.${action}`, { count: user_ids.length })}
        </Text>
        <Group justify="flex-end">
          <Button variant="default" onClick={onCancel} disabled={busy}>
            {t('shared:fields.cancel')}
          </Button>
          <Button color="red" loading={busy} onClick={onConfirm}>
            {label}
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
};

export default McpBulkConfirm;
