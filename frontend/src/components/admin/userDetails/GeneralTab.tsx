import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  Alert,
  Badge,
  Button,
  Divider,
  Select,
  Stack,
  Text,
  TextInput,
} from '@mantine/core';
import {
  IconAlertTriangle,
  IconTrash,
  IconUserCheck,
  IconUserCog,
  IconUserOff,
} from '@tabler/icons-react';
import { useDateFormat } from '../../../hooks/useDateFormat';
import { useFeatureFlags } from '../../../hooks/useFeatureFlags';
import { adminApiService } from '../../../services/api/adminApi';
import DetailRow from '../../shared/DetailRow';
import InlineConfirm from '../../shared/InlineConfirm';
import { asUtc } from './formatUtcDateTime';
import { ROLE_COLORS, roleLabel } from './roles';
import {
  USER_DIALOG_Z_INDEX,
  type AdminUser,
  type RunUserAction,
} from './types';

type Step = 'role' | 'status' | 'delete' | null;

interface GeneralTabProps {
  user: AdminUser;
  /** The admin is looking at their own account. */
  isSelf: boolean;
  busy: boolean;
  run: RunUserAction;
}

/**
 * Account details, role, status and deletion.
 *
 * Only the admin's own account can be the last administrator, since whoever
 * opens this is one too. Blocking these actions on it covers that rule.
 */
