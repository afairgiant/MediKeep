/**
 * API service for the signed-in user's MCP (AI agent access) settings.
 * The routes answer 404 while the MCP preview feature is off.
 */
import { apiService } from './index';

export type McpLevel = 'none' | 'read' | 'write' | 'delete';

/** Access per record type; a missing type is "none". */
export type McpScopes = Record<string, McpLevel>;

export interface McpCatalogEntry {
  category: string;
  levels: McpLevel[];
}

export interface McpReauthRequirement {
  method: 'password' | 'recent_sign_in';
  code_required: boolean;
}

export type McpNotice =
  | 'admin_disallowed'
  | 'admin_revoked'
  | 'feature_disabled'
  | 'restore';

export interface McpStatus {
  instance_enabled: boolean;
  allowed: boolean;
  enabled: boolean;
  access: McpScopes;
  catalog: McpCatalogEntry[];
  reauth: McpReauthRequirement;
  notice: McpNotice | null;
  notice_at: string | null;
  default_token_days: number;
  max_token_days: number;
}

export interface McpToken {
  id: number;
  name: string;
  token_prefix: string;
  scopes: McpScopes;
  patient_ids: number[];
  created_at: string;
  expires_at: string;
  last_used_at: string | null;
  last_client_name: string | null;
}

export interface McpCreatedToken {
  token: McpToken;
  /** Shown once; the server keeps only its hash. */
  secret: string;
}

/** Proof of identity for changes that widen access. */
export interface McpReauth {
  current_password?: string;
  code?: string;
}

export interface McpTokenRequest extends McpReauth {
  name: string;
  expires_in_days: number;
  patient_ids: number[];
  /** Left out to copy the whole access matrix. */
  scopes?: McpScopes;
}

const BASE = '/users/me/mcp';

export const getMcpStatus = (signal?: AbortSignal): Promise<McpStatus> =>
  apiService.get(BASE, { signal });

export const setMcpEnabled = (enabled: boolean): Promise<McpStatus> =>
  apiService.put(`${BASE}/enabled`, { enabled });

export const setMcpAccess = (
  access: McpScopes,
  reauth: McpReauth = {}
): Promise<McpStatus> =>
  apiService.put(`${BASE}/access`, { access, ...reauth });

export const getMcpTokens = (signal?: AbortSignal): Promise<McpToken[]> =>
  apiService.get(`${BASE}/tokens`, { signal });

export const createMcpToken = (
  request: McpTokenRequest
): Promise<McpCreatedToken> => apiService.post(`${BASE}/tokens`, request);

export const revokeMcpToken = (id: number): Promise<unknown> =>
  apiService.delete(`${BASE}/tokens/${id}`);
