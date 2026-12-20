import { vi, describe, it, expect, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MantineProvider } from '@mantine/core';
import { MemoryRouter } from 'react-router-dom';
import '@testing-library/jest-dom';
import ImagingStudyViewModal from '../ImagingStudyViewModal';
import { makeStudy } from './fixtures';
import { getRememberedEditTab } from '../../../../utils/editTabHandoff';

const {
  getImagingStudySeries,
  getRecordEncounterLinks,
  getImagingStudyLinks,
  navigate,
} = vi.hoisted(() => ({
  getImagingStudySeries: vi.fn(),
  getRecordEncounterLinks: vi.fn(),
  getImagingStudyLinks: vi.fn(),
  navigate: vi.fn(),
}));

vi.mock('../../../../services/api', () => ({
  apiService: {
    getImagingStudySeries,
    getRecordEncounterLinks,
    getImagingStudyLinks,
  },
}));
vi.mock('../../../shared/RecordLinkCard', () => ({
  default: (props: Record<string, unknown>) => (
    <div data-testid="link-card">{JSON.stringify(props)}</div>
  ),
}));
vi.mock('../../../shared/RecordVisitsTab', () => ({
  default: (props: Record<string, unknown>) => (
    <div data-testid="visits-card">{JSON.stringify(props)}</div>
  ),
}));
vi.mock('../../../../services/logger', () => ({
  default: { error: vi.fn(), info: vi.fn(), warn: vi.fn(), debug: vi.fn() },
}));
vi.mock('../../../../hooks/useDateFormat', () => ({
  useDateFormat: () => ({
    formatLongDate: (date: string) => `long:${date}`,
  }),
}));
vi.mock('../../../../hooks/useTagColors', () => ({
  useTagColors: () => ({ getTagColor: () => null }),
}));
vi.mock('react-router-dom', async importOriginal => ({
  ...(await importOriginal<typeof import('react-router-dom')>()),
  useNavigate: () => navigate,
}));

const series = [
  {
    id: 11,
    series_instance_uid: '1.2.840.1.1',
    modality: 'CT',
    series_number: 2,
    series_description: 'Axial 5mm',
    instance_count: 118,
    instances: [],
  },
];

const renderModal = (overrides = {}, props = {}) => {
  const onEdit = vi.fn();
  const onClose = vi.fn();
  render(
    <MantineProvider>
      <MemoryRouter>
        <ImagingStudyViewModal
          isOpen
          onClose={onClose}
          study={makeStudy(overrides)}
          onEdit={onEdit}
          practitionerOptions={[{ value: '3', label: 'Dr. House' }]}
          {...props}
        />
      </MemoryRouter>
    </MantineProvider>
  );
  return { onEdit, onClose };
};

