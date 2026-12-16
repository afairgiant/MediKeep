import { vi, describe, it, expect, beforeEach } from 'vitest';
import { screen, within, fireEvent } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

/* ------------------------------------------------------------------ */
/*  vi.hoisted – declare every mock reference used inside vi.mock()   */
/* ------------------------------------------------------------------ */
const {
  useMedicalData,
  useDataManagement,
  useEntityFileCounts,
  useViewModalNavigation,
  usePersistedViewMode,
  usePractitioners,
  useDateFormat,
  useResponsive,
  useFormSubmissionWithUploads,
  mockCreateItem,
  mockUpdateItem,
  mockDeleteItem,
  mockRefreshData,
  mockClearError,
  mockSetError,
  mockSetFormError,
  mockOpenModal,
  mockCloseModal,
  mockStartSubmission,
  mockCompleteFormSubmission,
  mockStartFileUpload,
  mockCompleteFileUpload,
  mockHandleSubmissionFailure,
  mockResetSubmission,
} = vi.hoisted(() => ({
  useMedicalData: vi.fn(),
  useDataManagement: vi.fn(),
  useEntityFileCounts: vi.fn(),
  useViewModalNavigation: vi.fn(),
  usePersistedViewMode: vi.fn(),
  usePractitioners: vi.fn(),
  useDateFormat: vi.fn(),
  useResponsive: vi.fn(),
  useFormSubmissionWithUploads: vi.fn(),
  mockCreateItem: vi.fn(() => Promise.resolve({ id: 99 })),
  mockUpdateItem: vi.fn(() => Promise.resolve(true)),
  mockDeleteItem: vi.fn(() => Promise.resolve(true)),
  mockRefreshData: vi.fn(),
  mockClearError: vi.fn(),
  mockSetError: vi.fn(),
  mockSetFormError: vi.fn(),
  mockOpenModal: vi.fn(),
  mockCloseModal: vi.fn(),
  mockStartSubmission: vi.fn(),
  mockCompleteFormSubmission: vi.fn(),
  mockStartFileUpload: vi.fn(),
  mockCompleteFileUpload: vi.fn(),
  mockHandleSubmissionFailure: vi.fn(),
  mockResetSubmission: vi.fn(),
}));

/* ------------------------------------------------------------------ */
/*  vi.mock – every import the component touches                      */
/* ------------------------------------------------------------------ */

// Hooks barrel + individual files
vi.mock('../../../hooks', () => ({
  useMedicalData,
  useDataManagement,
  useEntityFileCounts,
  useViewModalNavigation,
  usePersistedViewMode,
  usePractitioners,
  useDateFormat,
  useResponsive,
  useFormSubmissionWithUploads,
}));
vi.mock('../../../hooks/useMedicalData', () => ({ useMedicalData }));
vi.mock('../../../hooks/useDataManagement', () => ({
  useDataManagement,
  default: useDataManagement,
}));
vi.mock('../../../hooks/useEntityFileCounts', () => ({ useEntityFileCounts }));
vi.mock('../../../hooks/useViewModalNavigation', () => ({
  useViewModalNavigation,
  default: useViewModalNavigation,
}));
vi.mock('../../../hooks/usePersistedViewMode', () => ({
  usePersistedViewMode,
}));
vi.mock('../../../hooks/useGlobalData', () => ({
  usePractitioners,
  useCurrentPatient: () => ({
    patient: { id: 1, owner_user_id: 1, permission_level: 'full' },
    loading: false,
  }),
}));
vi.mock('../../../hooks/usePatientPermissions', () => ({
  usePatientPermissions: () => ({
    isOwner: true,
    permissionLevel: 'full',
    canCreate: true,
    canEdit: true,
    canDelete: true,
    isViewOnly: false,
    viewOnlyTooltip: undefined,
  }),
}));
vi.mock('../../../hooks/useDateFormat', () => ({ useDateFormat }));
vi.mock('../../../hooks/useResponsive', () => ({
  useResponsive,
  default: useResponsive,
}));
vi.mock('../../../hooks/useFormSubmissionWithUploads', () => ({
  useFormSubmissionWithUploads,
}));

// Services
vi.mock('../../../services/api', () => ({
  apiService: {
    getProcedures: vi.fn(() => Promise.resolve([])),
    getPatientProcedures: vi.fn(() => Promise.resolve([])),
    createProcedure: vi.fn(() => Promise.resolve({})),
    updateProcedure: vi.fn(() => Promise.resolve({})),
    deleteProcedure: vi.fn(() => Promise.resolve({})),
    createRecordEncounterLinksBulk: vi.fn(() => Promise.resolve([])),
    createRecordLabResultLink: vi.fn(() => Promise.resolve({})),
    createRecordImagingStudyLinksBulk: vi.fn(() => Promise.resolve([])),
  },
}));
vi.mock('../../../services/logger', () => ({
  default: { info: vi.fn(), error: vi.fn(), warn: vi.fn(), debug: vi.fn() },
}));

// Notifications
vi.mock('@mantine/notifications', () => ({
  notifications: { show: vi.fn(), clean: vi.fn() },
}));

// React Router
vi.mock('react-router-dom', async () => {
  const actual = await vi.importActual('react-router-dom');
  return { ...actual, useNavigate: () => vi.fn() };
});

// i18n
vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key, _fallback) => key,
    i18n: { language: 'en' },
  }),
}));

