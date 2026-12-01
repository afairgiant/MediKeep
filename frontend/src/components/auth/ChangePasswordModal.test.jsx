import { describe, test, expect, vi, beforeEach } from 'vitest';
import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import render from '../../test-utils/render';

const featureState = { flags: { mcp: false }, loading: false };
vi.mock('../../hooks/useFeatureFlags', () => ({
  useFeatureFlags: () => featureState,
}));

vi.mock('../../services/api', () => ({
  apiService: { changePassword: vi.fn(() => Promise.resolve({})) },
}));

import ChangePasswordModal from './ChangePasswordModal';
import { apiService } from '../../services/api';

const REVOKE = 'settings:security.password.revokeMcpTokens';

const submit = async () => {
  await userEvent.type(document.querySelector('#currentPassword'), 'oldpass1');
  await userEvent.type(document.querySelector('#newPassword'), 'newpass1');
  await userEvent.type(document.querySelector('#confirmPassword'), 'newpass1');
  await userEvent.click(
    screen.getByRole('button', { name: 'settings:security.password.button' })
  );
  await waitFor(() => expect(apiService.changePassword).toHaveBeenCalled());
  return vi.mocked(apiService.changePassword).mock.calls[0][0];
};

describe('ChangePasswordModal and MCP tokens', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    featureState.flags = { mcp: false };
  });

  test('says nothing about MCP while the feature is off', async () => {
    render(<ChangePasswordModal isOpen onClose={() => {}} />);
    expect(screen.queryByLabelText(REVOKE)).not.toBeInTheDocument();
    expect(await submit()).not.toHaveProperty('revokeMcpTokens');
  });

  test.each([
    [false, true],
    [true, false],
  ])(
    'revokes tokens unless unticked (untick: %s)',
    async (untick, expected) => {
      featureState.flags = { mcp: true };
      render(<ChangePasswordModal isOpen onClose={() => {}} />);
      const box = screen.getByLabelText(REVOKE);
      expect(box).toBeChecked();
      if (untick) await userEvent.click(box);
      expect((await submit()).revokeMcpTokens).toBe(expected);
    }
  );
});
