/**
 * API service for the admin MCP settings
 */
import { apiService } from './index';

export interface McpAdminStatus {
  instance_enabled: boolean;
}

const BASE = '/admin/mcp';

export const getMcpAdminStatus = (
  signal?: AbortSignal
): Promise<McpAdminStatus> => apiService.get(BASE, { signal });

export const setMcpInstanceEnabled = (
  enabled: boolean
): Promise<McpAdminStatus> => apiService.put(`${BASE}/instance`, { enabled });
