import { useState } from 'react';
import { useAuth } from '../../../contexts/AuthContext';
import { settingsTabPath } from '../../../constants/settingsTabs';
import { authService } from '../../../services/auth/simpleAuthService';
import logger from '../../../services/logger';
import { notifyError } from '../../../utils/notifyTranslated';
import { storeSSOReturnUrl } from '../../../utils/ssoReturnUrl';
import { expectSsoReauth } from '../../../utils/ssoReauth';
import { saveMcpDraft, type McpDraft } from './mcpDraft';

/**
 * Signs the user in again through their provider and returns them to Settings > MCP,
 * keeping the unfinished change. Used by accounts that re-authenticate by a recent
 * sign-in rather than a password.
 */
export function useSsoSignInAgain() {
  const { user } = useAuth();
  const [starting, setStarting] = useState(false);

  const signInAgain = async (draft: McpDraft) => {
    setStarting(true);
    const returnPath = settingsTabPath('mcp');
    try {
      if (user) saveMcpDraft(user.id, draft);
      storeSSOReturnUrl(returnPath);
      const result = await authService.initiateSSOLogin(returnPath);
      // Lets the callback run although the user is still signed in
      expectSsoReauth(result.state);
      window.location.assign(result.auth_url);
    } catch (error) {
      logger.error('mcp_sign_in_again_failed', {
        component: 'useSsoSignInAgain',
        error: (error as Error)?.message,
      });
      notifyError('notifications:toasts.auth.ssoFailed');
      setStarting(false);
    }
  };

  return { signInAgain, starting };
}