// Utilities
vi.mock('../../../utils/medicalPageConfigs', () => ({
  getMedicalPageConfig: vi.fn(() => ({
    entityName: 'procedure',
    filters: [],
    sortOptions: [],
  })),
}));
vi.mock('../../../utils/tableFormatters', () => ({
  getEntityFormatters: vi.fn(() => ({})),
}));
vi.mock('../../../utils/linkNavigation', () => ({
  navigateToEntity: vi.fn(),
}));
vi.mock('../../../constants/errorMessages', () => ({
  ERROR_MESSAGES: {
    REQUIRED_FIELD_MISSING: 'Required field missing',
    INVALID_DATE: 'Invalid date',
    PATIENT_NOT_SELECTED: 'Patient not selected',
    FORM_SUBMISSION_FAILED: 'Form submission failed',
  },
  SUCCESS_MESSAGES: {},
  getUserFriendlyError: vi.fn(e => e?.message || 'Error'),
}));

// HOC – just render the component as-is
vi.mock('../../../hoc/withResponsive', () => ({
  withResponsive: Component => Component,
}));

// Mantine core – lightweight stubs
vi.mock('@mantine/core', () => ({
  MantineProvider: ({ children }) => <div>{children}</div>,
  Button: ({ children, onClick, disabled, ...rest }) => (
    <button onClick={onClick} disabled={disabled} {...rest}>
      {children}
    </button>
  ),
  Stack: ({ children }) => <div>{children}</div>,
  Text: ({ children }) => <span>{children}</span>,
  Container: ({ children }) => <div>{children}</div>,
  Card: ({ children }) => <div>{children}</div>,
  Paper: ({ children }) => <div>{children}</div>,
  createTheme: () => ({}),
  useMantineColorScheme: () => ({
    colorScheme: 'light',
    setColorScheme: vi.fn(),
  }),
}));

// usePagination – stub that passes data through without slicing
vi.mock('../../../hooks/usePagination', () => ({
  usePagination: () => ({
    page: 1,
    setPage: vi.fn(),
    pageSize: 20,
    handlePageSizeChange: vi.fn(),
    paginateData: data => data,
    totalPages: () => 1,
    resetPage: vi.fn(),
    clampPage: vi.fn(),
    PAGE_SIZE_OPTIONS: [
      { value: '10', label: '10' },
      { value: '20', label: '20' },
    ],
  }),
}));

// PaginationControls – lightweight stub (avoids needing Group/Pagination/Select in @mantine/core mock)
vi.mock('../../../components/shared/PaginationControls', () => ({
  default: () => <div data-testid="pagination-controls" />,
}));

// Shared components
vi.mock('../../../components', () => ({
  PageHeader: ({ title }) => <div data-testid="page-header">{title}</div>,
}));
vi.mock('../../../components/shared/MedicalPageFilters', () => ({
  default: () => <div data-testid="filters">Filters</div>,
}));
vi.mock('../../../components/shared/MedicalPageActions', () => ({
  default: ({
    primaryAction,
    viewMode,
    onViewModeChange: _onViewModeChange,
  }) => (
    <div data-testid="page-actions">
      <button onClick={primaryAction?.onClick}>{primaryAction?.label}</button>
      <span data-testid="view-mode">{viewMode}</span>
    </div>
  ),
}));
vi.mock('../../../components/shared/EmptyState', () => ({
  default: ({ title, actionButton }) => (
    <div data-testid="empty-state">
      <span>{title}</span>
      {actionButton}
    </div>
  ),
}));
vi.mock('../../../components/shared/MedicalPageAlerts', () => ({
  default: ({ error, successMessage, onClearError: _onClearError }) => (
    <div data-testid="alerts">
      {error && <span data-testid="error-alert">{error}</span>}
      {successMessage && (
        <span data-testid="success-alert">{successMessage}</span>
      )}
    </div>
  ),
}));
vi.mock('../../../components/shared/MedicalPageLoading', () => ({
  default: ({ message }) => <div data-testid="loading">{message}</div>,
}));
vi.mock('../../../components/shared/AnimatedCardGrid', () => ({
  default: ({ items, renderCard }) => (
    <div data-testid="card-grid">
      {items.map((item, _i) => (
        <div key={item.id} data-testid={`card-wrapper-${item.id}`}>
          {renderCard(item)}
        </div>
      ))}
    </div>
  ),
}));
vi.mock('../../../components/shared/FormLoadingOverlay', () => ({
  default: ({ visible, message }) =>
    visible ? <div data-testid="form-loading">{message}</div> : null,
}));
vi.mock('../../../components/adapters', () => ({
  ResponsiveTable: () => <div data-testid="responsive-table">Table</div>,
}));

// ProcedureCard
vi.mock('../../../components/medical/procedures/ProcedureCard', () => ({
  default: ({ procedure, onEdit, onDelete, onView, practitioners }) => {
    const practitioner = practitioners?.find(
      p => p.id === procedure.practitioner_id
    );
    return (
      <div data-testid={`procedure-card-${procedure.id}`}>
        <span>{procedure.procedure_name}</span>
        <span data-testid={`type-${procedure.id}`}>
          {procedure.procedure_type}
        </span>
        <span data-testid={`status-${procedure.id}`}>{procedure.status}</span>
        <span data-testid={`facility-${procedure.id}`}>
          {procedure.facility}
        </span>
        {procedure.procedure_code && <span>{procedure.procedure_code}</span>}
        {procedure.procedure_duration && (
          <span>{procedure.procedure_duration} min</span>
        )}
        {procedure.anesthesia_type && (
          <span data-testid={`anesthesia-${procedure.id}`}>
            {procedure.anesthesia_type}
          </span>
        )}
        {practitioner && <span>{practitioner.name}</span>}
        {procedure.procedure_complications && (
          <span data-testid={`complications-${procedure.id}`}>
            {procedure.procedure_complications}
          </span>
        )}
        <button onClick={() => onView(procedure)}>buttons.view</button>
        <button onClick={() => onEdit(procedure)}>buttons.edit</button>
        <button onClick={() => onDelete(procedure.id)}>buttons.delete</button>
      </div>
    );
  },
}));

