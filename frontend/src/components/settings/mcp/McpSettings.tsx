import { useCallback, useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Alert, Button, Group, Skeleton, Stack, Text } from '@mantine/core';
import { useAuth } from '../../../contexts/AuthContext';
import { getUserFriendlyError } from '../../../constants/errorMessages';
import {
  getMcpStatus,
  getMcpTokens,
  type McpStatus,
  type McpToken,
} from '../../../services/api/mcpApi';
import patientApi from '../../../services/api/patientApi';
import logger from '../../../services/logger';
import McpAccessMatrix from './McpAccessMatrix';
import McpAccessStatus from './McpAccessStatus';
import McpTokenList, { type McpPatient } from './McpTokenList';
import McpTokenWizard from './McpTokenWizard';
import { isInsecurePage } from './mcpAccess';
import { clearMcpDraft, readMcpDraft, type McpDraft } from './mcpDraft';

/** Settings > MCP: what AI agents may do with the user's records. */
const McpSettings = () => {
  const { t } = useTranslation(['settings', 'shared']);
  const { user } = useAuth();
  const [status, setStatus] = useState<McpStatus | null>(null);
  const [tokens, setTokens] = useState<McpToken[]>([]);
  const [patients, setPatients] = useState<McpPatient[]>([]);
  const [error, setError] = useState<unknown>(null);
  // An unfinished change kept while the user signed in again
  const [draft] = useState<McpDraft | null>(() =>
    user ? readMcpDraft(user.id) : null
  );
  const [wizardOpen, setWizardOpen] = useState(draft?.kind === 'token');
  const [wizardDraft, setWizardDraft] = useState(
    draft?.kind === 'token' ? draft.token : null
  );

  useEffect(() => {
    clearMcpDraft();
  }, []);

  const load = useCallback(async (signal?: AbortSignal) => {
    setError(null);
    try {
      const [nextStatus, nextTokens, owned] = await Promise.all([
        getMcpStatus(signal),
        getMcpTokens(signal),
        patientApi.getOwnedPatients(),
      ]);
      if (signal?.aborted) return;
      setStatus(nextStatus);
      setTokens(nextTokens);
      setPatients(owned);
    } catch (e) {
      if (signal?.aborted) return;
      logger.error('mcp_settings_load_failed', {
        component: 'McpSettings',
        error: (e as Error)?.message,
      });
      setError(e);
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void load(controller.signal);
    return () => controller.abort();
  }, [load]);

  // After creating or revoking a token. A failure keeps what is on screen: replacing
  // the page would close the wizard and lose a secret that cannot be shown again.
  const refresh = useCallback(async () => {
    try {
      const [nextStatus, nextTokens] = await Promise.all([
        getMcpStatus(),
        getMcpTokens(),
      ]);
      setStatus(nextStatus);
      setTokens(nextTokens);
    } catch (e) {
      logger.error('mcp_settings_refresh_failed', {
        component: 'McpSettings',
        error: (e as Error)?.message,
      });
    }
  }, []);

  if (error) {
    return (
      <Alert color="red">
        <Stack gap="sm">
          <Text size="sm">{getUserFriendlyError(error as Error)}</Text>
          <Group>
            <Button size="xs" variant="light" onClick={() => void load()}>
              {t('shared:labels.retry')}
            </Button>
          </Group>
        </Stack>
      </Alert>
    );
  }

  if (!status) {
    return (
      <Stack gap="md" data-testid="mcp-loading">
        <Skeleton height={80} />
        <Skeleton height={160} />
      </Stack>
    );
  }

  return (
    <>
      {isInsecurePage() && (
        <Alert color="orange">{t('settings:mcp.insecure')}</Alert>
      )}
      <McpAccessStatus status={status} onChange={setStatus} />
      <McpAccessMatrix
        status={status}
        tokens={tokens}
        onSaved={setStatus}
        initialDraft={draft?.kind === 'access' ? draft.access : null}
      />
      <McpTokenList
        status={status}
        tokens={tokens}
        patients={patients}
        onCreate={() => {
          setWizardDraft(null);
          setWizardOpen(true);
        }}
        onRevoked={() => void refresh()}
      />
      {wizardOpen && (
        <McpTokenWizard
          status={status}
          patients={patients}
          initialDraft={wizardDraft}
          onClose={() => setWizardOpen(false)}
          onCreated={() => void refresh()}
        />
      )}
    </>
  );
};

export default McpSettings;
