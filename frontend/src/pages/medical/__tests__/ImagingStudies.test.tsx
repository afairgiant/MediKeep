import { vi, describe, it, expect, beforeEach } from 'vitest';
import type { FormEvent, ReactNode } from 'react';
import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { MantineProvider } from '@mantine/core';
import type {
  ImagingStudy,
  ImagingStudyFormData,
} from '../../../types/imaging';
import {
  deferred,
  makeStudy,
} from '../../../components/medical/imaging/__tests__/fixtures';

const {
  useMedicalData,
  useViewModalNavigation,
  permissions,
  updateItem,
  deleteItem,
  view,
  setFormError,
  refreshData,
  getImagingStudy,
} = vi.hoisted(() => ({
  useMedicalData: vi.fn(),
  useViewModalNavigation: vi.fn(),
  permissions: { isViewOnly: false, viewOnlyTooltip: undefined },
  updateItem: vi.fn(),
  deleteItem: vi.fn(),
  view: { mode: 'cards' },
  setFormError: vi.fn(),
  refreshData: vi.fn(),
  getImagingStudy: vi.fn(),
}));

interface PageActionStub {
  label: string;
  onClick: () => void;
  disabled: boolean;
}

interface DataManagementStub {
  filters: { type: string };
  updateFilter: (_key: string, _value: string) => void;
}

interface FormStubProps {
  isOpen: boolean;
  formData: ImagingStudyFormData;
  onFieldChange: (_name: string, _value: string) => void;
  onSubmit: (_event: FormEvent) => void;
  onClose: () => void;
  practitioners: { name: string }[];
  patientId?: number | null;
}

interface CardStubProps {
  study: ImagingStudy;
  onEdit: (_study: ImagingStudy) => void;
  onDelete: (_id: number) => void;
  disableActions: boolean;
}

