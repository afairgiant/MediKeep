import type { ComponentProps } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import userEvent from '@testing-library/user-event';
import { Tabs } from '@mantine/core';
import '@testing-library/jest-dom';

import render, { act, screen, waitFor } from '../../../test-utils/render';
import RecordLinkTabButtons from '../RecordLinkTabButtons';
import type { RecordLinkPath } from '../../../constants/recordLinkKinds';
import type { PendingLink } from '../../../types/encounterLinks';

const api = vi.hoisted(() => ({
  getRecordEncounterLinks: vi.fn(),
  getRecordLabResultLinks: vi.fn(),
  getConditionMedicationLinks: vi.fn(),
  getMedicationConditions: vi.fn(),
  getRecordImagingStudyLinks: vi.fn(),
  getImagingStudyLinks: vi.fn(),
  getInjuryLinks: vi.fn(),
  getRecordLinks: vi.fn(),
  getLinks: vi.fn(),
}));
vi.mock('../../../services/api', () => ({ apiService: api }));
// A symptom's own links come from its own client
vi.mock('../../../services/api/symptomApi', () => ({
  symptomApi: { getLinks: api.getLinks },
}));

const pending = (n: number): PendingLink[] =>
  Array.from({ length: n }, (_, index) => ({
    entityId: index + 1,
    relevanceNote: null,
    purpose: null,
  }));

const renderTabs = (
  recordPath: RecordLinkPath,
  props: Partial<ComponentProps<typeof RecordLinkTabButtons>> = {}
) =>
  render(
    <Tabs value="x">
      <Tabs.List>
        <RecordLinkTabButtons
          {...({ recordPath, ...props } as ComponentProps<
            typeof RecordLinkTabButtons
          >)}
        />
      </Tabs.List>
    </Tabs>
  );

beforeEach(() => {
  Object.values(api).forEach(fn => fn.mockReset().mockResolvedValue([]));
});

