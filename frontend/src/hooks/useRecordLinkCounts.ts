import {
  RECORD_LINK_KINDS,
  type RecordLinkKind,
  type RecordLinkPath,
} from '../constants/recordLinkKinds';
import { recordLinkSource } from '../constants/recordLinkSources';
import {
  linkCountKey,
  useLinkCounts,
  useLoadLinkCounts,
  type LinkCountState,
} from '../utils/linkCountStore';
import type { PendingLink } from '../types/encounterLinks';

/** Key of a record's count of one kind of link, shared with the card that changes it. */
export const recordLinkCountKey = (
  path: RecordLinkPath,
  recordId: number | null | undefined,
  kind: RecordLinkKind
) => linkCountKey(path, recordId, kind);

/**
 * How many links a record has of each of its kinds. For a saved record the counts are
 * loaded up front (a card only loads when its tab is opened) and kept current by the
 * cards, and each is `loading` until it arrives; for a new record they are the number of
 * links chosen so far.
 */
export const useRecordLinkCounts = (
  path: RecordLinkPath,
  recordId: number | null | undefined,
  pendingLinks: Partial<Record<RecordLinkKind, PendingLink[]>> = {}
): Partial<Record<RecordLinkKind, LinkCountState>> => {
  const kinds = RECORD_LINK_KINDS[path];
  const keys = kinds.map(kind => recordLinkCountKey(path, recordId, kind));

  useLoadLinkCounts(
    kinds.map((kind, index) => ({
      key: keys[index],
      load: async signal =>
        (
          await recordLinkSource(kind, path, recordId as number, null).loadRows(
            signal
          )
        ).length,
    })),
    Boolean(recordId)
  );

  const stored = useLinkCounts(keys, Boolean(recordId));
  return Object.fromEntries(
    kinds.map((kind, index) => [
      kind,
      recordId
        ? stored[index]
        : { count: pendingLinks[kind]?.length ?? 0, loading: false },
    ])
  );
};
