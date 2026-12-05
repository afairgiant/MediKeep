import { useState, type FormEvent } from 'react';
import { useTranslation } from 'react-i18next';
import {
  Alert,
  Button,
  Checkbox,
  Code,
  CopyButton,
  Group,
  NumberInput,
  Stack,
  Stepper,
  Switch,
  Text,
  TextInput,
} from '@mantine/core';
import { ResponsiveModal } from '../../adapters/ResponsiveModal';
import {
  createMcpToken,
  type McpCreatedToken,
  type McpScopes,
  type McpStatus,
} from '../../../services/api/mcpApi';
import logger from '../../../services/logger';
import McpAccessRows from './McpAccessRows';
import McpReauthFields from './McpReauthFields';
import type { McpPatient } from './McpTokenList';
import { levelOf, normalize, rank } from './mcpAccess';
import type { McpTokenDraft } from './mcpDraft';
import { isReauthRequired, mcpErrorText } from './mcpErrors';
import { useSsoSignInAgain } from './useSsoSignInAgain';

const NAME_MAX_LENGTH = 100;
// Control characters would be refused by the server, so refuse them here first
// eslint-disable-next-line no-control-regex
const CONTROL_CHARACTERS = /[\u0000-\u001f\u007f]/;

const STEPS = ['name', 'patients', 'access', 'confirm', 'token'] as const;
const CONFIRM_STEP = 3;
const SECRET_STEP = 4;

interface McpTokenWizardProps {
  status: McpStatus;
  patients: McpPatient[];
  onClose: () => void;
  /** A token now exists; the list should be reloaded. */
  onCreated: () => void;
  /** What was entered before signing in again; reopens at the confirm step. */
  initialDraft?: McpTokenDraft | null;
}

