/**
 * Simple Authentication Service for current backend
 * Works with the existing Medical Records backend API
 */

import logger from '../logger';
import { env } from '../../config/env';
import { isAdminRole } from '../../utils/authUtils';

/** The refusal shape every auth caller reads: our text plus the code that selects it. */
const authFailure = (errorData, fallback) => ({
  success: false,
  error: errorData.message || fallback,
  errorCode: errorData.error_code || null,
  data: errorData.data ?? null,
});

class SimpleAuthService {
  constructor() {
    // Try to use the proxy first, fallback to direct backend
    this.baseURL = env.DEV
      ? '/api/v1' // Use proxy in development
      : '/api/v1'; // Use relative path in production
    this.directBackendURL = env.PROD
      ? '/api/v1'
      : 'http://localhost:8000/api/v1'; // Fallback for development
    this.tokenKey = 'token';
    this.userKey = 'user';
    this.workingBaseURL = null;
  } // Make API request with fallback
  async makeRequest(endpoint, options = {}) {
    // Pull `signal` out so we can react to AbortError separately from other
    // fetch errors (don't log, don't fire /health ping on intentional abort).
    const { signal, singleAttempt = false, ...fetchOptions } = options;
    // Direct backend first, then the proxy; a single attempt reuses whichever answered last
    const bases = singleAttempt
      ? [this.workingBaseURL || this.directBackendURL]
      : [this.directBackendURL, this.baseURL];
    const urls = bases.map(base => `${base}${endpoint}`);

    let lastError = null;

    for (let i = 0; i < urls.length; i++) {
      const url = urls[i];
      const started = performance.now();
      try {
        logger.info(`Attempting request ${i + 1}/${urls.length}`, {
          url,
          attempt: i + 1,
          totalUrls: urls.length,
          category: 'auth_connection',
        });

        // Create timeout promise - longer for SSO operations
        const isSSO = url.includes('/sso/');
        const timeout = isSSO ? 30000 : 15000; // 30s for SSO, 15s for regular auth
        const timeoutPromise = new Promise((_, reject) => {
          setTimeout(() => reject(new Error('Request timeout')), timeout);
        });

        const fetchPromise = fetch(url, {
          ...fetchOptions,
          credentials: 'include',
          signal,
        });
        const response = await Promise.race([fetchPromise, timeoutPromise]);

        logger.info(`Response received from ${url}`, {
          url,
          status: response.status,
          statusText: response.statusText,
          elapsedMs: Math.round(performance.now() - started),
          category: 'auth_connection',
        });

        this.workingBaseURL = bases[i];
        // Return response regardless of status (let caller handle HTTP errors)
        return response;
      } catch (error) {
        // Intentional abort (component unmount, auto-retry supersede, manual
        // retry click) -- propagate immediately without logging, pinging, or
        // trying the next URL. The caller is responsible for the cleanup.
        if (error.name === 'AbortError') {
          throw error;
        }
        // If the external signal was aborted but the timeout race won first,
        // the rejected error won't carry name === 'AbortError'. Normalize so
        // downstream callers that key off error.name treat this as an abort.
        if (signal?.aborted) {
          throw typeof DOMException === 'function'
            ? new DOMException('The operation was aborted.', 'AbortError')
            : Object.assign(new Error('The operation was aborted.'), {
                name: 'AbortError',
              });
        }
        // The backend FrontendLogRequest schema ignores unknown top-level fields,
        // so enrichment goes under `details` (captured as-is) and the stack goes
        // under the declared `stack_trace` field.
        logger.warn(`Failed to connect to ${url}`, {
          category: 'auth_connection_failure',
          stack_trace: error.stack,
          details: {
            url,
            error: error.message,
            errorName: error.name,
            errorCause: error.cause?.message,
            elapsedMs: Math.round(performance.now() - started),
            navigatorOnline:
              typeof navigator !== 'undefined' ? navigator.onLine : null,
            hasServiceWorker:
              typeof navigator !== 'undefined' &&
              !!navigator.serviceWorker?.controller,
            pageOrigin:
              typeof window !== 'undefined' ? window.location.origin : null,
          },
        });
        lastError = error;

        // Continue to next URL if this one fails
        if (i < urls.length - 1) {
          logger.info(`Trying next URL in fallback sequence`, {
            category: 'auth_connection',
            details: { failedUrl: url, nextAttempt: i + 2 },
          });
          continue;
        }
      }
    }

    // All fallback URLs failed. Fire a short correlation ping to /health
    // (no credentials, backend's root /health endpoint) to distinguish
    // "server unreachable" from "only /api/v1/auth/* is blocked". Derive the
    // ping origin from urls[0] (primary attempt) so this works in dev mode
    // where that URL is absolute to the backend; in prod urls[0] is relative
    // and resolves to the same origin as the page.
    let pingURL = '/health';
    try {
      const baseOrigin =
        typeof window !== 'undefined' ? window.location.origin : undefined;
      const targetOrigin = new URL(urls[0], baseOrigin).origin;
      pingURL = `${targetOrigin}/health`;
    } catch {
      // Fall through with relative /health as a best-effort
    }

    // Fire-and-forget: the ping is purely diagnostic and must not delay the
    // throw (or block the caller's await for up to the 3s ping timeout). It
    // logs its own result, correlated with the failure below by `endpoint`.
    void (async () => {
      const pingStarted = performance.now();
      let pingStatus = 'not_attempted';
      let pingElapsedMs = null;
      try {
        const pingPromise = fetch(pingURL, {
          method: 'GET',
          credentials: 'omit',
        });
        const pingTimeout = new Promise((_, reject) => {
          setTimeout(() => reject(new Error('Ping timeout')), 3000);
        });
        const pingResponse = await Promise.race([pingPromise, pingTimeout]);
        pingStatus = `ok_${pingResponse.status}`;
      } catch (pingError) {
        pingStatus = `failed_${pingError.name || 'Error'}`;
      } finally {
        pingElapsedMs = Math.round(performance.now() - pingStarted);
      }
      logger.info('Connectivity ping result after auth endpoint failure', {
        category: 'auth_connection_failure',
        details: { endpoint, pingURL, pingStatus, pingElapsedMs },
      });
    })();

    logger.error('All API endpoints failed', {
      category: 'auth_connection_failure',
      details: {
        endpoint,
        lastError: lastError?.message,
        lastErrorName: lastError?.name,
        pingURL,
      },
    });

    throw new Error(
      `All API endpoints failed. Last error: ${lastError?.message || 'Unknown error'}`
    );
  }