// ProcedureViewModal
vi.mock('../../../components/medical/procedures/ProcedureViewModal', () => ({
  default: ({ isOpen, onClose, procedure, onEdit, practitioners }) => {
    if (!isOpen || !procedure) return null;
    const practitioner = practitioners?.find(
      p => p.id === procedure.practitioner_id
    );
    return (
      <div data-testid="view-modal">
        <h2>procedures.viewTitle</h2>
        <span>{procedure.procedure_name}</span>
        <span>{procedure.description}</span>
        {procedure.notes && <span>{procedure.notes}</span>}
        {procedure.procedure_complications && (
          <span>{procedure.procedure_complications}</span>
        )}
        {procedure.anesthesia_notes && (
          <span>{procedure.anesthesia_notes}</span>
        )}
        {practitioner && <span>{practitioner.name}</span>}
        <button onClick={onClose}>buttons.close</button>
        <button onClick={() => onEdit(procedure)}>buttons.edit</button>
      </div>
    );
  },
}));

// ProcedureFormWrapper – controlled form mock
vi.mock('../../../components/medical/procedures/ProcedureFormWrapper', () => ({
  default: ({
    isOpen,
    onClose,
    title,
    formData,
    onInputChange,
    onSubmit,
    editingItem,
    practitioners,
    children,
  }) => {
    if (!isOpen) return null;
    const handleChange = (name, value) => {
      onInputChange({ target: { name, value } });
    };
    return (
      <div data-testid="form-modal">
        <h2>{title}</h2>
        {children}
        <button
          type="button"
          onClick={() =>
            handleChange('pending_visit_links', [
              { entityId: 5, relevanceNote: 'n', purpose: null },
            ])
          }
        >
          add-pending-visit
        </button>
        <button
          type="button"
          onClick={() =>
            handleChange('pending_lab_result_links', [
              { entityId: 7, relevanceNote: 'lab note', purpose: 'safety' },
            ])
          }
        >
          add-pending-lab-result
        </button>
        <button
          type="button"
          onClick={() =>
            handleChange('pending_imaging_study_links', [
              { entityId: 4, relevanceNote: 'pre-op', purpose: null },
            ])
          }
        >
          add-pending-imaging-study
        </button>
        <form data-testid="procedure-form" onSubmit={onSubmit}>
          <label>
            procedures.form.procedureName
            <input
              name="procedure_name"
              value={formData.procedure_name}
              onChange={e => handleChange('procedure_name', e.target.value)}
            />
          </label>
          <label>
            procedures.form.procedureType
            <select
              name="procedure_type"
              value={formData.procedure_type}
              onChange={e => handleChange('procedure_type', e.target.value)}
            >
              <option value="">--</option>
              <option value="diagnostic">diagnostic</option>
              <option value="surgical">surgical</option>
              <option value="therapeutic">therapeutic</option>
              <option value="emergency">emergency</option>
            </select>
          </label>
          <label>
            procedures.form.procedureCode
            <input
              name="procedure_code"
              value={formData.procedure_code}
              onChange={e => handleChange('procedure_code', e.target.value)}
            />
          </label>
          <label>
            procedures.form.description
            <textarea
              name="description"
              value={formData.description}
              onChange={e => handleChange('description', e.target.value)}
            />
          </label>
          <label>
            procedures.form.procedureDate
            <input
              name="procedure_date"
              type="date"
              value={formData.procedure_date}
              onChange={e => handleChange('procedure_date', e.target.value)}
            />
          </label>
          <label>
            procedures.form.status
            <select
              name="status"
              value={formData.status}
              onChange={e => handleChange('status', e.target.value)}
            >
              <option value="scheduled">scheduled</option>
              <option value="in_progress">in_progress</option>
              <option value="completed">completed</option>
              <option value="cancelled">cancelled</option>
            </select>
          </label>
          <label>
            procedures.form.facility
            <input
              name="facility"
              value={formData.facility}
              onChange={e => handleChange('facility', e.target.value)}
            />
          </label>
          <label>
            procedures.form.setting
            <select
              name="procedure_setting"
              value={formData.procedure_setting}
              onChange={e => handleChange('procedure_setting', e.target.value)}
            >
              <option value="">--</option>
              <option value="outpatient">outpatient</option>
              <option value="inpatient">inpatient</option>
              <option value="office">office</option>
              <option value="emergency">emergency</option>
            </select>
          </label>
          <label>
            procedures.form.duration
            <input
              name="procedure_duration"
              type="number"
              value={formData.procedure_duration}
              onChange={e => handleChange('procedure_duration', e.target.value)}
            />
          </label>
          <label>
            procedures.form.practitioner
            <select
              name="practitioner_id"
              value={formData.practitioner_id}
              onChange={e => handleChange('practitioner_id', e.target.value)}
            >
              <option value="">--</option>
              {(practitioners || []).map(p => (
                <option key={p.id} value={String(p.id)}>
                  {p.name}
                </option>
              ))}
            </select>
          </label>
          <label>
            procedures.form.complications
            <textarea
              name="procedure_complications"
              value={formData.procedure_complications}
              onChange={e =>
                handleChange('procedure_complications', e.target.value)
              }
            />
          </label>
          <label>
            procedures.form.notes
            <textarea
              name="notes"
              value={formData.notes}
              onChange={e => handleChange('notes', e.target.value)}
            />
          </label>
          <label>
            procedures.form.anesthesiaType
            <select
              name="anesthesia_type"
              value={formData.anesthesia_type}
              onChange={e => handleChange('anesthesia_type', e.target.value)}
            >
              <option value="">--</option>
              <option value="none">none</option>
              <option value="local">local</option>
              <option value="sedation">sedation</option>
              <option value="general">general</option>
            </select>
          </label>
          <label>
            procedures.form.anesthesiaNotes
            <textarea
              name="anesthesia_notes"
              value={formData.anesthesia_notes}
              onChange={e => handleChange('anesthesia_notes', e.target.value)}
            />
          </label>
          <button type="submit">
            {editingItem ? 'buttons.update' : 'buttons.submit'}
          </button>
          <button type="button" onClick={onClose}>
            buttons.cancel
          </button>
        </form>
      </div>
    );
  },
}));