describe('ImagingStudyViewModal', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    getImagingStudySeries.mockResolvedValue(series);
    getRecordEncounterLinks.mockResolvedValue([]);
    getImagingStudyLinks.mockResolvedValue([]);
  });

  it('renders nothing without a study', () => {
    renderModal({}, { study: null });

    expect(screen.queryByText('Imaging Study Details')).not.toBeInTheDocument();
    expect(getImagingStudySeries).not.toHaveBeenCalled();
  });

  it('shows the details read from the files, the report and notes', async () => {
    renderModal();

    expect(screen.getByText('long:2026-03-04')).toBeInTheDocument();
    expect(screen.getByText('ACC-77')).toBeInTheDocument();
    expect(screen.getByText('Dr. Grey')).toBeInTheDocument();
    expect(screen.getByText('No acute findings.')).toBeInTheDocument();
    expect(screen.getByText('scan')).toBeInTheDocument();
    expect(
      await screen.findByText('Follow-up in six months')
    ).toBeInTheDocument();
    await screen.findByText('Axial 5mm');
  });

  it("heads a named study with its name and keeps the files' description", async () => {
    renderModal({ title: 'Before surgery' });

    expect(
      screen.getByRole('heading', { name: 'Before surgery' })
    ).toBeInTheDocument();
    expect(screen.getByText('CT Chest with contrast')).toBeInTheDocument();
    await screen.findByText('Axial 5mm');
  });

  it("does not repeat the files' description under an unnamed study's heading", async () => {
    renderModal();

    expect(screen.getAllByText('CT Chest with contrast')).toHaveLength(1);
    await screen.findByText('Axial 5mm');
  });

  it("loads and lists the study's series", async () => {
    renderModal();

    expect(await screen.findByText('Axial 5mm')).toBeInTheDocument();
    expect(screen.getByText('118')).toBeInTheDocument();
    expect(getImagingStudySeries).toHaveBeenCalledWith(4, expect.anything());
  });

  it('says so when the series list cannot load', async () => {
    getImagingStudySeries.mockRejectedValue(new Error('boom'));
    renderModal();

    expect(
      await screen.findByText('The series list could not be loaded.')
    ).toBeInTheDocument();
  });

  it('opens the practitioner by name', async () => {
    renderModal({ practitioner_id: 3 });

    await userEvent.click(screen.getByText('Dr. House'));

    expect(navigate).toHaveBeenCalledWith('/practitioners?view=3');
    await waitFor(() => expect(getImagingStudySeries).toHaveBeenCalled());
  });

  it('shows "Not specified" when no practitioner is set', async () => {
    renderModal();

    expect(screen.getByText('Not specified')).toBeInTheDocument();
    await screen.findByText('Axial 5mm');
  });

  it('shows a tab only for the kinds of record the study is linked to', async () => {
    getImagingStudyLinks.mockImplementation((_id: number, linkType: string) =>
      Promise.resolve(linkType === 'conditions' ? [{ id: 1 }] : [])
    );
    renderModal();

    expect(
      await screen.findByRole('tab', {
        name: 'shared:categories.conditions (1)',
      })
    ).toBeInTheDocument();
    expect(screen.queryByRole('tab', { name: /Visits/ })).toBeNull();
    expect(
      screen.queryByRole('tab', { name: /shared:categories\.procedures/ })
    ).toBeNull();
  });

  it("opens the read-only card of the study's linked conditions", async () => {
    getImagingStudyLinks.mockImplementation((_id: number, linkType: string) =>
      Promise.resolve(linkType === 'conditions' ? [{ id: 1 }] : [])
    );
    renderModal();

    await userEvent.click(
      await screen.findByRole('tab', { name: /shared:categories\.conditions/ })
    );

    expect(
      JSON.parse(screen.getByTestId('link-card').textContent ?? '{}')
    ).toMatchObject({
      kind: 'conditions',
      recordPath: 'imaging-studies',
      recordId: 4,
      isViewMode: true,
    });
  });

  it("opens the read-only card of the study's linked lab results", async () => {
    getImagingStudyLinks.mockImplementation((_id: number, linkType: string) =>
      Promise.resolve(linkType === 'lab-results' ? [{ id: 1 }, { id: 2 }] : [])
    );
    renderModal();

    await userEvent.click(
      await screen.findByRole('tab', { name: 'shared:tabs.labResults (2)' })
    );

    expect(
      JSON.parse(screen.getByTestId('link-card').textContent ?? '{}')
    ).toMatchObject({
      kind: 'labResults',
      recordPath: 'imaging-studies',
      recordId: 4,
      isViewMode: true,
    });
  });

  it('opens the study in the viewer', async () => {
    renderModal();

    expect(screen.getByRole('link', { name: 'Open Viewer' })).toHaveAttribute(
      'href',
      '/imaging-studies/4/viewer'
    );
  });

  it('hands the study to edit and closes', async () => {
    const { onEdit, onClose } = renderModal();

    await userEvent.click(screen.getByRole('button', { name: /edit/i }));

    expect(onEdit).toHaveBeenCalledWith(expect.objectContaining({ id: 4 }));
    expect(onClose).toHaveBeenCalled();
  });

  it('hands the open link tab to the edit form', async () => {
    getImagingStudyLinks.mockImplementation((_id: number, linkType: string) =>
      Promise.resolve(linkType === 'conditions' ? [{ id: 1 }] : [])
    );
    renderModal();
    await userEvent.click(
      await screen.findByRole('tab', { name: /shared:categories\.conditions/ })
    );

    await userEvent.click(screen.getByRole('button', { name: /edit/i }));

    expect(getRememberedEditTab('imagingStudies', 'details')).toBe(
      'conditions'
    );
  });
});