describe('RecordLinkTabButtons - saved record', () => {
  // A kind without links has no tab, so every kind gets one link
  beforeEach(() => {
    Object.values(api).forEach(fn => fn.mockResolvedValue([{ id: 1 }]));
  });

  it('shows only the kinds with links when editing, and offers the rest under Link', async () => {
    Object.values(api).forEach(fn => fn.mockResolvedValue([]));
    api.getRecordEncounterLinks.mockResolvedValue([{ id: 1 }]);
    const onSelectTab = vi.fn();
    renderTabs('injuries', {
      recordId: 5,
      activeTab: 'basic',
      onSelectTab,
    });

    expect(
      await screen.findByRole('tab', { name: 'Visits (1)' })
    ).toBeInTheDocument();
    expect(screen.getAllByRole('tab')).toHaveLength(1);

    await userEvent.click(
      screen.getByRole('button', { name: 'common:buttons.link' })
    );
    await userEvent.click(
      await screen.findByRole('menuitem', {
        name: 'shared:categories.conditions',
        hidden: true,
      })
    );
    expect(onSelectTab).toHaveBeenCalledWith('conditions');
  });

  it.each([
    [
      'conditions',
      'getConditionMedicationLinks',
      'shared:categories.medications',
    ],
    ['medications', 'getMedicationConditions', 'shared:categories.conditions'],
    ['medications', 'getRecordLabResultLinks', 'shared:tabs.labResults'],
    ['procedures', 'getRecordLabResultLinks', 'shared:tabs.labResults'],
    ['conditions', 'getRecordEncounterLinks', 'Visits'],
    [
      'procedures',
      'getRecordImagingStudyLinks',
      'shared:categories.imaging_studies',
    ],
    [
      'conditions',
      'getRecordImagingStudyLinks',
      'shared:categories.imaging_studies',
    ],
    ['imaging-studies', 'getRecordEncounterLinks', 'Visits'],
  ] as const)(
    'shows the number of links of a %s record before a tab is opened (%s)',
    async (path, method, label) => {
      api[method].mockResolvedValue([{ id: 1 }, { id: 2 }]);
      renderTabs(path, { recordId: 5 });
      expect(
        await screen.findByRole('tab', { name: `${label} (2)` })
      ).toBeInTheDocument();
    }
  );

  it('asks each API with the record id, and only for the kinds the record has', async () => {
    renderTabs('injuries', { recordId: 5 });
    await screen.findByRole('tab', { name: 'Visits (1)' });
    expect(api.getRecordEncounterLinks).toHaveBeenCalledWith(
      'injuries',
      5,
      expect.anything()
    );
    expect(api.getRecordLabResultLinks).not.toHaveBeenCalled();
    expect(api.getConditionMedicationLinks).not.toHaveBeenCalled();
    expect(api.getMedicationConditions).not.toHaveBeenCalled();
    expect(screen.queryByRole('tab', { name: /labResults/ })).toBeNull();
  });

  it("asks a symptom's own routes, never the medication and condition ones", async () => {
    renderTabs('symptoms', { recordId: 5 });
    await screen.findByRole('tab', {
      name: 'shared:categories.conditions (1)',
    });
    expect(api.getLinks.mock.calls.map(call => call.slice(0, 2))).toEqual([
      [5, 'conditions'],
      [5, 'medications'],
      [5, 'treatments'],
    ]);
    expect(api.getMedicationConditions).not.toHaveBeenCalled();
    expect(api.getConditionMedicationLinks).not.toHaveBeenCalled();
  });

  it.each([
    ['conditions', ['injuries', 'symptoms']],
    ['medications', ['injuries', 'symptoms']],
    ['procedures', ['injuries']],
    ['treatments', ['injuries', 'symptoms']],
  ] as const)(
    "asks a %s record's own lists of its injuries and symptoms",
    async (path, owners) => {
      renderTabs(path, { recordId: 5 });
      await screen.findByRole('tab', {
        name: 'shared:categories.injuries (1)',
      });
      expect(
        api.getRecordLinks.mock.calls.map(call => call.slice(0, 3))
      ).toEqual(owners.map(owner => [path, 5, owner]));
    }
  );

  it('lists the kinds of a condition, medication and procedure in tab order', async () => {
    const order = async (path: RecordLinkPath) => {
      const { unmount } = renderTabs(path, { recordId: 5 });
      await screen.findAllByRole('tab');
      const names = screen.getAllByRole('tab').map(tab => tab.textContent);
      unmount();
      return names.map(name => name?.replace(/ \(\d+\)$/, ''));
    };
    expect(await order('conditions')).toEqual([
      'shared:categories.medications',
      'shared:tabs.labResults',
      'Visits',
      'shared:categories.imaging_studies',
      'shared:categories.injuries',
      'shared:categories.symptoms',
    ]);
    expect(await order('medications')).toEqual([
      'shared:categories.conditions',
      'shared:tabs.labResults',
      'Visits',
      'shared:categories.injuries',
      'shared:categories.symptoms',
    ]);
    expect(await order('procedures')).toEqual([
      'Visits',
      'shared:tabs.labResults',
      'shared:categories.imaging_studies',
      'shared:categories.injuries',
    ]);
    expect(await order('imaging-studies')).toEqual([
      'Visits',
      'shared:categories.procedures',
      'shared:categories.conditions',
      'shared:tabs.labResults',
    ]);
  });

  it("counts an imaging study's procedures, conditions and lab results from the study's own links", async () => {
    const counts: Record<string, number> = {
      procedures: 1,
      conditions: 2,
      'lab-results': 3,
    };
    api.getImagingStudyLinks.mockImplementation((_id, linkType) =>
      Promise.resolve(
        Array.from({ length: counts[linkType] }, (_, id) => ({ id }))
      )
    );
    renderTabs('imaging-studies', { recordId: 7 });

    expect(
      await screen.findByRole('tab', {
        name: 'shared:categories.procedures (1)',
      })
    ).toBeInTheDocument();
    expect(
      screen.getByRole('tab', { name: 'shared:categories.conditions (2)' })
    ).toBeInTheDocument();
    expect(
      await screen.findByRole('tab', { name: 'shared:tabs.labResults (3)' })
    ).toBeInTheDocument();
    expect(api.getImagingStudyLinks).toHaveBeenCalledWith(
      7,
      'conditions',
      expect.anything()
    );
    expect(api.getImagingStudyLinks).toHaveBeenCalledWith(
      7,
      'lab-results',
      expect.anything()
    );
    expect(api.getMedicationConditions).not.toHaveBeenCalled();
    expect(api.getRecordLabResultLinks).not.toHaveBeenCalled();
    expect(api.getRecordImagingStudyLinks).not.toHaveBeenCalled();
  });
});