const GeneralTab = ({ user, isSelf, busy, run }: GeneralTabProps) => {
  const { t } = useTranslation(['admin', 'shared', 'common']);
  const { formatDateTime } = useDateFormat() as {
    formatDateTime: (_value: string, _options?: object) => string;
  };
  const { flags } = useFeatureFlags();
  const [step, setStep] = useState<Step>(null);
  const [newRole, setNewRole] = useState(user.role);
  const [confirmText, setConfirmText] = useState('');

  const active = user.is_active !== false;
  // What the open confirmation does; `active` flips before the step closes
  const [deactivating, setDeactivating] = useState(active);
  const name = { username: user.username };
  const roles = ['admin', 'user'].map(value => ({
    value,
    label: roleLabel(t, value),
  }));
  const roleChanged = newRole !== user.role;
  const when = (value: string) =>
    formatDateTime(asUtc(value), { includeTimezone: true });

  const open = (next: Step) => {
    setNewRole(user.role);
    setConfirmText('');
    setDeactivating(active);
    setStep(next);
  };
  const close = () => setStep(null);

  const changeRole = async () => {
    const ok = await run({
      action: () => adminApiService.changeUserRole(user.id, newRole),
      successKey: 'notifications:toasts.adminUsers.roleChanged',
      errorKey: 'notifications:toasts.adminUsers.roleChangeFailed',
      event: 'admin_user_role_change_failed',
      interpolation: name,
    });
    if (ok) close();
  };

  const toggleActive = async () => {
    const ok = await run({
      action: () => adminApiService.toggleUserActive(user.id, !active),
      successKey: active
        ? 'notifications:toasts.adminUsers.deactivated'
        : 'notifications:toasts.adminUsers.activated',
      errorKey: 'notifications:toasts.adminUsers.statusFailed',
      event: 'admin_user_status_change_failed',
      interpolation: name,
    });
    if (ok) close();
  };

  const deleteUser = () =>
    run({
      action: () => adminApiService.deleteUser(user.id),
      successKey: 'notifications:toasts.adminUsers.deleted',
      errorKey: 'notifications:toasts.adminUsers.deleteFailed',
      event: 'admin_user_delete_failed',
      interpolation: name,
      removesUser: true,
    });

  return (
    <Stack gap="sm">
      <DetailRow label={t('shared:labels.username')}>{user.username}</DetailRow>
      <DetailRow label={t('shared:labels.email')}>{user.email}</DetailRow>
      <DetailRow label={t('shared:fields.fullName')}>
        {user.full_name || '-'}
      </DetailRow>

      <DetailRow
        label={t('shared:labels.role')}
        note={isSelf ? t('users.roleModal.cannotRemoveOwnRole') : undefined}
        action={
          step !== 'role' && (
            <Button
              variant="default"
              leftSection={<IconUserCog size={16} />}
              onClick={() => open('role')}
              disabled={isSelf || busy}
            >
              {t('users.changeRole')}
            </Button>
          )
        }
      >
        <Badge color={ROLE_COLORS[user.role] || 'gray'} variant="light">
          {roleLabel(t, user.role)}
        </Badge>
      </DetailRow>
      {step === 'role' && (
        <InlineConfirm
          title={t('users.roleModal.title')}
          confirmLabel={t('common:buttons.save')}
          confirmDisabled={!roleChanged}
          busy={busy}
          onConfirm={() => void changeRole()}
          onCancel={close}
        >
          <Select
            label={t('shared:labels.role')}
            data={roles}
            value={newRole}
            onChange={value => setNewRole(value ?? user.role)}
            allowDeselect={false}
            // The list opens over the dialog, not behind it
            comboboxProps={{ zIndex: USER_DIALOG_Z_INDEX + 1 }}
          />
          {roleChanged && (newRole === 'admin' || user.role === 'admin') && (
            <Alert color="yellow" icon={<IconAlertTriangle size={16} />}>
              {newRole === 'admin'
                ? t('users.roleModal.grantAdmin')
                : t('users.roleModal.revokeAdmin')}
            </Alert>
          )}
        </InlineConfirm>
      )}

      <DetailRow
        label={t('shared:fields.status')}
        note={
          isSelf ? t('users.toggleActiveModal.cannotDeactivateSelf') : undefined
        }
        action={
          step !== 'status' && (
            <Button
              variant="default"
              leftSection={
                active ? <IconUserOff size={16} /> : <IconUserCheck size={16} />
              }
              onClick={() => open('status')}
              disabled={(isSelf && active) || busy}
            >
              {active ? t('users.deactivate') : t('users.activate')}
            </Button>
          )
        }
      >
        <Badge color={active ? 'green' : 'red'} variant="light">
          {active ? t('shared:labels.active') : t('shared:labels.inactive')}
        </Badge>
      </DetailRow>
      {step === 'status' && (
        <InlineConfirm
          title={
            deactivating
              ? t('users.toggleActiveModal.deactivateTitle')
              : t('users.toggleActiveModal.activateTitle')
          }
          message={
            deactivating
              ? t('users.toggleActiveModal.deactivateConfirm', name)
              : t('users.toggleActiveModal.activateConfirm', name)
          }
          confirmLabel={
            deactivating ? t('users.deactivate') : t('users.activate')
          }
          color={deactivating ? 'red' : 'green'}
          busy={busy}
          onConfirm={() => void toggleActive()}
          onCancel={close}
        >
          {deactivating && flags.mcp && (
            <Text>{t('users.mcpTokensRevoked')}</Text>
          )}
        </InlineConfirm>
      )}

      <DetailRow label={t('shared:labels.created')}>
        {user.created_at ? when(user.created_at) : '-'}
      </DetailRow>
      <DetailRow label={t('users.tableHeaders.lastLogin')}>
        {user.last_login_at ? when(user.last_login_at) : t('users.never')}
      </DetailRow>

      <Divider
        color="red"
        label={
          <Text size="sm" c="red" fw={600}>
            {t('users.dangerZone')}
          </Text>
        }
        labelPosition="left"
      />
      {step !== 'delete' ? (
        <Stack gap={4} align="flex-start">
          <Button
            color="red"
            variant="light"
            leftSection={<IconTrash size={16} />}
            onClick={() => open('delete')}
            disabled={isSelf || busy}
          >
            {t('users.deleteUser')}
          </Button>
          {isSelf && (
            <Text size="sm" c="dimmed">
              {t('users.deleteModal.cannotDeleteSelf')}
            </Text>
          )}
        </Stack>
      ) : (
        <InlineConfirm
          title={t('users.deleteModal.title')}
          message={t('users.deleteModal.warning')}
          confirmLabel={t('users.deleteUser')}
          confirmDisabled={confirmText !== user.username}
          color="red"
          busy={busy}
          onConfirm={() => void deleteUser()}
          onCancel={close}
        >
          <TextInput
            label={t('users.deleteModal.typeUsername', name)}
            value={confirmText}
            onChange={event => setConfirmText(event.currentTarget.value)}
            autoComplete="off"
          />
        </InlineConfirm>
      )}
    </Stack>
  );
};

export default GeneralTab;