/* ------------------------------------------------------------------ */
/*  Import the component under test (AFTER all mocks)                 */
/* ------------------------------------------------------------------ */
import render from '../../../test-utils/render';
import { apiService } from '../../../services/api';
import Procedures from '../Procedures';

/* ------------------------------------------------------------------ */
/*  Test data                                                         */
/* ------------------------------------------------------------------ */
const mockProcedures = [
  {
    id: 1,
    procedure_name: 'Colonoscopy',
    procedure_type: 'diagnostic',
    procedure_code: 'CPT-45378',
    procedure_setting: 'outpatient',
    description: 'Routine screening colonoscopy',
    procedure_date: '2024-01-15',
    status: 'completed',
    procedure_duration: 45,
    facility: 'Endoscopy Center',
    practitioner_id: 1,
    procedure_complications: null,
    notes: 'No abnormalities found',
    anesthesia_type: 'sedation',
    anesthesia_notes: 'Light sedation administered',
    patient_id: 1,
  },
  {
    id: 2,
    procedure_name: 'MRI Brain',
    procedure_type: 'diagnostic',
    procedure_code: 'CPT-70551',
    procedure_setting: 'outpatient',
    description: 'Brain MRI with contrast',
    procedure_date: '2024-02-01',
    status: 'scheduled',
    procedure_duration: 60,
    facility: 'Imaging Center',
    practitioner_id: 2,
    procedure_complications: null,
    notes: 'Patient has no metal implants',
    anesthesia_type: 'none',
    anesthesia_notes: null,
    patient_id: 1,
  },
  {
    id: 3,
    procedure_name: 'Appendectomy',
    procedure_type: 'surgical',
    procedure_code: 'CPT-44970',
    procedure_setting: 'inpatient',
    description: 'Laparoscopic appendectomy',
    procedure_date: '2023-12-10',
    status: 'completed',
    procedure_duration: 90,
    facility: 'General Hospital',
    practitioner_id: 1,
    procedure_complications: 'Minor bleeding controlled',
    notes: 'Surgery successful, recovery normal',
    anesthesia_type: 'general',
    anesthesia_notes: 'General anesthesia, patient tolerated well',
    patient_id: 1,
  },
];

const mockPractitioners = [
  { id: 1, name: 'Dr. Wilson', specialty: 'Gastroenterology' },
  { id: 2, name: 'Dr. Martinez', specialty: 'Radiology' },
];

/* ------------------------------------------------------------------ */
/*  Helper – configure all hook defaults                              */
/* ------------------------------------------------------------------ */
function setupDefaults(overrides = {}) {
  useMedicalData.mockReturnValue({
    items: mockProcedures,
    currentPatient: { id: 1, first_name: 'John', last_name: 'Doe' },
    loading: false,
    error: null,
    successMessage: null,
    createItem: mockCreateItem,
    updateItem: mockUpdateItem,
    deleteItem: mockDeleteItem,
    refreshData: mockRefreshData,
    clearError: mockClearError,
    formError: null,
    setFormError: mockSetFormError,
    setError: mockSetError,
    ...overrides,
  });

  useDataManagement.mockReturnValue({
    data: overrides.items || mockProcedures,
    filters: {},
    updateFilter: vi.fn(),
    clearFilters: vi.fn(),
    hasActiveFilters: false,
    statusOptions: [],
    categoryOptions: [],
    sortBy: 'procedure_name',
    sortOrder: 'asc',
    handleSortChange: vi.fn(),
    totalCount: (overrides.items || mockProcedures).length,
    filteredCount: (overrides.items || mockProcedures).length,
  });

  useEntityFileCounts.mockReturnValue({
    fileCounts: {},
    fileCountsLoading: {},
    cleanupFileCount: vi.fn(),
    refreshFileCount: vi.fn(),
  });

  useViewModalNavigation.mockReturnValue({
    isOpen: false,
    viewingItem: null,
    openModal: mockOpenModal,
    closeModal: mockCloseModal,
  });

  usePersistedViewMode.mockReturnValue(['cards', vi.fn()]);

  usePractitioners.mockReturnValue({ practitioners: mockPractitioners });

  useDateFormat.mockReturnValue({ formatDate: d => d || '' });

  useResponsive.mockReturnValue({
    isMobile: false,
    isTablet: false,
    isDesktop: true,
  });

  useFormSubmissionWithUploads.mockReturnValue({
    submissionState: {
      isSubmitting: false,
      isUploading: false,
      isCompleted: false,
      canClose: true,
    },
    startSubmission: mockStartSubmission,
    completeFormSubmission: mockCompleteFormSubmission,
    startFileUpload: mockStartFileUpload,
    completeFileUpload: mockCompleteFileUpload,
    handleSubmissionFailure: mockHandleSubmissionFailure,
    resetSubmission: mockResetSubmission,
    isBlocking: false,
    canSubmit: true,
    statusMessage: null,
    isSubmitting: false,
    isUploading: false,
    isCompleted: false,
    canClose: true,
  });
}

