/**
 * Our copy for the refusals the MCP API returns.
 */
import { authErrorText } from '../../../utils/authErrorCopy';

const MCP_CODES = new Set([
  'mcp_instance_off',
  'mcp_not_allowed',
  'mcp_off',
  'invalid_scopes',
  'no_access',
  'scopes_exceed_access',
  'patient_not_found',
  'patient_read_required',
  'token_limit',
  'invalid_expiry',
  'invalid_token_name',
  'no_patients',
]);

export const isReauthRequired = (error: unknown): boolean =>
  (error as { errorCode?: string })?.errorCode === 'reauth_required';

// Accepts react-i18next's strictly keyed t functions
type Translate = (..._args: any[]) => any;

/** t is from the settings namespace, tAuth from auth. */
export const mcpErrorText = (
  t: Translate,
  tAuth: Translate,
  error: unknown,
  fallback: string
): string => {
  const code = (error as { errorCode?: string })?.errorCode;
  if (code && MCP_CODES.has(code)) return t(`mcp.errors.${code}`);
  return authErrorText(tAuth, error, fallback);
};
