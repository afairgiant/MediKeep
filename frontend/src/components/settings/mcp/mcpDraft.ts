/**
 * Keeps an unfinished change across the SSO sign-in that re-authentication needs.
 * Held in sessionStorage; never holds a password, code or token secret.
 */
import type { McpScopes } from '../../../services/api/mcpApi';

const KEY = 'medikeep_mcp_draft';
// Longer than a sign-in takes, short enough not to resurface an old draft
const MAX_AGE_MS = 15 * 60 * 1000;

export interface McpTokenDraft {
  name: string;
  days: number;
  patientIds: number[];
  restrict: boolean;
  scopes: McpScopes;
}

export type McpDraft =
  | { kind: 'token'; token: McpTokenDraft }
  | { kind: 'access'; access: McpScopes };

export const saveMcpDraft = (userId: number, draft: McpDraft): void => {
  try {
    sessionStorage.setItem(
      KEY,
      JSON.stringify({ userId, savedAt: Date.now(), draft })
    );
  } catch {
    // Storage unavailable: the user starts again after signing in
  }
};

export const clearMcpDraft = (): void => {
  try {
    sessionStorage.removeItem(KEY);
  } catch {
    // Storage unavailable: nothing was saved
  }
};

/** This user's saved draft, if recent. Call clearMcpDraft once it is used. */
export const readMcpDraft = (userId: number): McpDraft | null => {
  try {
    const raw = sessionStorage.getItem(KEY);
    if (!raw) return null;
    const stored = JSON.parse(raw);
    if (stored.userId !== userId || Date.now() - stored.savedAt > MAX_AGE_MS) {
      return null;
    }
    return stored.draft as McpDraft;
  } catch {
    return null;
  }
};
