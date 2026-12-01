/**
 * API service for the admin MCP settings and users' MCP access
 */
import { apiService } from './index';

export interface McpAdminStatus {
  instance_enabled: boolean;
  /** The longest token lifetime allowed now, in days. */
  token_max_days: number;
  /** The most an administrator can set it to. */
  token_max_days_limit: number;
}

const BASE = '/admin/mcp';

export const getMcpAdminStatus = (
  signal?: AbortSignal
): Promise<McpAdminStatus> => apiService.get(BASE, { signal });

export const setMcpInstanceEnabled = (
  enabled: boolean
): Promise<McpAdminStatus> => apiService.put(`${BASE}/instance`, { enabled });

/** Also ends existing tokens older than the new limit. */
export const setMcpTokenMaxDays = (maxDays: number): Promise<McpAdminStatus> =>
  apiService.put(`${BASE}/token-lifetime`, { max_days: maxDays });

export type McpStatusFilter = 'all' | 'allowed' | 'not_allowed' | 'with_tokens';

export interface McpAdminUserRow {
  id: number;
  username: string;
  full_name: string | null;
  allowed: boolean;
  /** The user's own switch. */
  enabled: boolean;
  active_tokens: number;
}

export interface McpAdminUserList {
  items: McpAdminUserRow[];
  total: number;
  page: number;
  per_page: number;
}

/** A token as an administrator sees it: no secret, scopes or patients. */
export interface McpAdminToken {
  id: number;
  name: string;
  token_prefix: string;
  created_at: string;
  expires_at: string;
  last_used_at: string | null;
  last_client_name: string | null;
}

export interface McpAdminUserDetail {
  id: number;
  username: string;
  full_name: string | null;
  allowed: boolean;
  allowed_changed_by: string | null;
  allowed_changed_at: string | null;
  enabled: boolean;
  tokens: McpAdminToken[];
}

/** Some users, or every user that exists at that moment. */
export type McpBulkTarget = { user_ids: number[] } | { all: true };

export interface McpBulkResult {
  users: number;
  tokens_revoked: number;
}

export interface McpUserQuery {
  search: string;
  status: McpStatusFilter;
  page: number;
  perPage: number;
}

export const listMcpUsers = (
  { search, status, page, perPage }: McpUserQuery,
  signal?: AbortSignal
): Promise<McpAdminUserList> => {
  const params: Record<string, string | number> = {
    status,
    page,
    per_page: perPage,
  };
  // An undefined value would be sent as the word "undefined"
  if (search) params.search = search;
  return apiService.get(`${BASE}/users`, { params, signal });
};

export const getMcpUser = (
  userId: number,
  signal?: AbortSignal
): Promise<McpAdminUserDetail> =>
  apiService.get(`${BASE}/users/${userId}`, { signal });

/** Disallowing also revokes the user's tokens. */
export const setMcpUserAllowed = (
  userId: number,
  allowed: boolean
): Promise<McpAdminUserDetail> =>
  apiService.put(`${BASE}/users/${userId}/allowed`, { allowed });

export const revokeMcpUserTokens = (userId: number): Promise<McpBulkResult> =>
  apiService.post(`${BASE}/users/${userId}/revoke-tokens`, {});

export const revokeMcpToken = (tokenId: number): Promise<null> =>
  apiService.post(`${BASE}/tokens/${tokenId}/revoke`, {});

export const allowMcpUsers = (target: McpBulkTarget): Promise<McpBulkResult> =>
  apiService.post(`${BASE}/users/allow`, target);

export const disallowMcpUsers = (
  target: McpBulkTarget
): Promise<McpBulkResult> => apiService.post(`${BASE}/users/disallow`, target);

export const revokeMcpUsersTokens = (
  target: McpBulkTarget
): Promise<McpBulkResult> =>
  apiService.post(`${BASE}/users/revoke-tokens`, target);
