/**
 * Marks a sign-in that a signed-in user started again to prove who they are.
 *
 * The SSO callback normally turns signed-in visitors away. It lets through only the
 * one `state` this tab asked for, so a callback link made by someone else still
 * cannot change who an already signed-in user is.
 */
const KEY = 'medikeep_sso_reauth_state';

export const expectSsoReauth = (state: string): void => {
  try {
    sessionStorage.setItem(KEY, state);
  } catch {
    // Storage unavailable: the callback treats it as an ordinary visit
  }
};

export const isExpectedSsoReauth = (state: string | null): boolean => {
  try {
    return state !== null && sessionStorage.getItem(KEY) === state;
  } catch {
    return false;
  }
};

export const clearSsoReauth = (): void => {
  try {
    sessionStorage.removeItem(KEY);
  } catch {
    // Storage unavailable: nothing was saved
  }
};
