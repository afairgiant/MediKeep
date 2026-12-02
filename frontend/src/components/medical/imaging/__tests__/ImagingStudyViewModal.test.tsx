import { vi, describe, it, expect, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MantineProvider } from '@mantine/core';
import { MemoryRouter } from 'react-router-dom';
import '@testing-library/jest-dom';
import ImagingStudyViewModal from '../ImagingStudyViewModal';
import { makeStudy } from './fixtures';

const { getImagingStudySeries, navigate } = vi.hoisted(() => ({
  getImagingStudySeries: vi.fn(),
  navigate: vi.fn(),
}));

vi.mock('../../../../services/api', () => ({
  apiService: { getImagingStudySeries },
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
          procedureOptions={[{ value: '7', label: 'Knee arthroscopy' }]}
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

  it('opens a linked procedure by its label', async () => {
    renderModal({ procedure_id: 7 });

    await userEvent.click(screen.getByText('Knee arthroscopy'));

    expect(navigate).toHaveBeenCalledWith('/procedures?view=7');
    await waitFor(() => expect(getImagingStudySeries).toHaveBeenCalled());
  });

  it('shows a linked record as loading until its label arrives', async () => {
    renderModal({ encounter_id: 9 }, { linksLoading: true });

    expect(screen.getByText('Loading...')).toBeInTheDocument();
    await screen.findByText('Axial 5mm');
  });

  it('shows "Not specified" for links that are not set', async () => {
    renderModal();

    expect(screen.getAllByText('Not specified')).toHaveLength(3);
    await screen.findByText('Axial 5mm');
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
});
