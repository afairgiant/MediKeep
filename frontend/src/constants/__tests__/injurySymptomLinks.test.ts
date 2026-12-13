import { beforeEach, describe, expect, it, vi } from 'vitest';

import { linkPendingRecordLinksOrWarn } from '../../utils/pendingRecordLinks';
import { ownerLinkSource, recordSideLinkSource } from '../injurySymptomLinks';

const api = vi.hoisted(() => ({
  getInjuryLinks: vi.fn(),
  createInjuryLink: vi.fn(),
  updateInjuryLink: vi.fn(),
  deleteInjuryLink: vi.fn(),
  getRecordLinks: vi.fn(),
}));
const symptoms = vi.hoisted(() => ({
  getLinks: vi.fn(),
  createLink: vi.fn(),
  updateLink: vi.fn(),
  deleteLink: vi.fn(),
}));
vi.mock('../../services/api', () => ({ apiService: api }));
vi.mock('../../services/api/symptomApi', () => ({ symptomApi: symptoms }));

// In every row the link's id differs from the listed record's
const conditionOfInjury = {
  id: 7,
  injury_id: 3,
  condition_id: 42,
  relevance_note: 'Since the fall',
  condition: { id: 42, diagnosis: 'Tendinitis', status: 'active' },
};
const symptomOfMedication = {
  id: 8,
  symptom_id: 21,
  relationship_type: 'side_effect',
  relevance_note: null,
  symptom: {
    id: 21,
    symptom_name: 'Nausea',
    status: 'active',
    first_occurrence_date: '2025-01-02',
  },
};

describe('injury and symptom link sources', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("edits and removes on an injury's side by the linked record's id", async () => {
    api.getInjuryLinks.mockResolvedValue([conditionOfInjury]);
    const source = ownerLinkSource('injuries', 'conditions', 3, 1);

    const [row] = await source.loadRows();
    expect(row).toMatchObject({
      id: 7,
      targetId: 42,
      name: 'Tendinitis',
      status: 'active',
      relevanceNote: 'Since the fall',
    });

    await source.updateLink(row, { relevance_note: null });
    await source.removeLink(row);

    expect(api.updateInjuryLink).toHaveBeenCalledWith(3, 'conditions', 42, {
      relevance_note: null,
    });
    expect(api.deleteInjuryLink).toHaveBeenCalledWith(3, 'conditions', 42);
  });

  it("writes through the symptom's routes from the medication's side", async () => {
    api.getRecordLinks.mockResolvedValue([symptomOfMedication]);
    const source = recordSideLinkSource('symptoms', 'medications', 5, 1);

    const [row] = await source.loadRows();
    expect(row).toMatchObject({
      id: 8,
      targetId: 21,
      name: 'Nausea',
      date: '2025-01-02',
      purpose: 'side_effect',
    });

    await source.createLinks([22], 'Note', null);
    // Clearing the type puts the plain one back
    await source.updateLink(row, { relevance_note: 'New', purpose: null });
    await source.removeLink(row);

    expect(api.getRecordLinks).toHaveBeenCalledWith(
      'medications',
      5,
      'symptoms',
      undefined
    );
    expect(symptoms.createLink).toHaveBeenCalledWith(22, 'medications', {
      medication_id: 5,
      symptom_id: 22,
      relevance_note: 'Note',
      relationship_type: 'related_to',
    });
    expect(symptoms.updateLink).toHaveBeenCalledWith(21, 'medications', 5, {
      relevance_note: 'New',
      relationship_type: 'related_to',
    });
    expect(symptoms.deleteLink).toHaveBeenCalledWith(21, 'medications', 5);
  });

  it('sends a type for medication links only', async () => {
    await ownerLinkSource('symptoms', 'conditions', 21, 1).createLinks(
      [42],
      null,
      null
    );

    expect(symptoms.createLink).toHaveBeenCalledWith(21, 'conditions', {
      condition_id: 42,
      symptom_id: 21,
      relevance_note: null,
    });
  });

  it('saves what was chosen in an Add form, from either side', async () => {
    const chosen = (entityId: number, purpose: string | null = null) => [
      { entityId, relevanceNote: 'Note', purpose },
    ];

    await linkPendingRecordLinksOrWarn('injuries', 3, {
      medications: chosen(11),
      treatments: chosen(12),
    });
    await linkPendingRecordLinksOrWarn('medications', 5, {
      injuries: chosen(3),
      symptoms: chosen(21, 'helped_by'),
    });

    expect(api.createInjuryLink.mock.calls).toEqual([
      [3, 'medications', { medication_id: 11, relevance_note: 'Note' }],
      [3, 'treatments', { treatment_id: 12, relevance_note: 'Note' }],
      [3, 'medications', { medication_id: 5, relevance_note: 'Note' }],
    ]);
    expect(symptoms.createLink).toHaveBeenCalledWith(21, 'medications', {
      medication_id: 5,
      symptom_id: 21,
      relevance_note: 'Note',
      relationship_type: 'helped_by',
    });
  });
});
