import { useTranslation } from 'react-i18next';
import { Button, Group, Modal, Stack, Text } from '@mantine/core';
import type { McpBulkTarget } from '../../../services/api/mcpAdminApi';

export type McpBulkAction = 'allow' | 'disallow' | 'revoke';

export interface McpPendingAction {
  action: McpBulkAction;
  target: McpBulkTarget;
}

interface McpBulkConfirmProps {
  pending: McpPendingAction;
  busy: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}

/** Confirms an action on several users, or on all of them, saying what it does. */
const McpBulkConfirm = ({
  pending,
  busy,
  onConfirm,
  onCancel,
}: McpBulkConfirmProps) => {
  const { t } = useTranslation(['admin', 'shared']);
  const { action, target } = pending;
  const all = 'all' in target;
  const label = all
    ? t(`mcp.users.allActions.${action}`)
    : t(`mcp.users.actions.${action}`);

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
          {all
            ? t(`mcp.users.confirm.${action}All`)
            : // Allowing selected users is not confirmed, so has no wording
              t(`mcp.users.confirm.${action as 'disallow' | 'revoke'}`, {
                count: target.user_ids.length,
              })}
        </Text>
        <Group justify="flex-end">
          <Button variant="default" onClick={onCancel} disabled={busy}>
            {t('shared:fields.cancel')}
          </Button>
          <Button
            color={action === 'allow' ? undefined : 'red'}
            loading={busy}
            onClick={onConfirm}
          >
            {label}
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
};

export default McpBulkConfirm;
