import { useTranslation } from 'react-i18next';
import { Button, PasswordInput, Stack, Text, TextInput } from '@mantine/core';
import type { McpReauthRequirement } from '../../../services/api/mcpApi';

interface McpReauthFieldsProps {
  requirement: McpReauthRequirement;
  password: string;
  code: string;
  onPasswordChange: (_value: string) => void;
  onCodeChange: (_value: string) => void;
  /** The server wants a newer sign-in than this session's. */
  needsSignIn: boolean;
  onSignInAgain: () => void;
  signingIn: boolean;
  disabled?: boolean;
}

/** What a change that widens access asks for: the password and code, or a new sign-in. */
const McpReauthFields = ({
  requirement,
  password,
  code,
  onPasswordChange,
  onCodeChange,
  needsSignIn,
  onSignInAgain,
  signingIn,
  disabled = false,
}: McpReauthFieldsProps) => {
  const { t } = useTranslation('settings');

  if (requirement.method === 'recent_sign_in') {
    return (
      <Stack gap="sm">
        <Text size="sm">{t('mcp.reauth.recentSignIn')}</Text>
        {needsSignIn && (
          <Button
            variant="light"
            onClick={onSignInAgain}
            loading={signingIn}
            disabled={disabled}
          >
            {t('mcp.reauth.signInAgain')}
          </Button>
        )}
      </Stack>
    );
  }

  return (
    <Stack gap="sm">
      <PasswordInput
        label={t('security.password.currentPassword')}
        value={password}
        onChange={e => onPasswordChange(e.currentTarget.value)}
        autoComplete="current-password"
        required
        disabled={disabled}
      />
      {requirement.code_required && (
        <TextInput
          label={t('security.twoFactor.confirmIdentity.codeLabel')}
          description={t('security.twoFactor.confirmIdentity.codeHelp')}
          value={code}
          onChange={e => onCodeChange(e.currentTarget.value)}
          autoComplete="one-time-code"
          spellCheck={false}
          maxLength={32}
          required
          disabled={disabled}
        />
      )}
    </Stack>
  );
};

export default McpReauthFields;
