import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useSearchParams } from 'react-router-dom';
import { useAuth } from '../../contexts/AuthContext';
import { clearSsoReauth, isExpectedSsoReauth } from '../../utils/ssoReauth';
import LoadingSpinner from '../ui/LoadingSpinner';
import { PublicRoute } from './ProtectedRoute';
import SSOCallback from './SSOCallback';

/**
 * The SSO callback is for signing in, so signed-in users are sent away, except
 * when this tab started the sign-in again to re-authenticate.
 */
const SSOCallbackRoute = () => {
  const { t } = useTranslation('common');
  const [searchParams] = useSearchParams();
  const { isLoading } = useAuth() as { isLoading: boolean };
  // Decided once, on arrival: the callback clears the URL parameters afterwards
  const [reauthenticating] = useState(() =>
    isExpectedSsoReauth(searchParams.get('state'))
  );

  useEffect(() => {
    if (reauthenticating) clearSsoReauth();
  }, [reauthenticating]);

  if (!reauthenticating) {
    return (
      <PublicRoute>
        <SSOCallback />
      </PublicRoute>
    );
  }
  // Wait for the current session to load, so it cannot overwrite the new one
  if (isLoading) {
    return <LoadingSpinner message={t('labels.loading')} fullPage />;
  }
  return <SSOCallback />;
};

export default SSOCallbackRoute;