  // Parse JWT payload (used to extract user info from login response body)
  parseJWT(token) {
    try {
      if (!token || token.split('.').length !== 3) return null;

      const base64Url = token.split('.')[1];
      const base64 = base64Url.replace(/-/g, '+').replace(/_/g, '/');
      const jsonPayload = decodeURIComponent(
        atob(base64)
          .split('')
          .map(c => '%' + ('00' + c.charCodeAt(0).toString(16)).slice(-2))
          .join('')
      );

      return JSON.parse(jsonPayload);
    } catch (error) {
      logger.error('Error parsing JWT token', {
        error: error.message,
        category: 'auth_token_parse_error',
      });
      return null;
    }
  }
  /** The result of a completed sign-in, from a login or two-factor response body. */
  buildLoginResult(data) {
    logger.info('Login successful', {
      hasToken: !!data.access_token,
      tokenType: data.token_type,
      category: 'auth_login_success',
    });

    if (!data.access_token) {
      return {
        success: false,
        error: 'No access token received',
      };
    }

    // Extract user info from the JWT in the response body (token itself is in HttpOnly cookie)
    const payload = this.parseJWT(data.access_token);
    logger.info('Token payload extracted from access token', {
      userId: payload?.user_id,
      username: payload?.sub,
      role: payload?.role,
      hasExpiry: !!payload?.exp,
      category: 'auth_token_info',
    });

    const user = {
      id: payload.user_id,
      username: payload.sub,
      role: payload.role || 'user',
      fullName: payload.full_name || payload.sub,
      isAdmin: isAdminRole(payload.role),
    };

    return {
      success: true,
      user,
      token: null,
      tokenExpiry: null,
      sessionTimeoutMinutes: data.session_timeout_minutes || 120,
      mustChangePassword: data.must_change_password || false,
      backupCodesRemaining: data.backup_codes_remaining ?? null,
    };
  }

