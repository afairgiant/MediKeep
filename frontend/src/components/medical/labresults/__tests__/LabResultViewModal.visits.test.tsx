import type { ComponentType } from 'react';
import { vi } from 'vitest';
import render, { screen, waitFor } from '../../../../test-utils/render';
import userEvent from '@testing-library/user-event';
import '@testing-library/jest-dom';
import RawLabResultViewModal from '../LabResultViewModal';
import { apiService } from '../../../../services/api';

/** A link tab's name, with or without its "(n)" count. */
const withCount = (name: string) =>
  new RegExp(`^${name.replace(/\./g, '\\.')}( \\(\\d+\\))?$`);

// The JS component infers every destructured prop as required; the test passes a subset.
const LabResultViewModal = RawLabResultViewModal as unknown as ComponentType<
  Record<string, unknown>
>;

vi.mock('../../../../hooks/useTagColors', () => ({
  useTagColors: () => ({ getTagColor: () => 'blue' }),
}));
vi.mock('../TestComponentsTab', () => ({ default: () => <div /> }));
vi.mock('../../../shared/RecordVisitsCard', () => ({
  default: (props: {
    recordType: string;
    recordId?: number;
    isViewMode?: boolean;
  }) => (
    <div
      data-testid="visits-card"
      data-record-type={props.recordType}
      data-record-id={props.recordId}
      data-view-mode={String(Boolean(props.isViewMode))}
    />
  ),
}));

// Visits the lab result is linked to (the Visits count comes from this request)
let visitRows: unknown[] = [];
let visitsSpy: ReturnType<typeof vi.spyOn>;
// Imaging studies linked to the lab result, loaded the same way
let studyRows: unknown[] = [];
let studiesSpy: ReturnType<typeof vi.spyOn>;
beforeEach(() => {
  visitRows = [];
  studyRows = [];
  visitsSpy = vi
    .spyOn(apiService, 'getLabResultEncounters')
    .mockImplementation(() => Promise.resolve(visitRows));
  studiesSpy = vi
    .spyOn(apiService, 'getRecordImagingStudyLinks')
    .mockImplementation(() => Promise.resolve(studyRows));
});
afterEach(() => {
  visitsSpy.mockRestore();
  studiesSpy.mockRestore();
});

const renderModal = (initialTab: string) =>
  render(
    <LabResultViewModal
      isOpen
      onClose={vi.fn()}
      labResult={{
        id: 5,
        test_name: 'CBC Panel',
        status: 'completed',
        tags: [],
      }}
      practitioners={[]}
      isGroupedResult
      initialTab={initialTab}
    />
  );

describe('LabResultViewModal - linked-record tabs', () => {
  it('shows a tab only for the linked record types that have links, and no Relationships tab', async () => {
    visitRows = [{ id: 1 }];
    render(
      <LabResultViewModal
        isOpen
        onClose={vi.fn()}
        labResult={{ id: 5, test_name: 'CBC', status: 'completed', tags: [] }}
        practitioners={[]}
        isGroupedResult
        initialTab="overview"
        labResultConditions={{ 5: [{ id: 1 }] }}
        labResultMedications={{ 5: [] }}
        labResultProcedures={{ 5: [] }}
        labResultTreatments={{ 5: [] }}
      />
    );
    expect(
      await screen.findByRole('tab', {
        name: 'shared:categories.conditions (1)',
      })
    ).toBeInTheDocument();
    expect(
      await screen.findByRole('tab', { name: 'Visits (1)' })
    ).toBeInTheDocument();
    ['medications', 'procedures', 'treatments'].forEach(name =>
      expect(
        screen.queryByRole('tab', {
          name: withCount(`shared:categories.${name}`),
        })
      ).toBeNull()
    );
    expect(screen.queryByRole('tab', { name: /elationships/ })).toBeNull();
    expect(
      screen.queryByRole('button', { name: 'common:buttons.link' })
    ).toBeNull();
  });

  // A list is absent while it loads and null when its load failed
  type Links = unknown[] | null | undefined;
  const linksOf = (links: Links) => (links === undefined ? {} : { 5: links });
  const modalWithCounts = (
    counts: {
      conditions?: Links;
      medications?: Links;
      procedures?: Links;
      treatments?: Links;
    },
    initialTab = 'overview'
  ) => (
    <LabResultViewModal
      isOpen
      onClose={vi.fn()}
      labResult={{ id: 5, test_name: 'CBC', status: 'completed', tags: [] }}
      practitioners={[]}
      isGroupedResult
      initialTab={initialTab}
      labResultConditions={linksOf(counts.conditions)}
      labResultMedications={linksOf(counts.medications)}
      labResultProcedures={linksOf(counts.procedures)}
      labResultTreatments={linksOf(counts.treatments)}
    />
  );
  const renderWithCounts = (
    counts: Parameters<typeof modalWithCounts>[0],
    initialTab?: string
  ) => render(modalWithCounts(counts, initialTab));

  it('shows no linked-record tabs for a lab result without links', async () => {
    renderWithCounts({
      conditions: [],
      medications: [],
      procedures: [],
      treatments: [],
    });
    await waitFor(() =>
      expect(screen.queryByRole('tab', { name: /^Visits/ })).toBeNull()
    );
    ['conditions', 'medications', 'procedures', 'treatments'].forEach(name =>
      expect(
        screen.queryByRole('tab', {
          name: withCount(`shared:categories.${name}`),
        })
      ).toBeNull()
    );
  });

  it('keeps the tab of a type whose links could not be loaded, without a number', async () => {
    renderWithCounts({
      conditions: null,
      medications: [],
      procedures: [],
      treatments: [],
    });
    expect(
      await screen.findByRole('tab', { name: 'shared:categories.conditions' })
    ).toBeInTheDocument();
    expect(
      screen.queryByRole('tab', {
        name: withCount('shared:categories.medications'),
      })
    ).toBeNull();
  });

  it('shows no linked-record tab until every list has loaded, then only the ones with links', async () => {
    visitRows = [];
    const { rerender } = renderWithCounts({
      conditions: [{ id: 1 }],
      medications: [],
      procedures: [],
      treatments: undefined,
    });
    await waitFor(() => expect(visitsSpy).toHaveBeenCalled());
    expect(screen.queryByRole('tab', { name: /categories/ })).toBeNull();

    rerender(
      modalWithCounts({
        conditions: [{ id: 1 }],
        medications: [],
        procedures: [],
        treatments: [],
      })
    );
    expect(
      await screen.findByRole('tab', {
        name: 'shared:categories.conditions (1)',
      })
    ).toBeInTheDocument();
    expect(screen.queryByRole('tab', { name: /medications/ })).toBeNull();
  });

  it('keeps the tab it was opened on while the lists load', () => {
    renderWithCounts({}, 'rel-conditions');
    expect(
      screen.getByRole('tab', { name: 'shared:categories.conditions' })
    ).toBeInTheDocument();
  });

  it('shows a read-only Visits card for the viewed lab result on the Visits tab', () => {
    renderModal('rel-visits');
    const card = screen.getByTestId('visits-card');
    expect(card).toHaveAttribute('data-record-type', 'labResults');
    expect(card).toHaveAttribute('data-record-id', '5');
    expect(card).toHaveAttribute('data-view-mode', 'true');
  });

  it('shows the Visits card even when the patient has no other records to link', () => {
    // No conditions, medications, procedures or treatments are passed in
    renderModal('rel-visits');
    expect(screen.getByTestId('visits-card')).toBeInTheDocument();
  });

  it('does not mount the Visits card while another tab is open', () => {
    renderModal('overview');
    expect(screen.queryByTestId('visits-card')).toBeNull();
  });
});

