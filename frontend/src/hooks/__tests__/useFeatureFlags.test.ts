import { vi } from 'vitest';
import { renderHook, waitFor } from '@testing-library/react';
import { resetFeatureFlagsCache, useFeatureFlags } from '../useFeatureFlags';

const api = vi.hoisted(() => ({ getFeatureFlags: vi.fn() }));
vi.mock('../../services/api/featuresApi', () => api);

beforeEach(() => {
  resetFeatureFlagsCache();
  api.getFeatureFlags.mockReset();
});

test('every flag reads false until the server answers', async () => {
  let answer: (_flags: { mcp: boolean }) => void = () => {};
  api.getFeatureFlags.mockReturnValue(
    new Promise(resolve => {
      answer = resolve;
    })
  );
  const { result } = renderHook(() => useFeatureFlags());

  expect(result.current).toEqual({ flags: { mcp: false }, loading: true });
  answer({ mcp: true });
  await waitFor(() =>
    expect(result.current).toEqual({ flags: { mcp: true }, loading: false })
  );
});

test('loads once and shares the result', async () => {
  api.getFeatureFlags.mockResolvedValue({ mcp: true });
  const first = renderHook(() => useFeatureFlags());
  renderHook(() => useFeatureFlags());
  await waitFor(() => expect(first.result.current.flags.mcp).toBe(true));

  const later = renderHook(() => useFeatureFlags());

  expect(later.result.current).toEqual({ flags: { mcp: true }, loading: false });
  expect(api.getFeatureFlags).toHaveBeenCalledTimes(1);
});

test('a failed load keeps every flag off and is retried on the next mount', async () => {
  api.getFeatureFlags
    .mockRejectedValueOnce(new Error('Not signed in'))
    .mockResolvedValueOnce({ mcp: true });

  const first = renderHook(() => useFeatureFlags());
  await waitFor(() => expect(first.result.current.loading).toBe(false));
  expect(first.result.current.flags.mcp).toBe(false);

  const second = renderHook(() => useFeatureFlags());
  await waitFor(() => expect(second.result.current.flags.mcp).toBe(true));
  expect(api.getFeatureFlags).toHaveBeenCalledTimes(2);
});