const McpTokenWizard = ({
  status,
  patients,
  onClose,
  onCreated,
  initialDraft = null,
}: McpTokenWizardProps) => {
  const { t } = useTranslation(['settings', 'shared']);
  const { t: tSettings } = useTranslation('settings');
  const { t: tAuth } = useTranslation('auth');
  const { signInAgain, starting } = useSsoSignInAgain();

  const [step, setStep] = useState(initialDraft ? CONFIRM_STEP : 0);
  const [name, setName] = useState(initialDraft?.name ?? '');
  const [days, setDays] = useState<number | string>(
    initialDraft?.days ?? status.default_token_days
  );
  const [patientIds, setPatientIds] = useState<number[]>(
    initialDraft?.patientIds ?? (patients.length === 1 ? [patients[0].id] : [])
  );
  const [restrict, setRestrict] = useState(initialDraft?.restrict ?? false);
  const [scopes, setScopes] = useState<McpScopes>(
    initialDraft?.scopes ?? status.access
  );
  const [password, setPassword] = useState('');
  const [code, setCode] = useState('');
  const [needsSignIn, setNeedsSignIn] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState('');
  const [created, setCreated] = useState<McpCreatedToken | null>(null);

  const noAccess = Object.keys(status.access).length === 0;
  const several = patientIds.length > 1;
  const canReadPatients =
    rank(levelOf(status.access, 'patient')) >= rank('read');
  // With several patients the agent needs patient details to tell them apart
  const effectiveScopes: McpScopes = several
    ? { ...scopes, patient: 'read' }
    : scopes;

  const nameValid =
    name.trim().length > 0 &&
    name.length <= NAME_MAX_LENGTH &&
    !CONTROL_CHARACTERS.test(name);
  const daysValid =
    typeof days === 'number' &&
    Number.isInteger(days) &&
    days >= 1 &&
    days <= status.max_token_days;

  const stepValid = [
    nameValid && daysValid,
    patientIds.length > 0 && (!several || canReadPatients),
    !restrict || Object.keys(normalize(effectiveScopes)).length > 0,
  ];

  const draft = (): McpTokenDraft => ({
    name,
    days: Number(days),
    patientIds,
    restrict,
    scopes: normalize(scopes),
  });

  const create = async (e: FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    setError('');
    try {
      const result = await createMcpToken({
        name: name.trim(),
        expires_in_days: Number(days),
        patient_ids: patientIds,
        ...(restrict ? { scopes: normalize(effectiveScopes) } : {}),
        ...(status.reauth.method === 'password'
          ? { current_password: password }
          : {}),
        ...(status.reauth.code_required ? { code: code.trim() } : {}),
      });
      setPassword('');
      setCode('');
      setCreated(result);
      setStep(SECRET_STEP);
      onCreated();
    } catch (err) {
      setCode('');
      if (isReauthRequired(err) && status.reauth.method === 'recent_sign_in') {
        setNeedsSignIn(true);
      } else {
        logger.error('mcp_token_create_failed', {
          component: 'McpTokenWizard',
          error: (err as Error)?.message,
        });
        setError(
          mcpErrorText(tSettings, tAuth, err, t('settings:mcp.saveFailed'))
        );
      }
    } finally {
      setSubmitting(false);
    }
  };

  const nav = (canContinue: boolean) => (
    <Group justify="space-between">
      <Button variant="default" onClick={onClose}>
        {t('settings:security.twoFactor.cancel')}
      </Button>
      <Group gap="xs">
        {step > 0 && (
          <Button variant="default" onClick={() => setStep(step - 1)}>
            {t('settings:mcp.wizard.back')}
          </Button>
        )}
        <Button
          // Rebuilt when it becomes usable, so one that started inactive looks
          // the same as one that was active from the start
          key={canContinue ? 'active' : 'inactive'}
          c={canContinue ? 'white' : undefined}
          disabled={!canContinue}
          onClick={() => setStep(step + 1)}
        >
          {t('settings:mcp.wizard.next')}
        </Button>
      </Group>
    </Group>
  );

  const body = () => {
    if (noAccess && step !== SECRET_STEP) {
      return (
        <Stack gap="md">
          <Alert color="blue">{t('settings:mcp.wizard.noAccess')}</Alert>
          <Group justify="flex-end">
            <Button onClick={onClose}>{t('shared:labels.close')}</Button>
          </Group>
        </Stack>
      );
    }

    switch (STEPS[step]) {
      case 'name':
        return (
          <Stack gap="md">
            <TextInput
              label={t('settings:mcp.wizard.name')}
              description={t('settings:mcp.wizard.nameHelp')}
              value={name}
              onChange={e => setName(e.currentTarget.value)}
              maxLength={NAME_MAX_LENGTH}
              error={
                CONTROL_CHARACTERS.test(name)
                  ? t('settings:mcp.errors.invalid_token_name')
                  : undefined
              }
              data-autofocus
              required
            />
            <NumberInput
              label={t('settings:mcp.wizard.days')}
              description={t('settings:mcp.wizard.daysHelp', {
                max: status.max_token_days,
              })}
              value={days}
              onChange={setDays}
              min={1}
              max={status.max_token_days}
              allowDecimal={false}
              allowNegative={false}
              required
            />
            {nav(stepValid[0])}
          </Stack>
        );
      case 'patients':
        return (
          <Stack gap="md">
            <Checkbox.Group
              label={t('settings:mcp.wizard.patients')}
              description={t('settings:mcp.wizard.patientsHelp')}
              value={patientIds.map(String)}
              onChange={values => setPatientIds(values.map(Number))}
            >
              <Stack gap="xs" mt="xs">
                {patients.map(patient => (
                  <Checkbox
                    key={patient.id}
                    value={String(patient.id)}
                    label={`${patient.first_name} ${patient.last_name}`}
                  />
                ))}
              </Stack>
            </Checkbox.Group>
            {patients.length === 0 && (
              <Text size="sm">{t('settings:mcp.wizard.noPatients')}</Text>
            )}
            {several && !canReadPatients && (
              <Alert color="orange">
                {t('settings:mcp.errors.patient_read_required')}
              </Alert>
            )}
            {nav(stepValid[1])}
          </Stack>
        );
      case 'access':
        return (
          <Stack gap="md">
            <Text size="sm">{t('settings:mcp.wizard.accessIntro')}</Text>
            <Switch
              label={t('settings:mcp.wizard.restrict')}
              checked={restrict}
              onChange={e => setRestrict(e.currentTarget.checked)}
            />
            {restrict && (
              <McpAccessRows
                catalog={status.catalog}
                value={effectiveScopes}
                onChange={(category, level) =>
                  setScopes(current => ({ ...current, [category]: level }))
                }
                ceiling={status.access}
                locked={
                  several
                    ? { patient: t('settings:mcp.wizard.patientRequired') }
                    : {}
                }
              />
            )}
            {nav(stepValid[2])}
          </Stack>
        );
      case 'confirm':
        return (
          <form onSubmit={create}>
            <Stack gap="md">
              <Text size="sm">
                {t('settings:mcp.wizard.summary', {
                  name: name.trim(),
                  names: patients
                    .filter(patient => patientIds.includes(patient.id))
                    .map(
                      patient => `${patient.first_name} ${patient.last_name}`
                    )
                    .join(', '),
                  days: Number(days),
                })}
              </Text>
              {error && <Alert color="red">{error}</Alert>}
              <McpReauthFields
                requirement={status.reauth}
                password={password}
                code={code}
                onPasswordChange={setPassword}
                onCodeChange={setCode}
                needsSignIn={needsSignIn}
                onSignInAgain={() =>
                  void signInAgain({ kind: 'token', token: draft() })
                }
                signingIn={starting}
                disabled={submitting}
              />
              <Group justify="space-between">
                <Button
                  variant="default"
                  onClick={onClose}
                  disabled={submitting}
                >
                  {t('settings:security.twoFactor.cancel')}
                </Button>
                <Group gap="xs">
                  <Button
                    variant="default"
                    onClick={() => setStep(step - 1)}
                    disabled={submitting}
                  >
                    {t('settings:mcp.wizard.back')}
                  </Button>
                  <Button
                    type="submit"
                    loading={submitting}
                    disabled={
                      (status.reauth.method === 'password' && !password) ||
                      (status.reauth.code_required && !code.trim())
                    }
                  >
                    {t('settings:mcp.wizard.create')}
                  </Button>
                </Group>
              </Group>
            </Stack>
          </form>
        );
      default:
        return (
          <Stack gap="md">
            <Text size="sm">{t('settings:mcp.wizard.created')}</Text>
            <Alert color="orange">{t('settings:mcp.wizard.secretOnce')}</Alert>
            <Group gap="xs" wrap="nowrap">
              <Code data-testid="mcp-secret" style={{ wordBreak: 'break-all' }}>
                {created?.secret}
              </Code>
              <CopyButton value={created?.secret ?? ''}>
                {({ copied, copy }) => (
                  <Button size="compact-xs" variant="subtle" onClick={copy}>
                    {copied
                      ? t('settings:security.twoFactor.backupCodes.copied')
                      : t('settings:security.twoFactor.backupCodes.copy')}
                  </Button>
                )}
              </CopyButton>
            </Group>
            <Group justify="flex-end">
              <Button onClick={onClose}>{t('settings:mcp.wizard.done')}</Button>
            </Group>
          </Stack>
        );
    }
  };

  const showingSecret = step === SECRET_STEP;

  return (
    <ResponsiveModal
      opened
      onClose={onClose}
      title={t('settings:mcp.wizard.title')}
      size="lg"
      // A stray click must not throw away the secret, which cannot be shown again
      closeOnClickOutside={false}
      closeOnEscape={!showingSecret && !submitting}
      withCloseButton={!showingSecret}
    >
      <Stack gap="md">
        <Stepper active={step} size="xs" allowNextStepsSelect={false}>
          {STEPS.map(key => (
            <Stepper.Step
              key={key}
              label={t(`settings:mcp.wizard.steps.${key}`)}
              allowStepSelect={false}
            />
          ))}
        </Stepper>
        {body()}
      </Stack>
    </ResponsiveModal>
  );
};

export default McpTokenWizard;
