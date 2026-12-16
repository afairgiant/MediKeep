import { vi, describe, it, expect } from 'vitest';

const apiService = vi.hoisted(() => ({
  get: vi.fn(),
  put: vi.fn(),
  post: vi.fn(),
}));
vi.mock('../index', () => ({ apiService }));

import { listMcpUsers } from '../mcpAdminApi';

describe('listMcpUsers', () => {
  it('sends the filter as "status", and no search when there is none', () => {
    listMcpUsers({ search: '', status: 'allowed', page: 2, perPage: 50 });

    expect(apiService.get).toHaveBeenCalledWith('/admin/mcp/users', {
      params: { status: 'allowed', page: 2, per_page: 50 },
      signal: undefined,
    });
  });

  it('sends the search text', () => {
    listMcpUsers({ search: 'ann', status: 'all', page: 1, perPage: 50 });

    expect(apiService.get).toHaveBeenLastCalledWith('/admin/mcp/users', {
      params: { status: 'all', page: 1, per_page: 50, search: 'ann' },
      signal: undefined,
    });
  });
});
