import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  Alert,
  Badge,
  Button,
  Checkbox,
  PasswordInput,
  Stack,
  Text,
} from '@mantine/core';
import {
  IconAlertTriangle,
  IconInfoCircle,
  IconKey,
  IconLockOpen,
  IconShieldOff,
} from '@tabler/icons-react';
import { useFeatureFlags } from '../../../hooks/useFeatureFlags';
import { adminApiService } from '../../../services/api/adminApi';
import DetailRow from '../../shared/DetailRow';
import InlineConfirm from '../../shared/InlineConfirm';
import McpSection from './McpSection';
import type { AdminUser, RunUserAction, UserSecurity } from './types';

type Step = 'password' | 'twoFactor' | null;

const AUTH_LABEL_KEYS = {
  local: 'users.authFilter.local',
  sso: 'users.authFilter.sso',
  hybrid: 'users.authFilter.hybrid',
} as const;

const hasLabel = (method: string): method is keyof typeof AUTH_LABEL_KEYS =>
  Object.prototype.hasOwnProperty.call(AUTH_LABEL_KEYS, method);

/** What the server accepts, so the admin is not left with a bare failure. */
const isAcceptablePassword = (value: string): boolean =>
  value.length >= 6 && /\p{L}/u.test(value) && /\p{Nd}/u.test(value);

interface SecurityTabProps {
  user: AdminUser;
  security: UserSecurity;
  /** Two-factor and lockout state is unknown, which is not the same as off. */
  securityFailed: boolean;
  busy: boolean;
  run: RunUserAction;
  revision: number;
}

