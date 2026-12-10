import { useEffect, useRef } from 'react';
import {
  notifyError as notifyErrorJs,
  notifySuccess as notifySuccessJs,
} from '../../../utils/notifyTranslated';

type Notify = (_key: string, _options: { title: string }) => void;
const notifySuccess = notifySuccessJs as Notify;
const notifyError = notifyErrorJs as Notify;

export type ImportOutcome = 'done' | 'failed' | null;

/**
 * Notifies once an import reaches an outcome while its window is closed, so it does
 * not end unseen. The keys are full translation keys, namespace included.
 */
export const useNotifyWhenClosed = (
  isOpen: boolean,
  outcome: ImportOutcome,
  titleKey: string,
  doneKey: string,
  failedKey: string
) => {
  const isOpenRef = useRef(isOpen);

  useEffect(() => {
    isOpenRef.current = isOpen;
  }, [isOpen]);

  useEffect(() => {
    if (!outcome || isOpenRef.current) return;
    const notify = outcome === 'done' ? notifySuccess : notifyError;
    notify(outcome === 'done' ? doneKey : failedKey, { title: titleKey });
  }, [outcome, titleKey, doneKey, failedKey]);
};