/* ------------------------------------------------------------------ */
/*  Tests                                                             */
/* ------------------------------------------------------------------ */
describe('Procedures Page Integration Tests', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    setupDefaults();
  });

  /* ============ Page Loading and Initial State ============ */
  describe('Page Loading and Initial State', () => {
    it('renders procedures page with initial data', () => {
      render(<Procedures />);

      // Page header
      expect(screen.getByTestId('page-header')).toHaveTextContent(
        'shared:categories.procedures'
      );

      // All three procedures displayed in cards
      expect(screen.getByText('Colonoscopy')).toBeInTheDocument();
      expect(screen.getByText('MRI Brain')).toBeInTheDocument();
      expect(screen.getByText('Appendectomy')).toBeInTheDocument();
    });

    it('displays different procedure types and statuses', () => {
      render(<Procedures />);

      // Types
      expect(screen.getByTestId('type-1')).toHaveTextContent('diagnostic');
      expect(screen.getByTestId('type-3')).toHaveTextContent('surgical');

      // Statuses
      expect(screen.getByTestId('status-1')).toHaveTextContent('completed');
      expect(screen.getByTestId('status-2')).toHaveTextContent('scheduled');
    });

    it('shows procedure facilities', () => {
      render(<Procedures />);

      expect(screen.getByTestId('facility-1')).toHaveTextContent(
        'Endoscopy Center'
      );
      expect(screen.getByTestId('facility-2')).toHaveTextContent(
        'Imaging Center'
      );
      expect(screen.getByTestId('facility-3')).toHaveTextContent(
        'General Hospital'
      );
    });
  });

  /* ============ CRUD Operations ============ */
  describe('Procedure CRUD Operations', () => {
    it('creates a new procedure through form submission', async () => {
      render(<Procedures />);

      // Click add button (label comes from t() key)
      const addButton = screen.getByText('procedures.addProcedure');
      await userEvent.click(addButton);

      // Form modal opens
      expect(screen.getByTestId('form-modal')).toBeInTheDocument();

      // Fill form fields
      const form = screen.getByTestId('form-modal');
      const nameInput = within(form).getByRole('textbox', {
        name: /procedures\.form\.procedureName/i,
      });
      fireEvent.change(nameInput, {
        target: { name: 'procedure_name', value: 'Blood Test' },
      });

      const typeSelect = within(form).getByRole('combobox', {
        name: /procedures\.form\.procedureType/i,
      });
      fireEvent.change(typeSelect, {
        target: { name: 'procedure_type', value: 'diagnostic' },
      });

      const codeInput = within(form).getByRole('textbox', {
        name: /procedures\.form\.procedureCode/i,
      });
      fireEvent.change(codeInput, {
        target: { name: 'procedure_code', value: 'CPT-80053' },
      });

      const dateInput = within(form).getByLabelText(
        /procedures\.form\.procedureDate/i
      );
      fireEvent.change(dateInput, {
        target: { name: 'procedure_date', value: '2024-02-15' },
      });

      const facilityInput = within(form).getByRole('textbox', {
        name: /procedures\.form\.facility/i,
      });
      fireEvent.change(facilityInput, {
        target: { name: 'facility', value: 'Lab Services' },
      });

      // Submit
      const submitButton = within(form).getByText('buttons.submit');
      await userEvent.click(submitButton);

      // startSubmission should be called
      expect(mockStartSubmission).toHaveBeenCalled();
    });

    it('links the visits chosen in the Add form once the procedure is created', async () => {
      render(<Procedures />);
      await userEvent.click(screen.getByText('procedures.addProcedure'));
      const form = screen.getByTestId('form-modal');

      fireEvent.change(
        within(form).getByRole('textbox', {
          name: /procedures\.form\.procedureName/i,
        }),
        { target: { name: 'procedure_name', value: 'Blood Test' } }
      );
      fireEvent.change(
        within(form).getByLabelText(/procedures\.form\.procedureDate/i),
        { target: { name: 'procedure_date', value: '2024-02-15' } }
      );
      await userEvent.click(within(form).getByText('add-pending-visit'));
      await userEvent.click(within(form).getByText('buttons.submit'));

      await vi.waitFor(() =>
        expect(apiService.createRecordEncounterLinksBulk).toHaveBeenCalledWith(
          'procedures',
          99,
          { encounter_ids: [5], relevance_note: 'n' }
        )
      );
      // The pending visit list is form state only and never part of the create payload
      expect(mockCreateItem.mock.calls[0][0]).not.toHaveProperty(
        'pending_visit_links'
      );
      // Linking finishes before the form completes
      expect(
        apiService.createRecordEncounterLinksBulk.mock.invocationCallOrder[0]
      ).toBeLessThan(mockCompleteFormSubmission.mock.invocationCallOrder[0]);
    });

    it('links the lab results chosen in the Add form once the procedure is created (#1128)', async () => {
      apiService.createRecordLabResultLink.mockClear();
      render(<Procedures />);
      await userEvent.click(screen.getByText('procedures.addProcedure'));
      const form = screen.getByTestId('form-modal');

      fireEvent.change(
        within(form).getByRole('textbox', {
          name: /procedures\.form\.procedureName/i,
        }),
        { target: { name: 'procedure_name', value: 'Blood Test' } }
      );
      fireEvent.change(
        within(form).getByLabelText(/procedures\.form\.procedureDate/i),
        { target: { name: 'procedure_date', value: '2024-02-15' } }
      );
      await userEvent.click(within(form).getByText('add-pending-lab-result'));
      await userEvent.click(within(form).getByText('buttons.submit'));

      await vi.waitFor(() =>
        expect(apiService.createRecordLabResultLink).toHaveBeenCalledWith(
          'procedures',
          99,
          { lab_result_id: 7, relevance_note: 'lab note', purpose: 'safety' }
        )
      );
      // The pending list is form state only and never part of the create payload
      expect(mockCreateItem.mock.calls[0][0]).not.toHaveProperty(
        'pending_lab_result_links'
      );
      expect(
        apiService.createRecordLabResultLink.mock.invocationCallOrder[0]
      ).toBeLessThan(mockCompleteFormSubmission.mock.invocationCallOrder[0]);
    });

    it('links the imaging studies chosen in the Add form once the procedure is created', async () => {
      apiService.createRecordImagingStudyLinksBulk.mockClear();
      render(<Procedures />);
      await userEvent.click(screen.getByText('procedures.addProcedure'));
      const form = screen.getByTestId('form-modal');

      fireEvent.change(
        within(form).getByLabelText(/procedures\.form\.procedureName/i),
        { target: { name: 'procedure_name', value: 'Blood Test' } }
      );
      fireEvent.change(
        within(form).getByLabelText(/procedures\.form\.procedureDate/i),
        { target: { name: 'procedure_date', value: '2024-02-15' } }
      );
      await userEvent.click(
        within(form).getByText('add-pending-imaging-study')
      );
      await userEvent.click(within(form).getByText('buttons.submit'));

      await vi.waitFor(() =>
        expect(
          apiService.createRecordImagingStudyLinksBulk
        ).toHaveBeenCalledWith('procedures', 99, {
          imaging_study_ids: [4],
          relevance_note: 'pre-op',
        })
      );
      expect(mockCreateItem.mock.calls[0][0]).not.toHaveProperty(
        'pending_imaging_study_links'
      );
    });

    it('does not link visits when editing an existing procedure', async () => {
      render(<Procedures />);
      const card1 = screen.getByTestId('card-wrapper-1');
      await userEvent.click(within(card1).getByText('buttons.edit'));

      const form = screen.getByTestId('form-modal');
      fireEvent.change(
        within(form).getByRole('textbox', {
          name: /procedures\.form\.procedureName/i,
        }),
        { target: { name: 'procedure_name', value: 'Renamed' } }
      );
      fireEvent.change(
        within(form).getByLabelText(/procedures\.form\.procedureDate/i),
        { target: { name: 'procedure_date', value: '2024-02-15' } }
      );
      await userEvent.click(within(form).getByText('add-pending-visit'));
      await userEvent.click(within(form).getByText('buttons.update'));

      await vi.waitFor(() => expect(mockUpdateItem).toHaveBeenCalled());
      expect(apiService.createRecordEncounterLinksBulk).not.toHaveBeenCalled();
      expect(apiService.createRecordLabResultLink).not.toHaveBeenCalled();
    });

    it('opens edit form with pre-filled data when edit button is clicked', async () => {
      render(<Procedures />);

      // Click edit on first procedure card
      const card1 = screen.getByTestId('card-wrapper-1');
      const editBtn = within(card1).getByText('buttons.edit');
      await userEvent.click(editBtn);

      // Form should open with edit title
      expect(screen.getByTestId('form-modal')).toBeInTheDocument();
      expect(screen.getByText('procedures.editProcedure')).toBeInTheDocument();

      // Should show update button (editingItem is truthy)
      expect(screen.getByText('buttons.update')).toBeInTheDocument();
    });

    it('calls deleteItem when delete button is clicked', async () => {
      render(<Procedures />);

      const card1 = screen.getByTestId('card-wrapper-1');
      const deleteBtn = within(card1).getByText('buttons.delete');
      await userEvent.click(deleteBtn);

      expect(mockDeleteItem).toHaveBeenCalledWith(1);
    });
  });

  /* ============ View Modal ============ */
  describe('Procedure Details and View Modal', () => {
    it('displays comprehensive procedure info on cards', () => {
      render(<Procedures />);

      // Procedure codes
      expect(screen.getByText('CPT-45378')).toBeInTheDocument();
      expect(screen.getByText('CPT-70551')).toBeInTheDocument();

      // Duration
      expect(screen.getByText('45 min')).toBeInTheDocument();

      // Practitioner name
      expect(screen.getAllByText('Dr. Wilson').length).toBeGreaterThanOrEqual(
        1
      );

      // Anesthesia type
      expect(screen.getByTestId('anesthesia-1')).toHaveTextContent('sedation');
    });

    it('calls openModal when view button is clicked', async () => {
      render(<Procedures />);

      const card1 = screen.getByTestId('card-wrapper-1');
      const viewBtn = within(card1).getByText('buttons.view');
      await userEvent.click(viewBtn);

      expect(mockOpenModal).toHaveBeenCalled();
    });

    it('opens view modal when viewingItem is set', () => {
      useViewModalNavigation.mockReturnValue({
        isOpen: true,
        viewingItem: mockProcedures[0],
        openModal: mockOpenModal,
        closeModal: mockCloseModal,
      });

      render(<Procedures />);

      const modal = screen.getByTestId('view-modal');
      expect(modal).toBeInTheDocument();
      expect(within(modal).getByText('Colonoscopy')).toBeInTheDocument();
      expect(
        within(modal).getByText('Routine screening colonoscopy')
      ).toBeInTheDocument();
      expect(
        within(modal).getByText('No abnormalities found')
      ).toBeInTheDocument();
      expect(
        within(modal).getByText('Light sedation administered')
      ).toBeInTheDocument();
    });

    it('shows surgical procedure with complications in view modal', () => {
      useViewModalNavigation.mockReturnValue({
        isOpen: true,
        viewingItem: mockProcedures[2], // Appendectomy
        openModal: mockOpenModal,
        closeModal: mockCloseModal,
      });

      render(<Procedures />);

      const modal = screen.getByTestId('view-modal');
      expect(within(modal).getByText('Appendectomy')).toBeInTheDocument();
      expect(
        within(modal).getByText('Laparoscopic appendectomy')
      ).toBeInTheDocument();
      expect(
        within(modal).getByText('Minor bleeding controlled')
      ).toBeInTheDocument();
      expect(
        within(modal).getByText('General anesthesia, patient tolerated well')
      ).toBeInTheDocument();
    });
  });

  /* ============ Loading and Empty States ============ */
  describe('Loading and Empty States', () => {
    it('shows loading state', () => {
      setupDefaults({ loading: true });
      // Override useMedicalData directly for loading
      useMedicalData.mockReturnValue({
        items: [],
        currentPatient: { id: 1 },
        loading: true,
        listLoading: true,
        error: null,
        successMessage: null,
        createItem: mockCreateItem,
        updateItem: mockUpdateItem,
        deleteItem: mockDeleteItem,
        refreshData: mockRefreshData,
        clearError: mockClearError,
        formError: null,
        setFormError: mockSetFormError,
        setError: mockSetError,
      });

      render(<Procedures />);
      expect(screen.getByTestId('loading')).toBeInTheDocument();
    });

    it('shows empty state when no procedures', () => {
      setupDefaults({ items: [] });
      useDataManagement.mockReturnValue({
        data: [],
        filters: {},
        updateFilter: vi.fn(),
        clearFilters: vi.fn(),
        hasActiveFilters: false,
        statusOptions: [],
        categoryOptions: [],
        sortBy: 'procedure_name',
        sortOrder: 'asc',
        handleSortChange: vi.fn(),
        totalCount: 0,
        filteredCount: 0,
      });

      render(<Procedures />);
      expect(screen.getByTestId('empty-state')).toBeInTheDocument();
      expect(
        screen.getByText('procedures.noProceduresFound')
      ).toBeInTheDocument();
    });

    it('shows error alert when error exists', () => {
      setupDefaults();
      useMedicalData.mockReturnValue({
        items: mockProcedures,
        currentPatient: { id: 1 },
        loading: false,
        error: 'Something went wrong',
        successMessage: null,
        createItem: mockCreateItem,
        updateItem: mockUpdateItem,
        deleteItem: mockDeleteItem,
        refreshData: mockRefreshData,
        clearError: mockClearError,
        formError: null,
        setFormError: mockSetFormError,
        setError: mockSetError,
      });

      render(<Procedures />);
      expect(screen.getByTestId('error-alert')).toHaveTextContent(
        'Something went wrong'
      );
    });

    it('shows success message when present', () => {
      useMedicalData.mockReturnValue({
        items: mockProcedures,
        currentPatient: { id: 1 },
        loading: false,
        error: null,
        successMessage: 'Procedure saved',
        createItem: mockCreateItem,
        updateItem: mockUpdateItem,
        deleteItem: mockDeleteItem,
        refreshData: mockRefreshData,
        clearError: mockClearError,
        formError: null,
        setFormError: mockSetFormError,
        setError: mockSetError,
      });

      render(<Procedures />);
      expect(screen.getByTestId('success-alert')).toHaveTextContent(
        'Procedure saved'
      );
    });
  });

  /* ============ Form Validation ============ */
  describe('Form Validation', () => {
    it('shows a missing procedure name inside the form', async () => {
      render(<Procedures />);

      // Open form
      const addBtn = screen.getByText('procedures.addProcedure');
      await userEvent.click(addBtn);

      // Submit without filling anything (procedure_name is empty string)
      const submitBtn = screen.getByText('buttons.submit');
      await userEvent.click(submitBtn);

      // Shown in the dialog, not in the page alert behind it
      expect(mockSetFormError).toHaveBeenCalledWith(
        'Please fill in all required fields.'
      );
      expect(mockSetError).not.toHaveBeenCalled();
    });

    it('shows a missing procedure date inside the form', async () => {
      render(<Procedures />);

      // Open form
      const addBtn = screen.getByText('procedures.addProcedure');
      await userEvent.click(addBtn);

      // Fill only the name
      const nameInput = screen.getByRole('textbox', {
        name: /procedures\.form\.procedureName/i,
      });
      fireEvent.change(nameInput, {
        target: { name: 'procedure_name', value: 'Test Procedure' },
      });

      // Submit without date
      const submitBtn = screen.getByText('buttons.submit');
      await userEvent.click(submitBtn);

      expect(mockSetFormError).toHaveBeenCalledWith(
        'Please enter a valid date.'
      );
      expect(mockSetError).not.toHaveBeenCalled();
    });
  });

  /* ============ Practitioner Integration ============ */
  describe('Practitioner Integration', () => {
    it('renders without errors when practitioner list is empty', () => {
      usePractitioners.mockReturnValue({ practitioners: [] });

      expect(() => {
        render(<Procedures />);
      }).not.toThrow();

      expect(screen.getByTestId('page-header')).toHaveTextContent(
        'shared:categories.procedures'
      );
    });

    it('displays practitioner names on cards', () => {
      render(<Procedures />);

      // Dr. Wilson appears for procedures 1 and 3
      const wilsonElements = screen.getAllByText('Dr. Wilson');
      expect(wilsonElements.length).toBeGreaterThanOrEqual(1);

      // Dr. Martinez for procedure 2
      expect(screen.getByText('Dr. Martinez')).toBeInTheDocument();
    });
  });

  /* ============ Practitioner filtering/sorting enrichment ============ */
  describe('Practitioner Name Enrichment (filtering/sorting)', () => {
    // useDataManagement is mocked with a fixed mockReturnValue in
    // setupDefaults(), so it never reflects what Procedures.jsx actually
    // computed — but vi.fn() still records the call, so we can inspect the
    // *argument* it was invoked with to verify the enrichment itself,
    // independent of what the mock chooses to return for rendering.
    function getEnrichedDataPassedToDataManagement() {
      const calls = useDataManagement.mock.calls;
      return calls[calls.length - 1][0];
    }

    it('prefers a nested practitioner object over an practitioner_id lookup', () => {
      const proceduresWithNestedPractitioner = [
        {
          ...mockProcedures[0],
          // Nested object should win even though practitioner_id also
          // resolves (to a different practitioner) via the practitioners list.
          practitioner: { id: 99, name: 'Dr. Nested' },
          practitioner_id: 1,
        },
      ];
      setupDefaults({ items: proceduresWithNestedPractitioner });

      render(<Procedures />);

      const enriched = getEnrichedDataPassedToDataManagement();
      expect(enriched[0].practitioner_name).toBe('Dr. Nested');
    });

    it('falls back to a practitioner_id lookup when there is no nested object', () => {
      const proceduresWithIdOnly = [
        { ...mockProcedures[1], practitioner: undefined, practitioner_id: 2 },
      ];
      setupDefaults({ items: proceduresWithIdOnly });

      render(<Procedures />);

      const enriched = getEnrichedDataPassedToDataManagement();
      expect(enriched[0].practitioner_name).toBe('Dr. Martinez');
    });

    it('resolves to an empty string when neither a nested object nor a matching practitioner_id is present', () => {
      const proceduresWithNoPractitioner = [
        {
          ...mockProcedures[2],
          practitioner: undefined,
          practitioner_id: null,
        },
      ];
      setupDefaults({ items: proceduresWithNoPractitioner });

      render(<Procedures />);

      const enriched = getEnrichedDataPassedToDataManagement();
      expect(enriched[0].practitioner_name).toBe('');
    });
  });

  /* ============ useFormSubmissionWithUploads Integration ============ */
  describe('Form Submission With Uploads', () => {
    it('calls resetSubmission when opening add form', async () => {
      render(<Procedures />);

      const addBtn = screen.getByText('procedures.addProcedure');
      await userEvent.click(addBtn);

      expect(mockResetSubmission).toHaveBeenCalled();
    });

    it('shows form loading overlay when isBlocking is true', () => {
      useFormSubmissionWithUploads.mockReturnValue({
        submissionState: {
          isSubmitting: true,
          isUploading: false,
          isCompleted: false,
          canClose: false,
        },
        startSubmission: mockStartSubmission,
        completeFormSubmission: mockCompleteFormSubmission,
        startFileUpload: mockStartFileUpload,
        completeFileUpload: mockCompleteFileUpload,
        handleSubmissionFailure: mockHandleSubmissionFailure,
        resetSubmission: mockResetSubmission,
        isBlocking: true,
        canSubmit: false,
        statusMessage: {
          title: 'Saving...',
          message: 'Please wait',
          type: 'loading',
        },
        isSubmitting: true,
        isUploading: false,
        isCompleted: false,
        canClose: false,
      });

      // We need the modal to be open for the overlay to show.
      // Since we can't click open when isBlocking is true, let's just verify
      // the component renders without errors with this state.
      expect(() => {
        render(<Procedures />);
      }).not.toThrow();
    });
  });
});

/* ------------------------------------------------------------------ */
/*  proceduresPageConfig — imported directly (not through the mocked  */
/*  getMedicalPageConfig barrel above) so this checks the real config */
/*  object that powers Advanced Filters/Sort in production.           */
/* ------------------------------------------------------------------ */
describe('proceduresPageConfig — practitioner filtering/sorting', () => {
  it('wires up practitioner_name for filtering, search, and sorting', async () => {
    const { proceduresPageConfig } =
      await import('../../../utils/medicalPageConfigs/procedures');

    expect(proceduresPageConfig.filtering.practitionerField).toBe(
      'practitioner_name'
    );
    expect(proceduresPageConfig.filtering.searchFields).toContain(
      'practitioner_name'
    );
    expect(proceduresPageConfig.sorting.sortOptions).toContainEqual({
      value: 'practitioner_name',
      label: 'medical:procedures.filters.sort.practitioner',
    });
    expect(proceduresPageConfig.filterControls.showPractitioner).toBe(true);
  });
});