vi.mock('../../../hooks/useMedicalData', () => ({ useMedicalData }));
vi.mock('../../../hooks/useViewModalNavigation', () => ({
  useViewModalNavigation,
}));
vi.mock('../../../hooks/usePersistedViewMode', () => ({
  usePersistedViewMode: () => [view.mode, vi.fn()],
}));
vi.mock('../../../components/adapters', () => ({
  ResponsiveTable: ({
    data,
    onSort,
  }: {
    data: ImagingStudy[];
    onSort: (_field: string) => void;
  }) => (
    <div>
      <button onClick={() => onSort('body_part')}>sort-body-part</button>
      <button onClick={() => onSort('name')}>sort-name</button>
      <span data-testid="table-rows">
        {data.map(row => row.body_part).join('|')}
      </span>
    </div>
  ),
}));
vi.mock('../../../hooks/usePagination', () => ({
  usePagination: () => ({
    page: 1,
    setPage: vi.fn(),
    pageSize: 20,
    handlePageSizeChange: vi.fn(),
    paginateData: (data: unknown[]) => data,
    totalPages: () => 1,
    resetPage: vi.fn(),
    clampPage: vi.fn(),
    PAGE_SIZE_OPTIONS: [{ value: '20', label: '20' }],
  }),
}));
vi.mock('../../../hooks/usePatientPermissions', () => ({
  usePatientPermissions: () => permissions,
}));
vi.mock('../../../hooks/useDateFormat', () => ({
  useDateFormat: () => ({
    formatDate: (value: string | null) => value ?? '',
  }),
}));
vi.mock('../../../hooks/useGlobalData', () => ({
  usePractitioners: () => ({ practitioners: [{ id: 5, name: 'Dr. Lee' }] }),
}));
vi.mock('../../../services/api', () => ({
  apiService: {
    getImagingStudies: vi.fn(),
    getPatientImagingStudies: vi.fn(),
    updateImagingStudy: vi.fn(),
    deleteImagingStudy: vi.fn(),
    getImagingStudy,
  },
}));
vi.mock('../../../services/logger', () => ({
  default: { info: vi.fn(), error: vi.fn(), warn: vi.fn(), debug: vi.fn() },
}));
vi.mock('../../../components', () => ({
  PageHeader: ({ title }: { title: string }) => <div>{title}</div>,
}));
vi.mock('../../../components/shared/PaginationControls', () => ({
  default: () => null,
}));
vi.mock('../../../components/shared/MedicalPageFilters', () => ({
  default: ({ dataManagement }: { dataManagement: DataManagementStub }) => (
    <div>
      <span data-testid="type-filter">{dataManagement.filters.type}</span>
      <button onClick={() => dataManagement.updateFilter('type', 'MR')}>
        filter-MR
      </button>
    </div>
  ),
}));
vi.mock('../../../components/shared/MedicalPageActions', () => ({
  default: ({
    primaryAction,
    secondaryActions = [],
  }: {
    primaryAction: PageActionStub;
    secondaryActions?: PageActionStub[];
  }) => (
    <>
      {[primaryAction, ...secondaryActions].map(action => (
        <button
          key={action.label}
          onClick={action.onClick}
          disabled={action.disabled}
        >
          {action.label}
        </button>
      ))}
    </>
  ),
}));
vi.mock('../../../components/shared/EmptyState', () => ({
  default: ({ noDataMessage }: { noDataMessage: string }) => (
    <div data-testid="empty-state">{noDataMessage}</div>
  ),
}));
vi.mock('../../../components/shared/MedicalPageAlerts', () => ({
  default: () => null,
}));
vi.mock('../../../components/shared/MedicalPageLoading', () => ({
  default: ({ message }: { message: string }) => (
    <div data-testid="loading">{message}</div>
  ),
}));
vi.mock('../../../components/shared/AnimatedCardGrid', () => ({
  default: ({
    items,
    renderCard,
  }: {
    items: ImagingStudy[];
    renderCard: (_item: ImagingStudy) => ReactNode;
  }) => (
    <div>
      {items.map(item => (
        <div key={item.id}>{renderCard(item)}</div>
      ))}
    </div>
  ),
}));
vi.mock('../../../components/medical/imaging', () => ({
  ImagingStudyCard: ({
    study,
    onEdit,
    onDelete,
    disableActions,
  }: CardStubProps) => (
    <div data-testid={`study-card-${study.id}`}>
      {study.study_description}
      <button onClick={() => onEdit(study)} disabled={disableActions}>
        edit-{study.id}
      </button>
      <button onClick={() => onDelete(study.id)} disabled={disableActions}>
        delete-{study.id}
      </button>
    </div>
  ),
  ImagingStudyViewModal: () => null,
  ImagingImportModal: (props: {
    isOpen: boolean;
    patientId: number;
    patientName: string;
    studies: ImagingStudy[];
    onImported: () => void;
    onEditStudy: (_studyId: number) => void;
    onClose: () => void;
  }) =>
    props.isOpen ? (
      <div data-testid="import-modal">
        {props.patientId}:{props.patientName}
        <span data-testid="import-studies">
          {props.studies.map(item => `${item.id}:${item.title}`).join('|')}
        </span>
        <button onClick={props.onImported}>finish-import</button>
        <button onClick={() => props.onEditStudy(7)}>edit-imported</button>
        <button onClick={props.onClose}>close-import</button>
      </div>
    ) : null,
  ImagingAttachmentScanModal: (props: {
    isOpen: boolean;
    patientId: number;
    patientName: string;
    studies: ImagingStudy[];
    onImported: () => void;
    onEditStudy: (_studyId: number) => void;
    onClose: () => void;
  }) =>
    props.isOpen ? (
      <div data-testid="scan-modal">
        {props.patientId}:{props.patientName}
        <span data-testid="scan-studies">
          {props.studies.map(item => item.id).join('|')}
        </span>
        <button onClick={props.onImported}>finish-scan</button>
        <button onClick={() => props.onEditStudy(7)}>edit-scanned</button>
        <button onClick={props.onClose}>close-scan</button>
      </div>
    ) : null,
  ImagingStudyFormWrapper: (props: FormStubProps) =>
    props.isOpen ? (
      <form data-testid="form" onSubmit={props.onSubmit}>
        <span data-testid="form-patient">{props.patientId}</span>
        <span data-testid="practitioner-options">
          {props.practitioners.map(p => p.name).join('|')}
        </span>
        <input
          data-testid="input-title"
          value={props.formData.title}
          onChange={e => props.onFieldChange('title', e.target.value)}
        />
        <input
          data-testid="input-notes"
          value={props.formData.notes}
          onChange={e => props.onFieldChange('notes', e.target.value)}
        />
        <button type="submit">submit</button>
        <button type="button" onClick={props.onClose}>
          close
        </button>
      </form>
    ) : null,
}));