describe('RecordLinkTabButtons - record not saved yet', () => {
  it('counts the chosen links of each kind and makes no API calls', () => {
    renderTabs('conditions', {
      pendingLinks: {
        medications: pending(1),
        labResults: pending(2),
        visits: pending(3),
      },
      activeTab: 'medications',
    });
    expect(
      screen.getByRole('tab', { name: 'shared:categories.medications (1)' })
    ).toBeInTheDocument();
    expect(
      screen.getByRole('tab', { name: 'shared:tabs.labResults (2)' })
    ).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: 'Visits (3)' })).toBeInTheDocument();
    Object.values(api).forEach(fn => expect(fn).not.toHaveBeenCalled());
  });

  it('shows only the kinds with links in the Add form', () => {
    renderTabs('medications', { pendingLinks: { conditions: pending(1) } });
    expect(
      screen.getByRole('tab', { name: 'shared:categories.conditions (1)' })
    ).toBeInTheDocument();
    expect(screen.queryByRole('tab', { name: /labResults/ })).toBeNull();
  });
});

describe('RecordLinkTabButtons - read-only dialog of a saved record', () => {
  const settled = async () => {
    await waitFor(() => expect(api.getRecordEncounterLinks).toHaveBeenCalled());
    await act(async () => {
      await Promise.resolve();
    });
  };

  it('shows no tab until every count has loaded, then only the kinds with links', async () => {
    let resolveLabResults: (_rows: unknown[]) => void = () => undefined;
    api.getRecordLabResultLinks.mockReturnValue(
      new Promise<unknown[]>(resolve => (resolveLabResults = resolve))
    );
    api.getConditionMedicationLinks.mockResolvedValue([{ id: 1 }]);
    api.getRecordEncounterLinks.mockResolvedValue([]);
    renderTabs('conditions', { recordId: 5, isViewMode: true });

    // Medications already has a link, but its tab waits for the slowest count
    await settled();
    expect(screen.queryAllByRole('tab')).toHaveLength(0);

    resolveLabResults([]);
    expect(
      await screen.findByRole('tab', {
        name: 'shared:categories.medications (1)',
      })
    ).toBeInTheDocument();
    expect(screen.getAllByRole('tab')).toHaveLength(1);
  });

  it('keeps the tab of a kind whose count could not be loaded, without a number', async () => {
    api.getRecordLabResultLinks.mockRejectedValue(new Error('boom'));
    api.getConditionMedicationLinks.mockResolvedValue([]);
    api.getRecordEncounterLinks.mockResolvedValue([]);
    renderTabs('conditions', { recordId: 5, isViewMode: true });

    expect(
      await screen.findByRole('tab', { name: 'shared:tabs.labResults' })
    ).toBeInTheDocument();
    expect(screen.getAllByRole('tab')).toHaveLength(1);
  });

  it('shows no tab for a record without links', async () => {
    renderTabs('procedures', { recordId: 5, isViewMode: true });
    await settled();
    expect(screen.queryAllByRole('tab')).toHaveLength(0);
  });

  it('does not ask again for counts the edit form reuses after the view dialog', async () => {
    api.getRecordEncounterLinks.mockResolvedValue([{ id: 1 }]);
    const view = renderTabs('injuries', { recordId: 5, isViewMode: true });
    await screen.findByRole('tab', { name: 'Visits (1)' });
    view.unmount();

    renderTabs('injuries', {
      recordId: 5,
      activeTab: 'basic',
      onSelectTab: vi.fn(),
    });

    expect(
      await screen.findByRole('tab', { name: 'Visits (1)' })
    ).toBeInTheDocument();
    expect(api.getRecordEncounterLinks).toHaveBeenCalledTimes(1);
  });
});