  /**
   * Finish a sign-in that returned mfaRequired.
   *
   * @param {string} mfaTicket - from the login result
   * @param {string} code - authenticator or backup code as typed
   * @param {'totp'|'backup_code'} method
   * @param {boolean} [rememberDevice] - skip this step on this browser next time
   */
  async verifyTwoFactor(mfaTicket, code, method, rememberDevice = false) {
    try {
      // One attempt: a resent code is already used and would read as a wrong code
      const response = await this.makeRequest('/auth/two-factor/verify', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          mfa_ticket: mfaTicket,
          code,
          method,
          remember_device: rememberDevice,
        }),
        singleAttempt: true,
      });

      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        logger.warn('Second factor rejected', {
          status: response.status,
          errorCode: errorData.error_code || null,
          category: 'auth_login_mfa_failure',
        });
        return authFailure(
          errorData,
          `HTTP ${response.status}: Verification failed`
        );
      }

      return this.buildLoginResult(await response.json());
    } catch (error) {
      logger.error('Second factor verification error', {
        error: error.message,
        category: 'auth_login_mfa_error',
      });
      return {
        success: false,
        error: error.message || 'Network error during verification',
        errorCode: null,
      };
    }
  }

  // Login user
  async login(credentials) {
    try {
      logger.info('Attempting user login', {
        username: credentials.username,
        category: 'auth_login_attempt',
      });

      const formData = new URLSearchParams();
      formData.append('username', credentials.username);
      formData.append('password', credentials.password);

      const response = await this.makeRequest('/auth/login', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/x-www-form-urlencoded',
        },
        body: formData,
      });

      logger.info('Login response received', {
        status: response.status,
        statusText: response.statusText,
        category: 'auth_login_response',
      });

      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        logger.error('Login failed', {
          status: response.status,
          errorData,
          category: 'auth_login_failure',
        });
        return authFailure(
          errorData,
          `HTTP ${response.status}: Login failed`
        );
      }

      const data = await response.json();

      if (data.mfa_required === true) {
        logger.info('Password accepted, second factor required', {
          category: 'auth_login_mfa_required',
        });
        return {
          success: true,
          mfaRequired: true,
          mfaTicket: data.mfa_ticket,
          methods: data.methods || [],
          rememberDeviceDays: data.remember_device_days || 0,
        };
      }

      return this.buildLoginResult(data);
    } catch (error) {
      logger.error('Login error occurred', {
        error: error.message,
        errorType: error.constructor.name,
        category: 'auth_login_error',
      });
      return {
        success: false,
        error: error.message || 'Network error during login',
      };
    }
  } // Register user
  async register(userData) {
    try {
      logger.info('Attempting user registration', {
        username: userData.username,
        role: userData.role || 'user',
        hasEmail: !!userData.email,
        category: 'auth_registration_attempt',
      });

      const registrationData = {
        ...userData,
      };

      const response = await this.makeRequest('/auth/register', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify(registrationData),
      });

      logger.info('Registration response received', {
        status: response.status,
        statusText: response.statusText,
        username: userData.username,
        category: 'auth_registration_attempt',
      });

      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        logger.error('Registration failed', {
          status: response.status,
          errorData,
          username: userData.username,
          category: 'auth_registration_failure',
        });
        return {
          success: false,
          error: errorData.detail || errorData.message || 'Registration failed',
        };
      }

      const data = await response.json();
      logger.info('Registration successful', {
        username: userData.username,
        userId: data?.id || data?.user_id,
        category: 'auth_registration_success',
      });

      return {
        success: true,
        data,
      };
    } catch (error) {
      logger.error('Registration error occurred', {
        error: error.message,
        errorType: error.constructor.name,
        username: userData.username,
        category: 'auth_registration_failure',
      });
      return {
        success: false,
        error: error.message || 'Network error during registration',
      };
    }
  }

  /**
   * The current user, or null when the server says there is no session.
   *
   * Throws when we could not ask at all. Those are different facts and the
   * caller needs both: under SSO_AUTO_REDIRECT, "no session" is a visitor who
   * should be sent to the identity provider, while "we could not ask" is a
   * network blip that must not bounce anyone anywhere.
   *
   * This used to catch everything and return null, which collapsed the two --
   * a failed fetch at startup was indistinguishable from a valid "you are not
   * signed in", so a blip during boot silently redirected the user off-site.
   */
  async getCurrentUser() {
    const response = await this.makeRequest('/users/me', {
      method: 'GET',
      headers: { 'Content-Type': 'application/json' },
    });

    if (response.ok) {
      return await response.json();
    }

    // Non-2xx means the cookie/session is invalid or the user was deleted.
    // The server answered; the answer is "no".
    return null;
  }

  // Refresh token (not implemented for this simple auth system)
  async refreshToken() {
    logger.warn('Token refresh not implemented for simple auth system', {
      category: 'auth_refresh_token',
    });
    return { success: false, error: 'Token refresh not supported' };
  }

  /**
   * End the server-side session.
   *
   * Throws when the server did not clear the cookie. That matters more than it
   * looks: makeRequest returns non-ok responses to the caller rather than
   * throwing ("let caller handle HTTP errors"), so this method used to swallow a
   * 500 from /auth/logout entirely. The client would clear its own state,
   * clear_auth_cookie would never run, and the HttpOnly cookie would stay valid --
   * the user is shown a logged-out UI while still holding a live session. Under
   * SSO_AUTO_REDIRECT that is unrecoverable rather than merely wrong.
   */
  async logout() {
    logger.info('Logging out user', { category: 'auth_logout' });

    const response = await this.makeRequest('/auth/logout', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
    });

    if (!response.ok) {
      logger.error('Backend logout rejected the request', {
        status: response.status,
        category: 'auth_logout',
      });
      throw new Error(`Logout failed with status ${response.status}`);
    }
  }

  getAuthHeaders() {
    return { 'Content-Type': 'application/json' };
  }

  // Check if user registration is enabled
  async checkRegistrationEnabled({ signal } = {}) {
    try {
      const response = await this.makeRequest('/auth/registration-status', {
        method: 'GET',
        headers: { 'Content-Type': 'application/json' },
        signal,
      });

      if (!response.ok) {
        logger.error('Failed to check registration status', {
          status: response.status,
          category: 'auth_registration_check',
        });
        // error:true lets the caller distinguish "fetch failed" from "backend says disabled"
        return { registration_enabled: false, error: true };
      }

      const data = await response.json();
      logger.info('Registration status checked', {
        enabled: data.registration_enabled,
        category: 'auth_registration_check',
      });
      return data;
    } catch (error) {
      // Let AbortError propagate so the caller's retry/cleanup can distinguish
      // "fetch aborted intentionally" from "fetch failed for real".
      if (error.name === 'AbortError') {
        throw error;
      }
      logger.error('Error checking registration status', {
        error: error.message,
        category: 'auth_registration_check',
      });
      return { registration_enabled: false, error: true };
    }
  }

  // SSO Methods

  // Check if SSO is available and get configuration
  async getSSOConfig({ signal } = {}) {
    try {
      logger.info('Checking SSO configuration', {
        category: 'sso_config_check',
      });

      const response = await this.makeRequest('/auth/sso/config', {
        method: 'GET',
        headers: { 'Content-Type': 'application/json' },
        signal,
      });

      if (!response.ok) {
        logger.warn('Failed to get SSO config', {
          status: response.status,
          category: 'sso_config_check',
        });
        // error:true lets the caller distinguish "fetch failed" from "backend says SSO off"
        return { enabled: false, error: true };
      }

      const data = await response.json();
      logger.info('SSO configuration retrieved', {
        enabled: data.enabled,
        provider: data.provider_type,
        registration_enabled: data.registration_enabled,
        category: 'sso_config_check',
      });
      return data;
    } catch (error) {
      // Let AbortError propagate so the caller's retry/cleanup can distinguish
      // "fetch aborted intentionally" from "fetch failed for real".
      if (error.name === 'AbortError') {
        throw error;
      }
      logger.error('Error checking SSO config', {
        error: error.message,
        category: 'sso_config_check',
      });
      return { enabled: false, error: true };
    }
  }

  /**
   * Initiate SSO login
   * @param {string|null} [returnUrl] - where to go after signing in
   */
  async initiateSSOLogin(returnUrl = null) {
    try {
      logger.info('Initiating SSO login', {
        returnUrl,
        category: 'sso_initiate',
      });

      const params = new URLSearchParams();
      if (returnUrl) {
        params.append('return_url', returnUrl);
      }

      const url = `/auth/sso/initiate${params.toString() ? '?' + params.toString() : ''}`;
      const response = await this.makeRequest(url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
      });

      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));

        // Seconds, as a string. Absent whenever a reverse proxy strips it, and
        // absent in development regardless: makeRequest tries the direct backend
        // origin first, which is cross-origin from the dev server, and only the
        // headers named in the API's CORS expose list are readable there.
        // Callers must treat it as optional and fall back to generic copy.
        const retryAfter = Number.parseInt(
          response.headers.get('Retry-After') ?? '',
          10
        );

        // This app's error envelope is `message`, not `detail`. Every
        // HTTPException is rewritten by the global handler before it leaves the
        // server, which copies `detail` into `message`. Reading `detail` here
        // discarded the server's text on every failure of this endpoint -- the
        // rate limit's wait time and the return_url rejection alike -- and left
        // every one of them showing the same generic fallback below.
        const error = new Error(
          errorData.message || 'Failed to start SSO authentication'
        );
        error.status = response.status;
        error.errorCode = errorData.error_code || null;
        error.retryAfterSeconds = Number.isFinite(retryAfter)
          ? retryAfter
          : null;

        // Structured fields rather than the whole payload: `message` is
        // server-rendered text and this is what anyone debugging actually reads.
        logger.error('Failed to initiate SSO', {
          status: error.status,
          errorCode: error.errorCode,
          retryAfterSeconds: error.retryAfterSeconds,
          category: 'sso_initiate',
        });
        throw error;
      }

      const data = await response.json();
      logger.info('SSO initiation successful', {
        provider: data.provider,
        hasAuthUrl: !!data.auth_url,
        category: 'sso_initiate',
      });

      return data;
    } catch (error) {
      logger.error('SSO initiation error', {
        error: error.message,
        category: 'sso_initiate',
      });
      throw error;
    }
  }

  // Complete SSO authentication from callback
  async completeSSOAuth(code, state) {
    try {
      logger.info('Completing SSO authentication', {
        hasCode: !!code,
        hasState: !!state,
        category: 'sso_callback',
      });

      // Send OAuth code and state in POST body for security (not URL)
      const response = await this.makeRequest('/auth/sso/callback', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          code: code,
          state: state,
        }),
      });

      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        logger.error('SSO callback failed', {
          status: response.status,
          errorData,
          category: 'sso_callback',
        });

        const error = new Error(
          errorData.message || 'SSO authentication failed'
        );
        error.status = response.status;
        error.errorCode = errorData.error_code || null;
        throw error;
      }

      const data = await response.json();

      // Check if this is a conflict response
      if (data.conflict) {
        logger.info('SSO conflict detected', {
          hasExistingUser: !!data.existing_user_info,
          hasSSOUser: !!data.sso_user_info,
          category: 'sso_callback',
        });

        return {
          success: true,
          conflict: true,
          existing_user_info: data.existing_user_info,
          sso_user_info: data.sso_user_info,
          temp_token: data.temp_token,
        };
      }

      logger.info('SSO authentication successful', {
        isNewUser: data.is_new_user,
        authMethod: data.user?.auth_method,
        category: 'sso_callback',
      });

      const enrichedUser = data.user
        ? {
            id: data.user.id,
            username: data.user.username,
            email: data.user.email,
            fullName: data.user.full_name,
            role: data.user.role,
            authMethod: data.user.auth_method,
            isAdmin: isAdminRole(data.user.role),
          }
        : null;

      return {
        success: true,
        user: enrichedUser,
        token: null,
        isNewUser: data.is_new_user,
        mustChangePassword: data.must_change_password || false,
        // The deep link /auth/sso/initiate was given, carried through the state
        // entry. Keyed to the OAuth state parameter, so it survives private
        // browsing and disabled storage where sessionStorage does not.
        // Untrusted - the backend stores and echoes it verbatim; validate before
        // navigating.
        returnUrl: data.return_url || null,
      };
    } catch (error) {
      logger.error('SSO callback error', {
        error: error.message,
        category: 'sso_callback',
      });
      return {
        success: false,
        error: error.message,
        errorCode: error.errorCode || null,
      };
    }
  }

  // Test SSO connection (admin function)
  async testSSOConnection() {
    try {
      logger.info('Testing SSO connection', {
        category: 'sso_test',
      });

      const response = await this.makeRequest('/auth/sso/test-connection', {
        method: 'POST',
        headers: await this.getAuthHeaders(),
      });

      if (!response.ok) {
        logger.error('SSO connection test failed', {
          status: response.status,
          category: 'sso_test',
        });
        return { success: false, message: 'Connection test failed' };
      }

      const data = await response.json();
      logger.info('SSO connection test result', {
        success: data.success,
        category: 'sso_test',
      });
      return data;
    } catch (error) {
      logger.error('SSO connection test error', {
        error: error.message,
        category: 'sso_test',
      });
      return { success: false, message: error.message };
    }
  }

  // A link needs the account's password, and a code when it has two-factor on
  async resolveSSOConflict(
    tempToken,
    action,
    preference,
    { password, code } = {}
  ) {
    try {
      logger.info('Resolving SSO account conflict', {
        action,
        preference,
        category: 'sso_conflict',
      });

      const response = await this.makeRequest('/auth/sso/resolve-conflict', {
        method: 'POST',
        // A retry would resend a one-time code the first attempt may have spent
        singleAttempt: true,
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          temp_token: tempToken,
          action: action,
          preference: preference,
          password,
          code,
        }),
      });

      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        logger.error('SSO conflict resolution failed', {
          status: response.status,
          error: errorData,
          category: 'sso_conflict',
        });

        return authFailure(errorData, 'Failed to resolve account conflict');
      }

      const data = await response.json();

      logger.info('SSO conflict resolved successfully', {
        hasToken: !!data.access_token,
        hasUser: !!data.user,
        category: 'sso_conflict',
      });

      // Prepare the result in the expected format
      return {
        success: true,
        user: {
          ...data.user,
          // Ensure isAdmin property is set based on role
          isAdmin: isAdminRole(data.user.role),
        },
        token: data.access_token,
        isNewUser: data.is_new_user,
        mustChangePassword: data.must_change_password || false,
        // See completeSSOAuth - same field, same caveat.
        returnUrl: data.return_url || null,
      };
    } catch (error) {
      logger.error('SSO conflict resolution error', {
        error: error.message,
        category: 'sso_conflict',
      });
      return { success: false, error: error.message };
    }
  }
}

// Export singleton instance
export const authService = new SimpleAuthService();
export default authService;