import ImagingStudies from '../ImagingStudies';

const study = makeStudy({
  id: 1,
  study_description: 'CT Chest',
  modalities: ['CT'],
  notes: 'Old note',
  report_text: 'Report',
  practitioner_id: 5,
});

function setup({
  items = [study],
  listLoading = false,
  patientId = 1,
}: { items?: ImagingStudy[]; listLoading?: boolean; patientId?: number } = {}) {
  useMedicalData.mockReturnValue({
    items,
    currentPatient: { id: patientId, first_name: 'Ada', last_name: 'Byron' },
    refreshData,
    listLoading,
    error: null,
    successMessage: null,
    updateItem,
    deleteItem,
    clearError: vi.fn(),
    formError: null,
    setFormError,
  });
  useViewModalNavigation.mockReturnValue({
    isOpen: false,
    viewingItem: null,
    openModal: vi.fn(),
    closeModal: vi.fn(),
  });
}

const page = () => (
  <MantineProvider>
    <MemoryRouter>
      <ImagingStudies />
    </MemoryRouter>
  </MantineProvider>
);

describe('ImagingStudies page', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    permissions.isViewOnly = false;
    view.mode = 'cards';
    updateItem.mockResolvedValue({ id: 1 });
    deleteItem.mockResolvedValue(true);
  });

  it('shows the loader while the list loads', () => {
    setup({ listLoading: true, items: [] });
    render(page());

    expect(screen.getByTestId('loading')).toHaveTextContent(
      'Loading imaging studies...'
    );
  });

  it('renders a card per study', () => {
    setup();
    render(page());

    expect(screen.getByTestId('study-card-1')).toHaveTextContent('CT Chest');
  });

  it('explains that studies come from imports when there are none', () => {
    setup({ items: [] });
    render(page());

    expect(screen.getByTestId('empty-state')).toHaveTextContent(
      'Imaging studies appear here once you import DICOM files.'
    );
  });

  it("gives the form the practitioners and the study's patient for its link tabs", async () => {
    setup();
    render(page());

    await userEvent.click(screen.getByText('edit-1'));

    expect(screen.getByTestId('form-patient')).toHaveTextContent('1');
    expect(screen.getByTestId('practitioner-options')).toHaveTextContent(
      'Dr. Lee'
    );
  });

  it('sorts the whole filtered list when a table column is clicked', async () => {
    view.mode = 'table';
    setup({
      items: [
        makeStudy({ id: 1, body_part: 'KNEE', study_date: '2026-03-01' }),
        makeStudy({ id: 2, body_part: 'ANKLE', study_date: '2026-02-01' }),
      ],
    });
    render(page());

    expect(screen.getByTestId('table-rows')).toHaveTextContent('KNEE|ANKLE');

    await userEvent.click(screen.getByText('sort-body-part'));

    expect(screen.getByTestId('table-rows')).toHaveTextContent('ANKLE|KNEE');
  });

  it("sorts by the name shown, which may be the user's rather than the files'", async () => {
    view.mode = 'table';
    setup({
      items: [
        makeStudy({
          id: 1,
          title: 'Zeta',
          study_description: 'Alpha',
          body_part: 'KNEE',
          study_date: '2026-03-01',
        }),
        makeStudy({
          id: 2,
          study_description: 'Beta',
          body_part: 'ANKLE',
          study_date: '2026-02-01',
        }),
      ],
    });
    render(page());

    await userEvent.click(screen.getByText('sort-name'));

    expect(screen.getByTestId('table-rows')).toHaveTextContent('ANKLE|KNEE');
  });

  it('does not close a newer edit when an earlier save finishes', async () => {
    let finishSave: (_value: unknown) => void = () => {};
    updateItem.mockReturnValue(
      new Promise(resolve => {
        finishSave = resolve;
      })
    );
    setup({
      items: [
        makeStudy({ id: 1, notes: 'First' }),
        makeStudy({ id: 2, notes: 'Second' }),
      ],
    });
    render(page());

    await userEvent.click(screen.getByText('edit-1'));
    await userEvent.click(screen.getByText('submit'));
    await userEvent.click(screen.getByText('close'));
    await userEvent.click(screen.getByText('edit-2'));
    await act(async () => finishSave({ id: 1 }));

    expect(screen.getByTestId('input-notes')).toHaveValue('Second');
  });

  it('drops an earlier save failure once another study is open', async () => {
    let finishSave: (_value: unknown) => void = () => {};
    updateItem.mockReturnValue(
      new Promise(resolve => {
        finishSave = resolve;
      })
    );
    setup({
      items: [
        makeStudy({ id: 1, notes: 'First' }),
        makeStudy({ id: 2, notes: 'Second' }),
      ],
    });
    render(page());

    await userEvent.click(screen.getByText('edit-1'));
    await userEvent.click(screen.getByText('submit'));
    await userEvent.click(screen.getByText('close'));
    await userEvent.click(screen.getByText('edit-2'));
    setFormError.mockClear();
    await act(async () => finishSave(false));

    expect(setFormError).toHaveBeenCalledWith(null);
    expect(screen.getByTestId('input-notes')).toHaveValue('Second');
  });

  it('keeps a save failure on the form that submitted it', async () => {
    updateItem.mockResolvedValue(false);
    setup();
    render(page());

    await userEvent.click(screen.getByText('edit-1'));
    setFormError.mockClear();
    await userEvent.click(screen.getByText('submit'));

    expect(setFormError).not.toHaveBeenCalled();
    expect(screen.getByTestId('form')).toBeInTheDocument();
  });

  it('closes an open edit when the patient changes', async () => {
    setup();
    const { rerender } = render(page());
    await userEvent.click(screen.getByText('edit-1'));
    expect(screen.getByTestId('form')).toBeInTheDocument();

    setup({ patientId: 2 });
    rerender(page());

    expect(screen.queryByTestId('form')).not.toBeInTheDocument();
  });

  it('sends the edited fields, without reloading the list', async () => {
    setup();
    render(page());

    await userEvent.click(screen.getByText('edit-1'));
    const notes = screen.getByTestId('input-notes');
    await userEvent.clear(notes);
    await userEvent.type(notes, 'New note');
    await userEvent.type(screen.getByTestId('input-title'), 'Before surgery');
    await userEvent.click(screen.getByText('submit'));

    await waitFor(() =>
      expect(updateItem).toHaveBeenCalledWith(1, {
        title: 'Before surgery',
        notes: 'New note',
        report_text: 'Report',
        practitioner_id: 5,
        tags: ['scan'],
      })
    );
    expect(screen.queryByTestId('form')).not.toBeInTheDocument();
  });

  it('sends emptied text fields as null', async () => {
    setup();
    render(page());

    await userEvent.click(screen.getByText('edit-1'));
    await userEvent.clear(screen.getByTestId('input-notes'));
    await userEvent.click(screen.getByText('submit'));

    await waitFor(() =>
      expect(updateItem).toHaveBeenCalledWith(
        1,
        expect.objectContaining({ notes: null })
      )
    );
  });

  it('keeps the form open when the update fails', async () => {
    updateItem.mockResolvedValue(false);
    setup();
    render(page());

    await userEvent.click(screen.getByText('edit-1'));
    await userEvent.click(screen.getByText('submit'));

    await waitFor(() => expect(updateItem).toHaveBeenCalled());
    expect(screen.getByTestId('form')).toBeInTheDocument();
  });

  it('deletes a study by id', async () => {
    setup();
    render(page());

    await userEvent.click(screen.getByText('delete-1'));

    expect(deleteItem).toHaveBeenCalledWith(1);
  });

  it('clears a modality filter once no study has that modality', async () => {
    const mr = makeStudy({ id: 2, modalities: ['MR'] });
    setup({ items: [study, mr] });
    const { rerender } = render(page());

    await userEvent.click(screen.getByText('filter-MR'));
    expect(screen.getByTestId('type-filter')).toHaveTextContent('MR');

    setup({ items: [study] });
    rerender(page());

    await waitFor(() =>
      expect(screen.getByTestId('type-filter')).toHaveTextContent('all')
    );
  });

  it('disables edit and delete on a view-only share', () => {
    permissions.isViewOnly = true;
    setup();
    render(page());

    expect(screen.getByText('edit-1')).toBeDisabled();
    expect(screen.getByText('delete-1')).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Import Files' })).toBeDisabled();
    expect(
      screen.getByRole('button', { name: 'Find in Attachments' })
    ).toBeDisabled();
  });

  it('opens the attachment scan for the current patient, reloading the list as it imports', async () => {
    setup();
    render(page());

    await userEvent.click(
      screen.getByRole('button', { name: 'Find in Attachments' })
    );

    expect(screen.getByTestId('scan-modal')).toHaveTextContent('1:Ada Byron');
    expect(screen.getByTestId('scan-studies')).toHaveTextContent('1');
    await userEvent.click(screen.getByText('finish-scan'));
    expect(refreshData).toHaveBeenCalled();
  });

  it('opens a study imported from an attachment in the form above the scan', async () => {
    getImagingStudy.mockResolvedValue(
      makeStudy({ id: 7, title: 'Knee', patient_id: 1 })
    );
    setup();
    render(page());
    await userEvent.click(
      screen.getByRole('button', { name: 'Find in Attachments' })
    );

    await userEvent.click(screen.getByText('edit-scanned'));

    expect(await screen.findByTestId('input-title')).toHaveValue('Knee');
    expect(screen.getByTestId('scan-modal')).toBeInTheDocument();
  });

  it('does not open a study from the scan once the scan is closed', async () => {
    const load = deferred();
    getImagingStudy.mockReturnValue(load.promise);
    setup();
    render(page());
    await userEvent.click(
      screen.getByRole('button', { name: 'Find in Attachments' })
    );

    await userEvent.click(screen.getByText('edit-scanned'));
    await userEvent.click(screen.getByText('close-scan'));
    load.resolve(makeStudy({ id: 7, patient_id: 1 }));

    await new Promise(resolve => setTimeout(resolve, 0));
    expect(screen.queryByTestId('scan-modal')).toBeNull();
    expect(screen.queryByTestId('form')).toBeNull();
  });

  it('closes the attachment scan when the patient changes', async () => {
    setup();
    const { rerender } = render(page());
    await userEvent.click(
      screen.getByRole('button', { name: 'Find in Attachments' })
    );

    setup({ patientId: 2 });
    rerender(page());

    await waitFor(() => expect(screen.queryByTestId('scan-modal')).toBeNull());
  });

  it('opens the import window for the current patient', async () => {
    setup();
    render(page());

    await userEvent.click(screen.getByRole('button', { name: 'Import Files' }));

    expect(screen.getByTestId('import-modal')).toHaveTextContent('1:Ada Byron');
  });

  it('reloads the list when an import finishes', async () => {
    setup();
    render(page());

    await userEvent.click(screen.getByRole('button', { name: 'Import Files' }));
    await userEvent.click(screen.getByText('finish-import'));

    expect(refreshData).toHaveBeenCalled();
  });

  it('opens an imported study in the form above the import window and saves it', async () => {
    getImagingStudy.mockResolvedValue(
      makeStudy({ id: 7, title: 'Knee', patient_id: 1 })
    );
    setup();
    render(page());
    await userEvent.click(screen.getByRole('button', { name: 'Import Files' }));

    await userEvent.click(screen.getByText('edit-imported'));

    expect(await screen.findByTestId('input-title')).toHaveValue('Knee');
    expect(getImagingStudy).toHaveBeenCalledWith(7);
    expect(screen.getByTestId('import-modal')).toBeInTheDocument();

    await userEvent.click(screen.getByText('submit'));
    await waitFor(() =>
      expect(updateItem).toHaveBeenCalledWith(
        7,
        expect.objectContaining({ title: 'Knee' })
      )
    );
    await waitFor(() => expect(screen.queryByTestId('form')).toBeNull());
    expect(screen.getByTestId('import-modal')).toBeInTheDocument();
    expect(refreshData).not.toHaveBeenCalled();
  });

  it('reloads the list again when a save cancels a reload still running', async () => {
    getImagingStudy.mockResolvedValue(makeStudy({ id: 7, patient_id: 1 }));
    setup({ listLoading: true });
    render(page());
    await userEvent.click(screen.getByRole('button', { name: 'Import Files' }));
    await userEvent.click(screen.getByText('edit-imported'));
    await screen.findByTestId('form');

    await userEvent.click(screen.getByText('submit'));

    await waitFor(() => expect(refreshData).toHaveBeenCalledTimes(1));
  });

  it('reloads the list when a study saved from an import is missing from it', async () => {
    getImagingStudy.mockResolvedValue(makeStudy({ id: 7, patient_id: 1 }));
    updateItem.mockResolvedValue(makeStudy({ id: 7, patient_id: 1 }));
    setup();
    render(page());
    await userEvent.click(screen.getByRole('button', { name: 'Import Files' }));
    await userEvent.click(screen.getByText('edit-imported'));
    await screen.findByTestId('form');

    await userEvent.click(screen.getByText('submit'));

    await waitFor(() => expect(refreshData).toHaveBeenCalledTimes(1));
  });

  it('gives the import window the new name of a saved study moved to another patient', async () => {
    getImagingStudy.mockResolvedValue(makeStudy({ id: 7, patient_id: 2 }));
    updateItem.mockResolvedValue(
      makeStudy({ id: 7, patient_id: 2, title: 'Knee MRI' })
    );
    setup();
    render(page());
    await userEvent.click(screen.getByRole('button', { name: 'Import Files' }));
    await userEvent.click(screen.getByText('edit-imported'));
    await screen.findByTestId('form');

    await userEvent.click(screen.getByText('submit'));

    await waitFor(() =>
      expect(screen.getByTestId('import-studies')).toHaveTextContent(
        '7:Knee MRI'
      )
    );
    expect(refreshData).not.toHaveBeenCalled();
  });

  it('gives the import window the newest name of a listed study once it leaves the list', async () => {
    getImagingStudy.mockResolvedValue(
      makeStudy({ id: 7, patient_id: 1, title: 'Old' })
    );
    updateItem.mockResolvedValue(
      makeStudy({ id: 7, patient_id: 1, title: 'Knee MRI' })
    );
    setup({ items: [makeStudy({ id: 7, patient_id: 1, title: 'Old' })] });
    const { rerender } = render(page());
    await userEvent.click(screen.getByRole('button', { name: 'Import Files' }));
    await userEvent.click(screen.getByText('edit-imported'));
    await screen.findByTestId('form');
    await userEvent.click(screen.getByText('submit'));
    await waitFor(() => expect(updateItem).toHaveBeenCalled());

    setup({ items: [] });
    rerender(page());

    await waitFor(() =>
      expect(screen.getByTestId('import-studies')).toHaveTextContent(
        '7:Knee MRI'
      )
    );
  });

  it('does not open an imported study once the import window is closed', async () => {
    const load = deferred();
    getImagingStudy.mockReturnValue(load.promise);
    setup();
    render(page());
    await userEvent.click(screen.getByRole('button', { name: 'Import Files' }));

    await userEvent.click(screen.getByText('edit-imported'));
    await userEvent.click(screen.getByText('close-import'));
    load.resolve(makeStudy({ id: 7, patient_id: 1 }));

    await new Promise(resolve => setTimeout(resolve, 0));
    expect(screen.queryByTestId('import-modal')).toBeNull();
    expect(screen.queryByTestId('form')).toBeNull();
  });

  it('keeps the list and the import window on screen while the list reloads', async () => {
    setup();
    const { rerender } = render(page());
    await userEvent.click(screen.getByRole('button', { name: 'Import Files' }));

    setup({ listLoading: true });
    rerender(page());

    expect(screen.queryByTestId('loading')).toBeNull();
    expect(screen.getByTestId('study-card-1')).toBeInTheDocument();
    expect(screen.getByTestId('import-modal')).toBeInTheDocument();
  });

  it('keeps the import window open while a first import loads the list', async () => {
    setup({ items: [] });
    const { rerender } = render(page());
    await userEvent.click(screen.getByRole('button', { name: 'Import Files' }));

    setup({ items: [], listLoading: true });
    rerender(page());

    expect(screen.getByTestId('loading')).toBeInTheDocument();
    expect(screen.getByTestId('import-modal')).toBeInTheDocument();
  });
});
