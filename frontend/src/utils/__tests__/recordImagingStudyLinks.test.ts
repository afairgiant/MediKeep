import { beforeEach, describe, expect, it, vi } from 'vitest';

const api = vi.hoisted(() => ({
  createRecordImagingStudyLinksBulk: vi.fn(),
}));

vi.mock('../../services/api', () => ({ apiService: api }));
vi.mock('../../services/logger', () => ({
  default: { info: vi.fn(), error: vi.fn(), warn: vi.fn(), debug: vi.fn() },
}));
vi.mock('../notifyTranslated', () => ({ notifyWarning: vi.fn() }));

import { notifyWarning } from '../notifyTranslated';
import { linkPendingImagingStudiesOrWarn } from '../recordImagingStudyLinks';

describe('linkPendingImagingStudiesOrWarn', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    api.createRecordImagingStudyLinksBulk.mockResolvedValue([]);
  });

  it('makes no calls and no warning when nothing is pending', async () => {
    await linkPendingImagingStudiesOrWarn('procedures', 4, []);
    await linkPendingImagingStudiesOrWarn('procedures', 4, undefined);

    expect(api.createRecordImagingStudyLinksBulk).not.toHaveBeenCalled();
    expect(notifyWarning).not.toHaveBeenCalled();
  });

  it('links studies that share a note in one call', async () => {
    await linkPendingImagingStudiesOrWarn('conditions', 4, [
      { entityId: 1, relevanceNote: 'n', purpose: null },
      { entityId: 2, relevanceNote: null, purpose: null },
      { entityId: 3, relevanceNote: 'n', purpose: null },
    ]);

    expect(api.createRecordImagingStudyLinksBulk.mock.calls).toEqual([
      ['conditions', 4, { imaging_study_ids: [1, 3], relevance_note: 'n' }],
      ['conditions', 4, { imaging_study_ids: [2], relevance_note: null }],
    ]);
    expect(notifyWarning).not.toHaveBeenCalled();
  });

  it('carries on after a failed call and warns once', async () => {
    api.createRecordImagingStudyLinksBulk
      .mockRejectedValueOnce(new Error('down'))
      .mockRejectedValueOnce(new Error('down'));

    await linkPendingImagingStudiesOrWarn('procedures', 4, [
      { entityId: 1, relevanceNote: 'a', purpose: null },
      { entityId: 2, relevanceNote: 'b', purpose: null },
      { entityId: 3, relevanceNote: 'c', purpose: null },
    ]);

    expect(api.createRecordImagingStudyLinksBulk).toHaveBeenCalledTimes(3);
    expect(notifyWarning).toHaveBeenCalledTimes(1);
    expect(notifyWarning).toHaveBeenCalledWith(
      'common:recordRelationships.imagingStudyLinkFailed',
      { title: 'common:visits.notifications.relationshipLinkWarning' }
    );
  });
});