/** Sign-in method, password, two-factor and lockout. */
const SecurityTab = ({
  user,
  security,
  securityFailed,
  busy,
  run,
  revision,
}: SecurityTabProps) => {
  const { t } = useTranslation(['admin', 'shared']);
  const { flags } = useFeatureFlags();
  const [revokeMcp, setRevokeMcp] = useState(true);
  const [step, setStep] = useState<Step>(null);
  const [password, setPassword] = useState('');
  const [forceChange, setForceChange] = useState(true);

  const name = { username: user.username };
  const method = user.auth_method || 'local';
  const methodLabel = hasLabel(method) ? t(AUTH_LABEL_KEYS[method]) : method;

  const open = (next: Step) => {
    setPassword('');
    setForceChange(true);
    setRevokeMcp(true);
    setStep(next);
  };
  const close = () => {
    setPassword('');
    setStep(null);
  };

  const resetPassword = async () => {
    let passwordWasReset = false;
    const ok = await run({
      action: async () => {
        // This order matters: the reset turns an SSO account into a hybrid
        // one, and only then may a password change be required of it
        await adminApiService.adminResetPassword(user.id, password);
        passwordWasReset = true;
        if (forceChange) {
          await adminApiService.updateModelRecord('user', user.id, {
            must_change_password: true,
          });
        }
      },
      successKey: 'notifications:toasts.adminUsers.passwordReset',
      errorKey: () =>
        passwordWasReset
          ? 'notifications:toasts.adminUsers.forceChangeFailed'
          : 'notifications:toasts.adminUsers.passwordResetFailed',
      event: 'admin_user_password_reset_failed',
      interpolation: name,
    });
    if (ok || passwordWasReset) close();
  };

  const resetTwoFactor = async () => {
    const ok = await run({
      // With the feature off there is no choice to make, and no token to keep
      action: () =>
        adminApiService.resetUserTwoFactor(user.id, !flags.mcp || revokeMcp),
      successKey: 'notifications:toasts.security.twoFactorResetByAdmin',
      errorKey: 'notifications:toasts.security.twoFactorResetFailed',
      event: 'admin_two_factor_reset_failed',
      interpolation: name,
    });
    if (ok) close();
  };

  const clearLockout = () =>
    run({
      action: () => adminApiService.clearSignInLockout(user.id),
      successKey: 'notifications:toasts.security.lockoutCleared',
      errorKey: 'notifications:toasts.security.lockoutClearFailed',
      event: 'user_lockout_clear_failed',
      interpolation: name,
    });

  return (
    <Stack gap="sm">
      <DetailRow label={t('users.signInMethod')}>
        {user.sso_provider
          ? `${methodLabel} (${user.sso_provider})`
          : methodLabel}
      </DetailRow>

      <DetailRow
        label={t('shared:labels.password')}
        action={
          step !== 'password' && (
            <Button
              variant="default"
              leftSection={<IconKey size={16} />}
              onClick={() => open('password')}
              disabled={busy}
            >
              {t('shared:labels.resetPassword')}
            </Button>
          )
        }
      />
      {step === 'password' && (
        <InlineConfirm
          title={t('shared:labels.resetPassword')}
          confirmLabel={t('shared:labels.resetPassword')}
          confirmDisabled={!isAcceptablePassword(password)}
          busy={busy}
          onConfirm={() => void resetPassword()}
          onCancel={close}
        >
          {method === 'sso' && (
            <Alert color="blue" icon={<IconInfoCircle size={16} />}>
              {t('users.passwordModal.ssoWarning', {
                provider: user.sso_provider ?? '',
              })}
            </Alert>
          )}
          <PasswordInput
            label={t('users.passwordModal.newPassword')}
            description={t('users.passwordModal.passwordDescription')}
            value={password}
            onChange={event => setPassword(event.currentTarget.value)}
            autoComplete="new-password"
          />
          <Checkbox
            label={t('users.passwordModal.forceChange')}
            checked={forceChange}
            onChange={event => setForceChange(event.currentTarget.checked)}
          />
          {flags.mcp && <Text>{t('users.mcpTokensRevoked')}</Text>}
        </InlineConfirm>
      )}

      {securityFailed ? (
        <Alert color="yellow" icon={<IconAlertTriangle size={16} />}>
          {t('users.securityLoadFailed')}
        </Alert>
      ) : (
        <>
          <DetailRow
            label={t('users.twoFactor.label')}
            note={
              security.totp_enabled
                ? t('users.twoFactor.codesLeft', {
                    count: security.backup_codes_remaining,
                  })
                : undefined
            }
            action={
              security.totp_enabled &&
              step !== 'twoFactor' && (
                <Button
                  variant="default"
                  leftSection={<IconShieldOff size={16} />}
                  onClick={() => open('twoFactor')}
                  disabled={busy}
                >
                  {t('users.resetTwoFactor')}
                </Button>
              )
            }
          >
            {security.totp_enabled ? (
              <Badge color="green" variant="light">
                {t('users.twoFactor.on')}
              </Badge>
            ) : (
              t('users.twoFactor.off')
            )}
          </DetailRow>
          {step === 'twoFactor' && (
            <InlineConfirm
              title={t('users.resetTwoFactorModal.title')}
              message={t('users.resetTwoFactorModal.body', name)}
              confirmLabel={t('users.resetTwoFactor')}
              color="orange"
              busy={busy}
              onConfirm={() => void resetTwoFactor()}
              onCancel={close}
            >
              <Text c="dimmed">{t('users.resetTwoFactorModal.hint')}</Text>
              {flags.mcp && (
                <Checkbox
                  label={t('users.resetTwoFactorModal.revokeMcp')}
                  checked={revokeMcp}
                  onChange={event => setRevokeMcp(event.currentTarget.checked)}
                />
              )}
            </InlineConfirm>
          )}

          <DetailRow
            label={t('users.lockout.label')}
            action={
              security.sign_in_locked && (
                <Button
                  variant="default"
                  leftSection={<IconLockOpen size={16} />}
                  onClick={() => void clearLockout()}
                  disabled={busy}
                >
                  {t('users.clearLockout')}
                </Button>
              )
            }
          >
            {security.sign_in_locked ? (
              <Badge color="red" variant="light">
                {t('users.twoFactor.locked')}
              </Badge>
            ) : (
              t('users.lockout.none')
            )}
          </DetailRow>
        </>
      )}

      {flags.mcp && (
        <McpSection user={user} busy={busy} run={run} revision={revision} />
      )}
    </Stack>
  );
};

export default SecurityTab;
