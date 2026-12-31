import { useEffect, useState, type FormEvent } from 'react';
import { useTranslation } from 'react-i18next';
import { Alert, Button, Group, List, Stack, Text } from '@mantine/core';
import { Card } from '../../ui';
import { ResponsiveModal } from '../../adapters/ResponsiveModal';
import {
  setMcpAccess,
  type McpLevel,
  type McpReauth,
  type McpScopes,
  type McpStatus,
  type McpToken,
} from '../../../services/api/mcpApi';
import logger from '../../../services/logger';
import { notifyError, notifySuccess } from '../../../utils/notifyTranslated';
import McpAccessRows from './McpAccessRows';
import McpReauthFields from './McpReauthFields';
import {
  LEVELS,
  maxLevel,
  normalize,
  rank,
  sameScopes,
  setAll,
  tokensLosingPatients,
  widens,
} from './mcpAccess';
import { isReauthRequired, mcpErrorText } from './mcpErrors';
import { useSsoSignInAgain } from './useSsoSignInAgain';

interface McpAccessMatrixProps {
  status: McpStatus;
  tokens: McpToken[];
  onSaved: (_status: McpStatus) => void;
  /** An unsaved change restored after signing in again. */
  initialDraft?: McpScopes | null;
}

type Step = 'idle' | 'warn' | 'reauth';

