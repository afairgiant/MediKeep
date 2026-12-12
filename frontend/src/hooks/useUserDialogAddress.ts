import { useEffect, useRef } from 'react';
import { useLocation, useNavigate, useSearchParams } from 'react-router-dom';
import {
  USER_DIALOG_TABS,
  type UserDialogTab,
} from '../components/admin/userDetails/types';

/** The user id in a deep link, or null when it is not one. */
const parseUserId = (value: string | null): number | null =>
  value && /^[1-9]\d{0,9}$/.test(value) ? Number(value) : null;

const isTab = (value: string | null): value is UserDialogTab =>
  (USER_DIALOG_TABS as readonly string[]).includes(value ?? '');

/**
 * The per-user dialog, opened by the address (`?user=<id>&tab=<tab>`), so it can
 * be linked to and Back closes it.
 */
export const useUserDialogAddress = () => {
  const navigate = useNavigate();
  const location = useLocation();
  const [searchParams, setSearchParams] = useSearchParams();

  const userId = parseUserId(searchParams.get('user'));
  const requested = searchParams.get('tab');
  const tab: UserDialogTab = isTab(requested) ? requested : USER_DIALOG_TABS[0];

  const withDialog =
    (id: number, next: UserDialogTab) => (previous: URLSearchParams) => {
      const params = new URLSearchParams(previous);
      params.set('user', String(id));
      params.set('tab', next);
      return params;
    };

  // A new history entry, so that Back closes the dialog
  const open = (id: number, first: UserDialogTab = USER_DIALOG_TABS[0]) => {
    setSearchParams(withDialog(id, first), { state: { userDialog: true } });
  };

  const changeTab = (next: UserDialogTab) => {
    if (userId === null) return;
    setSearchParams(withDialog(userId, next), {
      replace: true,
      state: location.state,
    });
  };

  // The browser goes back a moment after being asked, so ask only once
  const closing = useRef(false);
  useEffect(() => {
    closing.current = false;
  }, [location.key]);

  const close = () => {
    if (closing.current) return;
    closing.current = true;
    // Opened from this page: take its entry off the history again
    if ((location.state as { userDialog?: boolean } | null)?.userDialog) {
      navigate(-1);
      return;
    }
    // Reached by a link: there is no entry of ours to go back to
    setSearchParams(
      previous => {
        const params = new URLSearchParams(previous);
        params.delete('user');
        params.delete('tab');
        return params;
      },
      { replace: true }
    );
  };

  return { userId, tab, open, changeTab, close };
};
