import { vi, describe, it, expect, beforeEach, afterEach } from 'vitest';

import adminApiService from '../adminApi';
import BaseApiService from '../baseApi';

describe('adminApiService.getModelRecords', () => {
  let getSpy;

  beforeEach(() => {
    getSpy = vi
      .spyOn(BaseApiService.prototype, 'get')
      .mockResolvedValue({ items: [], total: 0, page: 1, per_page: 25, total_pages: 0 });
  });

  afterEach(() => {
    getSpy.mockRestore();
  });

  it('forwards page, per_page, and search inside an options.params object', async () => {
    await adminApiService.getModelRecords('user', {
      page: 2,
      per_page: 50,
      search: 'foo',
    });

    expect(getSpy).toHaveBeenCalledWith('/models/user/', {
      params: { page: 2, per_page: 50, search: 'foo' },
    });
  });

  it('omits search from params when it is falsy', async () => {
    await adminApiService.getModelRecords('medication', {
      page: 1,
      per_page: 25,
      search: null,
    });

    expect(getSpy).toHaveBeenCalledWith('/models/medication/', {
      params: { page: 1, per_page: 25 },
    });
  });

  it('uses defaults (page=1, per_page=25, no search) when no params are provided', async () => {
    await adminApiService.getModelRecords('user');

    expect(getSpy).toHaveBeenCalledWith('/models/user/', {
      params: { page: 1, per_page: 25 },
    });
  });
});

describe('adminApiService.getUserLoginHistory', () => {
  it('sends the page inside options.params, so later pages can be fetched', async () => {
    const getSpy = vi
      .spyOn(BaseApiService.prototype, 'get')
      .mockResolvedValue({ data: { items: [], total: 0 } });

    await adminApiService.getUserLoginHistory(7, 3, 20);

    expect(getSpy).toHaveBeenCalledWith(
      '/user-management/users/7/login-history',
      { params: { page: 3, per_page: 20 } }
    );
    getSpy.mockRestore();
  });
});

describe('adminApiService.getUsers', () => {
  it('sends page and search inside options.params, so the server gets them', async () => {
    const getSpy = vi
      .spyOn(BaseApiService.prototype, 'get')
      .mockResolvedValue({ items: [], total: 0 });

    await adminApiService.getUsers({ page: 2, per_page: 20, search: 'jo' });

    expect(getSpy).toHaveBeenCalledWith('/models/user/', {
      params: { page: 2, per_page: 20, search: 'jo' },
    });
    getSpy.mockRestore();
  });
});

describe('adminApiService.resetUserTwoFactor', () => {
  it.each([
    [undefined, '/user-management/users/7/two-factor'],
    [true, '/user-management/users/7/two-factor'],
    [false, '/user-management/users/7/two-factor?revoke_mcp_tokens=false'],
  ])('with revoke %s asks %s', async (revoke, address) => {
    const deleteSpy = vi
      .spyOn(BaseApiService.prototype, 'delete')
      .mockResolvedValue(null);

    await adminApiService.resetUserTwoFactor(7, revoke);

    expect(deleteSpy).toHaveBeenCalledWith(address);
    deleteSpy.mockRestore();
  });
});