/** The user's access matrix: the ceiling for all of their tokens. */
const McpAccessMatrix = ({
  status,
  tokens,
  onSaved,
  initialDraft = null,
}: McpAccessMatrixProps) => {
  const { t } = useTranslation('settings');
  const { t: tAuth } = useTranslation('auth');
  const [draft, setDraft] = useState<McpScopes>(initialDraft ?? status.access);
  const [step, setStep] = useState<Step>('idle');
  const [saving, setSaving] = useState(false);
  const [password, setPassword] = useState('');
  const [code, setCode] = useState('');
  const [needsSignIn, setNeedsSignIn] = useState(false);
  const [error, setError] = useState('');
  const { signInAgain, starting } = useSsoSignInAgain();

  // After a save, or a change made elsewhere, show what is stored
  const [savedAccess, setSavedAccess] = useState(status.access);
  useEffect(() => {
    if (!sameScopes(savedAccess, status.access)) {
      setSavedAccess(status.access);
      setDraft(status.access);
    }
  }, [status.access, savedAccess]);

  // While MCP is unavailable to this user, access can only be narrowed
  const narrowOnly = !status.instance_enabled || !status.allowed;
  const dirty = !sameScopes(draft, status.access);
  const losing = tokensLosingPatients(tokens, status.access, draft);
  const highestOffered = Math.max(
    ...status.catalog.map(entry => rank(maxLevel(entry)))
  );

  const closeDialogs = () => {
    setStep('idle');
    setPassword('');
    setCode('');
    setError('');
    setNeedsSignIn(false);
  };

  const submit = async (reauth: McpReauth) => {
    setSaving(true);
    setError('');
    try {
      const next = await setMcpAccess(normalize(draft), reauth);
      closeDialogs();
      onSaved(next);
      notifySuccess('notifications:toasts.mcp.accessSaved');
    } catch (e) {
      if (isReauthRequired(e) && status.reauth.method === 'recent_sign_in') {
        setNeedsSignIn(true);
        setStep('reauth');
      } else {
        logger.error('mcp_access_save_failed', {
          component: 'McpAccessMatrix',
          error: (e as Error)?.message,
        });
        setCode('');
        setError(mcpErrorText(t, tAuth, e, t('mcp.saveFailed')));
        if (step === 'idle') notifyError('notifications:toasts.mcp.saveFailed');
      }
    } finally {
      setSaving(false);
    }
  };

  const proceed = () => {
    if (widens(draft, status.access) && status.reauth.method === 'password') {
      setStep('reauth');
      return;
    }
    void submit({});
  };

  const save = () => {
    setError('');
    if (losing.length > 0) {
      setStep('warn');
      return;
    }
    proceed();
  };

  const setEvery = (level: McpLevel) =>
    setDraft(
      setAll(
        status.catalog,
        level,
        narrowOnly && level !== 'none' ? status.access : undefined
      )
    );

  const submitReauth = (e: FormEvent) => {
    e.preventDefault();
    void submit({
      current_password: password,
      ...(status.reauth.code_required ? { code: code.trim() } : {}),
    });
  };

  return (
    <Card>
      <div className="settings-section">
        <h3 className="settings-section-title">{t('mcp.matrix.title')}</h3>
        <Stack gap="md">
          <Text size="sm" c="dimmed">
            {t('mcp.matrix.description')}
          </Text>
          {error && step === 'idle' && <Alert color="red">{error}</Alert>}
          <Group gap="xs">
            <Text size="sm">{t('mcp.matrix.setAll')}</Text>
            {LEVELS.slice(0, highestOffered + 1).map(level => (
              <Button
                key={level}
                size="compact-sm"
                variant="default"
                disabled={saving || (narrowOnly && level !== 'none')}
                onClick={() => setEvery(level)}
              >
                {t(`mcp.levels.${level}`)}
              </Button>
            ))}
          </Group>
          <McpAccessRows
            catalog={status.catalog}
            value={draft}
            onChange={(category, level) =>
              setDraft(current => ({ ...current, [category]: level }))
            }
            narrowFrom={narrowOnly ? status.access : undefined}
            baseline={status.access}
            disabled={saving}
          />
          <Group justify="flex-end">
            <Button
              variant="default"
              disabled={!dirty || saving}
              onClick={() => setDraft(status.access)}
            >
              {t('mcp.matrix.discard')}
            </Button>
            <Button
              disabled={!dirty}
              loading={saving && step === 'idle'}
              onClick={save}
            >
              {t('mcp.matrix.save')}
            </Button>
          </Group>
        </Stack>
      </div>

      <ResponsiveModal
        opened={step === 'warn'}
        onClose={closeDialogs}
        title={t('mcp.matrix.warnTitle')}
        size="md"
      >
        <Stack gap="md">
          <Text size="sm">{t('mcp.matrix.warnBody')}</Text>
          <List size="sm">
            {losing.map(token => (
              <List.Item key={token.id}>{token.name}</List.Item>
            ))}
          </List>
          <Group justify="flex-end">
            <Button variant="default" onClick={closeDialogs}>
              {t('security.twoFactor.cancel')}
            </Button>
            <Button color="red" onClick={proceed} loading={saving}>
              {t('mcp.matrix.saveAnyway')}
            </Button>
          </Group>
        </Stack>
      </ResponsiveModal>

      <ResponsiveModal
        opened={step === 'reauth'}
        onClose={() => !saving && closeDialogs()}
        title={t('mcp.reauth.title')}
        size="md"
      >
        <form onSubmit={submitReauth}>
          <Stack gap="md">
            <Text size="sm">{t('mcp.reauth.accessDescription')}</Text>
            {error && <Alert color="red">{error}</Alert>}
            <McpReauthFields
              requirement={status.reauth}
              password={password}
              code={code}
              onPasswordChange={setPassword}
              onCodeChange={setCode}
              needsSignIn={needsSignIn}
              onSignInAgain={() =>
                void signInAgain({ kind: 'access', access: normalize(draft) })
              }
              signingIn={starting}
              disabled={saving}
            />
            <Group justify="flex-end">
              <Button
                variant="default"
                onClick={closeDialogs}
                disabled={saving}
              >
                {t('security.twoFactor.cancel')}
              </Button>
              {status.reauth.method === 'password' && (
                <Button
                  type="submit"
                  loading={saving}
                  disabled={
                    !password || (status.reauth.code_required && !code.trim())
                  }
                >
                  {t('mcp.matrix.save')}
                </Button>
              )}
            </Group>
          </Stack>
        </form>
      </ResponsiveModal>
    </Card>
  );
};

export default McpAccessMatrix;
