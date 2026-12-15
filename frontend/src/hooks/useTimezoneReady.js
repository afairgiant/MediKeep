import { useSyncExternalStore } from 'react';
import { timezoneService } from '../services/timezoneService';

const subscribe = listener => timezoneService.subscribe(listener);
const getSnapshot = () => timezoneService.initialized;

/**
 * True once the server timezone has loaded. The component renders again when
 * it does, so dates worked out from the timezone (day keys, "today") are
 * redone. Include the value in the dependencies of a memo that uses them.
 */
export const useTimezoneReady = () =>
  useSyncExternalStore(subscribe, getSnapshot);
