import { useCallback, useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  Alert,
  Button,
  Center,
  Group,
  Loader,
  Modal,
  Tabs,
  Text,
} from '@mantine/core';
import {
  IconAlertCircle,
  IconHistory,
  IconInfoCircle,
  IconShieldLock,
} from '@tabler/icons-react';
import { useAuth } from '../../contexts/AuthContext';
import { useResponsive } from '../../hooks/useResponsive';
import { adminApiService } from '../../services/api/adminApi';
import logger from '../../services/logger';
import { notifyError, notifySuccess } from '../../utils/notifyTranslated';
import GeneralTab from './userDetails/GeneralTab';
import LoginHistoryTab from './userDetails/LoginHistoryTab';
import SecurityTab from './userDetails/SecurityTab';
import {
  USER_DIALOG_Z_INDEX,
  type AdminUser,
  type RunUserAction,
  type UserDialogTab,
  type UserSecurity,
} from './userDetails/types';

const NO_SECURITY_STATE: UserSecurity = {
  totp_enabled: false,
  backup_codes_remaining: 0,
  sign_in_locked: false,
};

interface Details {
  loading: boolean;
  user: AdminUser | null;
  security: UserSecurity;
  securityFailed: boolean;
}

interface UserDetailsDialogProps {
  userId: number;
  tab: UserDialogTab;
  onTabChange: (_tab: UserDialogTab) => void;
  onClose: () => void;
  /** An action ran, so lists showing this user are out of date. */
  onChanged: () => void;
}

/**
 * Everything an admin can see and do about one user. Loads the user itself, so
 * any admin page can open it. Give it `key={userId}`.
 */
const UserDetailsDialog = ({
  userId,
  tab,
  onTabChange,
  onClose,
  onChanged,
}: UserDetailsDialogProps) => {
  const { t } = useTranslation(['admin', 'shared']);
  const { user: currentUser } = useAuth() as { user: { id: number } | null };
  const { isMobile } = useResponsive() as { isMobile: boolean };
  const [busy, setBusy] = useState(false);
  // Counts the actions run, so sections that load their own data reload it
  const [revision, setRevision] = useState(0);
  // Back can close the dialog while an action is still running
  const open = useRef(true);
  useEffect(() => {
    open.current = true;
    return () => {
      open.current = false;
    };
  }, []);
  const [details, setDetails] = useState<Details>({
    loading: true,
    user: null,
    security: NO_SECURITY_STATE,
    securityFailed: false,
  });

  const load = useCallback(async () => {
    const [userResult, securityResult] = await Promise.allSettled([
      adminApiService.getModelRecord('user', userId),
      adminApiService.getSecuritySummary(),
    ]);
    for (const result of [userResult, securityResult]) {
      if (result.status === 'rejected') {
        logger.error('admin_user_details_load_failed', {
          component: 'UserDetailsDialog',
          userId,
          error: (result.reason as Error)?.message,
        });
      }
    }
    const record =
      userResult.status === 'fulfilled'
        ? (userResult.value as AdminUser)
        : null;
    const summary: any =
      securityResult.status === 'fulfilled' ? securityResult.value : null;
    setDetails({
      loading: false,
      user: record,
      security: summary?.data?.[userId] || NO_SECURITY_STATE,
      securityFailed: securityResult.status === 'rejected',
    });
  }, [userId]);

  useEffect(() => {
    void load();
  }, [load]);

  const retry = () => {
    setDetails(previous => ({ ...previous, loading: true }));
    void load();
  };

  const run: RunUserAction = async ({
    action,
    successKey,
    errorKey,
    event,
    interpolation,
    removesUser,
  }) => {
    setBusy(true);
    let ok = false;
    try {
      await action();
      ok = true;
      notifySuccess(successKey, { interpolation });
    } catch (error) {
      logger.error(event, {
        component: 'UserDetailsDialog',
        userId,
        error: (error as Error)?.message,
      });
      notifyError(typeof errorKey === 'function' ? errorKey() : errorKey, {
        interpolation,
      });
    }
    onChanged();
    setRevision(value => value + 1);
    if (ok && removesUser) {
      // Closing an already closed dialog would leave the page behind it
      if (open.current) onClose();
      return ok;
    }
    // Also after a failure, which may have done part of the work
    await load();
    setBusy(false);
    return ok;
  };

  const { user, loading, security, securityFailed } = details;

  const body = () => {
    if (loading) {
      return (
        <Center py="xl">
          <Loader />
        </Center>
      );
    }
    if (!user) {
      return (
        <Alert color="red" icon={<IconAlertCircle size={16} />}>
          <Group justify="space-between">
            <Text>{t('users.detailsDialog.loadFailed')}</Text>
            <Button variant="default" onClick={retry}>
              {t('shared:labels.retry')}
            </Button>
          </Group>
        </Alert>
      );
    }
    return (
      <Tabs
        value={tab}
        onChange={value => {
          if (value && !busy) onTabChange(value as UserDialogTab);
        }}
        // A tab left behind forgets its unconfirmed step and typed password
        keepMounted={false}
      >
        <Tabs.List>
          <Tabs.Tab value="general" leftSection={<IconInfoCircle size={16} />}>
            {t('users.tabs.general')}
          </Tabs.Tab>
          <Tabs.Tab value="security" leftSection={<IconShieldLock size={16} />}>
            {t('users.tabs.security')}
          </Tabs.Tab>
          <Tabs.Tab value="history" leftSection={<IconHistory size={16} />}>
            {t('users.loginHistory')}
          </Tabs.Tab>
        </Tabs.List>
        <Tabs.Panel value="general" pt="md">
          <GeneralTab
            user={user}
            isSelf={user.id === currentUser?.id}
            busy={busy}
            run={run}
          />
        </Tabs.Panel>
        <Tabs.Panel value="security" pt="md">
          <SecurityTab
            user={user}
            security={security}
            securityFailed={securityFailed}
            busy={busy}
            run={run}
            revision={revision}
          />
        </Tabs.Panel>
        <Tabs.Panel value="history" pt="md">
          <LoginHistoryTab userId={user.id} />
        </Tabs.Panel>
      </Tabs>
    );
  };

  // Built like the record view panels, so the two look alike
  return (
    <Modal
      opened
      onClose={() => {
        if (!busy) onClose();
      }}
      closeOnEscape={!busy}
      title={
        user?.full_name || user?.username || t('users.detailsDialog.title')
      }
      size="xl"
      centered
      fullScreen={isMobile}
      zIndex={USER_DIALOG_Z_INDEX}
      closeButtonProps={{ 'aria-label': t('shared:labels.close') }}
    >
      {body()}
    </Modal>
  );
};

export default UserDetailsDialog;
