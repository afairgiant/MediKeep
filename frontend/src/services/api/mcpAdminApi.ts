/**
 * API service for the admin MCP settings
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
