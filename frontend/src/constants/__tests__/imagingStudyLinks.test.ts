import { beforeEach, describe, expect, it, vi } from 'vitest';

import {
  imagingStudyLinkSource,
  recordImagingStudyLinkSource,
  recordImagingStudyRow,
} from '../imagingStudyLinks';

const api = vi.hoisted(() => ({
  getRecordImagingStudyLinks: vi.fn(),
  createRecordImagingStudyLinksBulk: vi.fn(),
  updateRecordImagingStudyLink: vi.fn(),
  deleteRecordImagingStudyLink: vi.fn(),
  getImagingStudyLinks: vi.fn(),
  createImagingStudyLinksBulk: vi.fn(),
  updateImagingStudyLink: vi.fn(),
  deleteImagingStudyLink: vi.fn(),
  getPatientImagingStudies: vi.fn(),
  getPatientProcedures: vi.fn(),
  getPatientConditions: vi.fn(),
  getPatientLabResults: vi.fn(),
}));
vi.mock('../../services/api', () => ({ apiService: api }));
vi.mock('../../services/api/symptomApi', () => ({ symptomApi: {} }));

beforeEach(() => {
  Object.values(api).forEach(fn => fn.mockReset());
});

// Shaped like ImagingStudyLinkResponse in app/schemas/imaging_study.py
const RESPONSE = {
  id: 11,
  imaging_study_id: 3,
  entity_id: 8,
  relevance_note: 'pre-op scan',
  entity_name: 'Knee arthroscopy',
  entity_date: '2026-02-03',
  entity_status: 'completed',
  imaging_study_name: 'MR KNEE',
  imaging_study_date: '2026-02-01',
};

describe('recordImagingStudyRow', () => {
  it('maps the study side of a link to a row', () => {
    expect(recordImagingStudyRow(RESPONSE)).toEqual({
      id: 11,
      targetId: 3,
      name: 'MR KNEE',
      date: '2026-02-01',
      status: null,
      relevanceNote: 'pre-op scan',
      purpose: null,
    });
  });

  it('falls back to the id when the study has no name', () => {
    expect(
      recordImagingStudyRow({ ...RESPONSE, imaging_study_name: null }).name
    ).toBe('#3');
  });
});

describe('recordImagingStudyLinkSource', () => {
  const source = recordImagingStudyLinkSource('procedures', 8, 7);

  it("lists the procedure's studies as rows", async () => {
    api.getRecordImagingStudyLinks.mockResolvedValue([RESPONSE]);

    const rows = await source.loadRows();

    expect(api.getRecordImagingStudyLinks).toHaveBeenCalledWith(
      'procedures',
      8,
      undefined
    );
    expect(rows.map(row => row.name)).toEqual(['MR KNEE']);
  });

  it("offers the patient's studies, and nothing without a patient", async () => {
    api.getPatientImagingStudies.mockResolvedValue([
      { id: 3, title: null, study_description: 'MR KNEE', study_date: null },
    ]);

    expect(await source.fetchCandidates()).toEqual([
      { id: 3, label: 'MR KNEE' },
    ]);
    expect(api.getPatientImagingStudies).toHaveBeenCalledWith(7, undefined);
    expect(
      await recordImagingStudyLinkSource(
        'procedures',
        8,
        null
      ).fetchCandidates()
    ).toEqual([]);
  });

  it('links several studies in one call, then edits and removes by link id', async () => {
    const row = recordImagingStudyRow(RESPONSE);

    await source.createLinks([3, 4], 'n', null);
    await source.updateLink(row, { relevance_note: 'edited' });
    await source.removeLink(row);

    expect(api.createRecordImagingStudyLinksBulk).toHaveBeenCalledWith(
      'procedures',
      8,
      { imaging_study_ids: [3, 4], relevance_note: 'n' }
    );
    expect(api.updateRecordImagingStudyLink).toHaveBeenCalledWith(
      'procedures',
      8,
      11,
      { relevance_note: 'edited' }
    );
    expect(api.deleteRecordImagingStudyLink).toHaveBeenCalledWith(
      'procedures',
      8,
      11
    );
  });
});

describe('imagingStudyLinkSource', () => {
  it.each([
    ['procedures', 'procedures', 'getPatientProcedures'],
    ['conditions', 'conditions', 'getPatientConditions'],
    ['labResults', 'lab-results', 'getPatientLabResults'],
  ] as const)(
    "reads and writes the study's %s links and offers the patient's records",
    async (kind, linkType, candidateMethod) => {
      const source = imagingStudyLinkSource(kind, 3, 7);
      api.getImagingStudyLinks.mockResolvedValue([RESPONSE]);
      api[candidateMethod].mockResolvedValue([]);

      const rows = await source.loadRows();
      await source.fetchCandidates();
      await source.createLinks([8], null, 'baseline');
      await source.updateLink(rows[0], { relevance_note: null });
      await source.removeLink(rows[0]);

      expect(rows[0]).toMatchObject({
        id: 11,
        targetId: 8,
        name: 'Knee arthroscopy',
        date: '2026-02-03',
        status: 'completed',
      });
      expect(api.getImagingStudyLinks).toHaveBeenCalledWith(
        3,
        linkType,
        undefined
      );
      expect(api[candidateMethod]).toHaveBeenCalledWith(7, undefined);
      expect(api.createImagingStudyLinksBulk).toHaveBeenCalledWith(
        3,
        linkType,
        { entity_ids: [8], relevance_note: null }
      );
      expect(api.updateImagingStudyLink).toHaveBeenCalledWith(3, linkType, 11, {
        relevance_note: null,
      });
      expect(api.deleteImagingStudyLink).toHaveBeenCalledWith(3, linkType, 11);
    }
  );
});