describe('LabResultViewModal - tab numbers', () => {
  it('shows the number of saved links on each tab and loads them when it opens', async () => {
    const fetchers = {
      fetchLabResultConditions: vi.fn(),
      fetchLabResultMedications: vi.fn(),
      fetchLabResultProcedures: vi.fn(),
      fetchLabResultTreatments: vi.fn(),
    };
    render(
      <LabResultViewModal
        isOpen
        onClose={vi.fn()}
        labResult={{
          id: 5,
          test_name: 'CBC Panel',
          status: 'completed',
          tags: [],
        }}
        practitioners={[]}
        isGroupedResult
        initialTab="overview"
        labResultConditions={{ 5: [{ id: 1 }] }}
        labResultMedications={{ 5: [{ id: 1 }, { id: 2 }] }}
        labResultProcedures={{ 5: [] }}
        labResultTreatments={{ 5: [] }}
        {...fetchers}
      />
    );
    // The tabs wait for the Visits count too
    expect(
      await screen.findByRole('tab', {
        name: 'shared:categories.conditions (1)',
      })
    ).toBeInTheDocument();
    expect(
      screen.getByRole('tab', { name: 'shared:categories.medications (2)' })
    ).toBeInTheDocument();
    // A type without links has no tab
    expect(
      screen.queryByRole('tab', {
        name: withCount('shared:categories.procedures'),
      })
    ).toBeNull();
    Object.values(fetchers).forEach(fetcher =>
      expect(fetcher).toHaveBeenCalledWith(5)
    );
  });
});

describe('LabResultViewModal - imaging studies tab (#1439)', () => {
  it("counts the lab result's imaging studies and lists them read-only", async () => {
    studyRows = [
      {
        id: 3,
        imaging_study_id: 8,
        entity_id: 5,
        relevance_note: null,
        imaging_study_name: 'CT CHEST',
        imaging_study_date: '2026-05-01',
      },
    ];
    renderModal('overview');

    const tab = await screen.findByRole('tab', {
      name: 'shared:categories.imaging_studies (1)',
    });
    expect(studiesSpy).toHaveBeenCalledWith(
      'lab-results',
      5,
      expect.anything()
    );

    await userEvent.click(tab);
    expect(await screen.findByText('CT CHEST')).toBeInTheDocument();
    expect(
      screen.queryByRole('button', { name: /link|add/i })
    ).not.toBeInTheDocument();
  });

  it('has no imaging studies tab without linked studies', async () => {
    render(
      <LabResultViewModal
        isOpen
        onClose={vi.fn()}
        labResult={{ id: 5, test_name: 'CBC', status: 'completed', tags: [] }}
        practitioners={[]}
        isGroupedResult
        initialTab="overview"
        labResultConditions={{ 5: [{ id: 1 }] }}
        labResultMedications={{ 5: [] }}
        labResultProcedures={{ 5: [] }}
        labResultTreatments={{ 5: [] }}
      />
    );
    // Tabs show only once every count has settled, the imaging one included
    expect(
      await screen.findByRole('tab', {
        name: 'shared:categories.conditions (1)',
      })
    ).toBeInTheDocument();
    expect(studiesSpy).toHaveBeenCalled();
    expect(
      screen.queryByRole('tab', {
        name: withCount('shared:categories.imaging_studies'),
      })
    ).toBeNull();
  });
});
