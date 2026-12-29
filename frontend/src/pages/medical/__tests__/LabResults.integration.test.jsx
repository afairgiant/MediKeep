import { vi } from 'vitest';

/**
 * @jest-environment jsdom
 */
import { useEffect } from 'react';
import {
  act,
  screen,
  waitFor,
  within,
  fireEvent,
} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { notifications } from '@mantine/notifications';
import { renderWithPatient } from '../../../test-utils/render';
import { labTestComponentApi } from '../../../services/api/labTestComponentApi';
import LabResults from '../LabResults';

// --- Hoisted mock functions ---
const {
  useMedicalData,
  useDataManagement,
  usePersistedViewMode,
  useViewModalNavigation,
  pendingLinks,
} = vi.hoisted(() => ({
  useMedicalData: vi.fn(),
  useDataManagement: vi.fn(),
  usePersistedViewMode: vi.fn(),
  useViewModalNavigation: vi.fn(),
  // What the Add form's link tabs hold; set by a test, read by the form mock
  pendingLinks: { current: null },
}));

// --- Hook mocks ---
vi.mock('../../../hooks/useMedicalData', () => ({ useMedicalData }));
vi.mock('../../../hooks/useDataManagement', () => ({
  useDataManagement,
  default: useDataManagement,
}));
vi.mock('../../../hooks/useViewModalNavigation', () => ({
  useViewModalNavigation,
}));
vi.mock('../../../hooks/usePersistedViewMode', () => ({
  usePersistedViewMode,
}));
vi.mock('../../../hooks/useEntityFileCounts', () => ({
  useEntityFileCounts: () => ({
    fileCounts: {},
    fileCountsLoading: false,
    cleanupFileCount: vi.fn(),
  }),
}));
vi.mock('../../../hooks/useResponsive', () => ({
  useResponsive: () => ({ isMobile: false, isTablet: false, isDesktop: true }),
}));
vi.mock('../../../hooks/useDateFormat', () => ({
  useDateFormat: () => ({
    formatDate: d => d || '',
    formatDateTime: d => d || '',
  }),
}));
vi.mock('../../../hooks/useGlobalData', () => ({
  usePractitioners: () => ({
    practitioners: [
      { id: 1, name: 'Dr. Anderson', specialty: 'Internal Medicine' },
      { id: 2, name: 'Dr. Miller', specialty: 'Cardiology' },
    ],
    loading: false,
  }),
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
vi.mock('../../../hooks/useFormSubmissionWithUploads', () => ({
  useFormSubmissionWithUploads: () => ({
    submissionState: {
      isSubmitting: false,
      isUploading: false,
      isCompleted: false,
      canClose: true,
    },
    startSubmission: vi.fn(),
    completeFormSubmission: vi.fn(),
    startFileUpload: vi.fn(),
    completeFileUpload: vi.fn(),
    handleSubmissionFailure: vi.fn(),
    resetSubmission: vi.fn(),
    isBlocking: false,
    canSubmit: true,
    statusMessage: null,
    isSubmitting: false,
    isUploading: false,
    isCompleted: false,
    canClose: true,
  }),
}));

// --- Service mocks ---
vi.mock('../../../services/api', () => ({
  apiService: {
    getLabResults: vi.fn(() => Promise.resolve([])),
    getPatientLabResults: vi.fn(() => Promise.resolve([])),
    createLabResult: vi.fn(() => Promise.resolve({})),
    updateLabResult: vi.fn(() => Promise.resolve({})),
    deleteLabResult: vi.fn(() => Promise.resolve()),
    getLabResult: vi.fn(() => Promise.resolve({})),
    getLabResultConditions: vi.fn(() => Promise.resolve([])),
    getPatientConditions: vi.fn(() => Promise.resolve([])),
    getPatientEncounters: vi.fn(() => Promise.resolve([])),
    getLabResultEncounters: vi.fn(() => Promise.resolve([])),
    getPatientMedications: vi.fn(() => Promise.resolve([])),
    getLabResultMedications: vi.fn(() => Promise.resolve([])),
    createLabResultMedication: vi.fn(() => Promise.resolve({})),
    getPatientProcedures: vi.fn(() => Promise.resolve([])),
    getLabResultProcedures: vi.fn(() => Promise.resolve([])),
    createLabResultCondition: vi.fn(() => Promise.resolve({})),
    createLabResultProcedure: vi.fn(() => Promise.resolve({})),
    getPatientTreatments: vi.fn(() => Promise.resolve([])),
    getLabResultTreatments: vi.fn(() => Promise.resolve([])),
    createLabResultTreatment: vi.fn(() => Promise.resolve({})),
    createRecordImagingStudyLinksBulk: vi.fn(() => Promise.resolve([])),
  },
}));
vi.mock('../../../services/logger', () => ({
  default: { info: vi.fn(), error: vi.fn(), debug: vi.fn(), warn: vi.fn() },
}));

vi.mock('../../../services/api/labTestComponentApi', () => ({
  labTestComponentApi: {
    getAllForPatient: vi.fn(() => Promise.resolve([])),
    update: vi.fn(),
  },
}));

// --- Utility mocks ---
vi.mock('../../../utils/medicalPageConfigs', () => ({
  getMedicalPageConfig: () => ({
    entityName: 'lab_results',
    filters: [],
    sortOptions: [],
    defaultSort: 'ordered_date',
  }),
}));
vi.mock('../../../utils/tableFormatters', () => ({
  getEntityFormatters: () => ({}),
}));
vi.mock('../../../utils/linkNavigation', () => ({
  navigateToEntity: vi.fn(),
}));
vi.mock('../../../utils/helpers', () => ({
  createCardClickHandler: (handler, item) => e => {
    if (e.target.tagName === 'BUTTON') return;
    handler(item);
  },
}));

// --- HOC mock ---
vi.mock('../../../hoc/withResponsive', () => ({
  withResponsive: Component => Component,
}));

// --- Component mocks ---
vi.mock('../../../components', () => ({
  PageHeader: ({ title }) => <div data-testid="page-header">{title}</div>,
}));
vi.mock('../../../components/shared/MedicalPageActions', () => ({
  default: ({
    primaryAction,
    secondaryActions,
    viewMode: _viewMode,
    onViewModeChange,
    rightChildren,
  }) => (
    <div data-testid="page-actions">
      {rightChildren}
      {primaryAction && (
        <button onClick={primaryAction.onClick} data-testid="add-button">
          {primaryAction.label}
        </button>
      )}
      {secondaryActions &&
        secondaryActions.map((action, i) => (
          <button
            key={i}
            onClick={action.onClick}
            data-testid={`secondary-action-${i}`}
          >
            {action.label}
          </button>
        ))}
      {onViewModeChange && (
        <>
          <button
            onClick={() => onViewModeChange('panels')}
            data-testid="panels-btn"
          >
            Labs
          </button>
          <button
            onClick={() => onViewModeChange('components')}
            data-testid="components-btn"
          >
            Results
          </button>
        </>
      )}
    </div>
  ),
}));
vi.mock('../../../components/shared/MedicalPageFilters', () => ({
  default: () => <div data-testid="page-filters">Filters</div>,
}));
vi.mock('../../../components/shared/MedicalPageLoading', () => ({
  default: ({ message }) => <div data-testid="loading">{message}</div>,
}));
vi.mock('../../../components/shared/MedicalPageAlerts', () => ({
  default: ({ error, successMessage }) => (
    <div data-testid="alerts">
      {error && <span data-testid="error-alert">{error}</span>}
      {successMessage && (
        <span data-testid="success-alert">{successMessage}</span>
      )}
    </div>
  ),
}));
vi.mock('../../../components/shared/EmptyState', () => ({
  default: ({ title, message }) => (
    <div data-testid="empty-state">
      <span>{title}</span>
      {message && <span>{message}</span>}
    </div>
  ),
}));
vi.mock('../../../components/shared/AnimatedCardGrid', () => ({
  default: ({ items, renderCard }) => (
    <div data-testid="card-grid">
      {items.map(item => (
        <div key={item.id} data-testid={`card-wrapper-${item.id}`}>
          {renderCard(item)}
        </div>
      ))}
    </div>
  ),
}));
vi.mock('../../../components/shared/FileCountBadge', () => ({
  default: () => null,
}));
vi.mock('../../../components/shared/FormLoadingOverlay', () => ({
  default: () => null,
}));
vi.mock('../../../components/adapters', () => ({
  ResponsiveTable: ({ data, columns, onView, onEdit, onDelete }) => (
    <table data-testid="responsive-table">
      <thead>
        <tr>
          {columns.map(col => (
            <th key={col.accessor}>{col.header}</th>
          ))}
        </tr>
      </thead>
      <tbody>
        {data.map(row => (
          <tr key={row.id}>
            {columns.map(col => (
              <td key={col.accessor}>{String(row[col.accessor] ?? '')}</td>
            ))}
            <td>
              <button onClick={() => onView(row)}>View</button>
              <button onClick={() => onEdit(row)}>Edit</button>
              <button onClick={() => onDelete(row.id)}>Delete</button>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  ),
}));

// --- Lab result component mocks ---
vi.mock('../../../components/medical/labresults/LabResultCard', () => ({
  default: ({ labResult, onView, onEdit, onDelete }) => (
    <div data-testid={`lab-card-${labResult.id}`}>
      <span>{labResult.test_name}</span>
      <span>{labResult.test_category}</span>
      <span>{labResult.test_code}</span>
      <span>{labResult.status}</span>
      <span>{labResult.facility}</span>
      {labResult.ordered_date && <span>{labResult.ordered_date}</span>}
      {labResult.completed_date && <span>{labResult.completed_date}</span>}
      {labResult.notes && <span>{labResult.notes}</span>}
      <button onClick={() => onView(labResult)}>View</button>
      <button onClick={() => onEdit(labResult)}>Edit</button>
      <button onClick={() => onDelete(labResult.id)}>Delete</button>
    </div>
  ),
}));
vi.mock('../../../components/medical/labresults/LabResultViewModal', () => {
  const LabResultViewModalMock = ({
    isOpen,
    onClose,
    labResult,
    onEdit,
    labResultConditions,
    fetchLabResultConditions,
  }) => {
    // Like the real dialog, ask the page for the saved links when it opens
    useEffect(() => {
      if (isOpen && labResult) fetchLabResultConditions?.(labResult.id);
      // The page rebuilds its fetcher on every render; the dialog opening is what counts
      // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [isOpen, labResult?.id]);
    if (!isOpen || !labResult) return null;
    return (
      <div
        data-testid="view-modal"
        data-conditions={String(
          labResultConditions?.[labResult.id]?.length ??
            labResultConditions?.[labResult.id]
        )}
        role="dialog"
      >
        <h2>Lab Result Details</h2>
        <span>{labResult.test_name}</span>
        {labResult.labs_result && <pre>{labResult.labs_result}</pre>}
        {labResult.notes && <span>{labResult.notes}</span>}
        <button onClick={onClose}>Close</button>
        <button onClick={() => onEdit(labResult)}>Edit</button>
      </div>
    );
  };
  return { default: LabResultViewModalMock };
});
vi.mock('../../../components/medical/labresults/LabResultFormWrapper', () => {
  const LabResultFormWrapperMock = ({
    isOpen,
    onClose,
    title,
    formData,
    onInputChange,
    onSubmit,
    onPendingRelationshipsRef,
  }) => {
    // Like the real form, hand the page the links chosen in the Add form
    useEffect(() => {
      if (isOpen && pendingLinks.current) {
        onPendingRelationshipsRef?.({
          hasPendingRelationships: () => true,
          getPendingRelationships: () => pendingLinks.current,
        });
      }
    }, [isOpen, onPendingRelationshipsRef]);
    if (!isOpen) return null;
    return (
      <div data-testid="form-modal" role="dialog">
        <h2>{title}</h2>
        <form onSubmit={onSubmit}>
          <label htmlFor="lr-test-name">Test Name *</label>
          <input
            id="lr-test-name"
            name="test_name"
            value={formData.test_name || ''}
            onChange={onInputChange}
          />

          <label htmlFor="lr-test-code">Test Code</label>
          <input
            id="lr-test-code"
            name="test_code"
            value={formData.test_code || ''}
            onChange={onInputChange}
          />

          <label htmlFor="lr-category">Test Category</label>
          <input
            id="lr-category"
            name="test_category"
            value={formData.test_category || ''}
            onChange={onInputChange}
          />

          <label htmlFor="lr-facility">Facility</label>
          <input
            id="lr-facility"
            name="facility"
            value={formData.facility || ''}
            onChange={onInputChange}
          />

          <label htmlFor="lr-status">Status</label>
          <input
            id="lr-status"
            name="status"
            value={formData.status || ''}
            onChange={onInputChange}
          />

          <label htmlFor="lr-results">Lab Results</label>
          <textarea
            id="lr-results"
            name="labs_result"
            value={formData.labs_result || ''}
            onChange={onInputChange}
          />

          <label htmlFor="lr-notes">Notes</label>
          <textarea
            id="lr-notes"
            name="notes"
            value={formData.notes || ''}
            onChange={onInputChange}
          />

          <button type="submit">Submit</button>
          <button type="button" onClick={onClose}>
            Cancel
          </button>
        </form>
      </div>
    );
  };
  return { default: LabResultFormWrapperMock };
});

vi.mock(
  '../../../components/medical/labresults/LabResultQuickImportModal',
  () => ({
    default: () => null,
  })
);
vi.mock('../../../components/medical/labresults/TestPanelCreateDialog', () => ({
  default: ({ opened, onClose }) => {
    if (!opened) return null;
    return (
      <div data-testid="panel-create-dialog" role="dialog">
        <button onClick={onClose}>Cancel</button>
      </div>
    );
  },
}));

// --- Framer motion mock ---
vi.mock('framer-motion', () => ({
  motion: { div: ({ children, ...props }) => <div {...props}>{children}</div> },
  AnimatePresence: ({ children }) => <>{children}</>,
}));

// ============================================================
// Test Data
// ============================================================
const mockLabResults = [
  {
    id: 1,
    test_name: 'Complete Blood Count (CBC)',
    test_code: 'CBC',
    test_category: 'Hematology',
    test_type: 'Blood Test',
    facility: 'Quest Diagnostics',
    status: 'completed',
    labs_result:
      'WBC: 6.8 K/uL (Normal)\nRBC: 4.5 M/uL (Normal)\nHgb: 14.2 g/dL (Normal)\nHct: 42.1% (Normal)',
    ordered_date: '2024-01-15',
    completed_date: '2024-01-16',
    notes: 'All values within normal range',
    practitioner_id: 1,
    patient_id: 1,
  },
  {
    id: 2,
    test_name: 'Lipid Panel',
    test_code: 'LIPID',
    test_category: 'Chemistry',
    test_type: 'Blood Test',
    facility: 'LabCorp',
    status: 'completed',
    labs_result:
      'Total Cholesterol: 195 mg/dL (Normal)\nLDL: 115 mg/dL (Borderline High)\nHDL: 55 mg/dL (Normal)\nTriglycerides: 125 mg/dL (Normal)',
    ordered_date: '2024-01-10',
    completed_date: '2024-01-11',
    notes: 'LDL slightly elevated, recommend diet modification',
    practitioner_id: 2,
    patient_id: 1,
  },
  {
    id: 3,
    test_name: 'Thyroid Function Tests',
    test_code: 'TSH',
    test_category: 'Endocrinology',
    test_type: 'Blood Test',
    facility: 'Hospital Lab',
    status: 'pending',
    labs_result: '',
    ordered_date: '2024-01-20',
    completed_date: null,
    notes: 'Follow-up for thyroid symptoms',
    practitioner_id: 1,
    patient_id: 1,
  },
];

const mockDataManagement = {
  data: mockLabResults,
  filters: { search: '', status: '', category: '', dateRange: '' },
  updateFilter: vi.fn(),
  clearFilters: vi.fn(),
  hasActiveFilters: false,
  statusOptions: [
    { value: 'ordered', label: 'Ordered' },
    { value: 'pending', label: 'Pending' },
    { value: 'completed', label: 'Completed' },
  ],
  categoryOptions: [
    { value: 'hematology', label: 'Hematology' },
    { value: 'chemistry', label: 'Chemistry' },
    { value: 'endocrinology', label: 'Endocrinology' },
  ],
  dateRangeOptions: [],
  sortOptions: [],
  sortBy: 'ordered_date',
  sortOrder: 'desc',
  handleSortChange: vi.fn(),
  totalCount: mockLabResults.length,
  filteredCount: mockLabResults.length,
};

const defaultMedicalData = {
  items: mockLabResults,
  currentPatient: { id: 1, first_name: 'John', last_name: 'Doe' },
  loading: false,
  error: null,
  successMessage: null,
  createItem: vi.fn().mockResolvedValue({}),
  updateItem: vi.fn().mockResolvedValue({}),
  deleteItem: vi.fn().mockResolvedValue({}),
  refreshData: vi.fn(),
  clearError: vi.fn(),
  formError: null,
  setFormError: vi.fn(),
  setError: vi.fn(),
  setSuccessMessage: vi.fn(),
};

// ============================================================
// Tests
// ============================================================
describe('Lab Results Page Integration Tests', () => {
  beforeEach(() => {
    useMedicalData.mockReturnValue({ ...defaultMedicalData });
    useDataManagement.mockReturnValue({ ...mockDataManagement });
    usePersistedViewMode.mockReturnValue(['panels', vi.fn()]);
    useViewModalNavigation.mockReturnValue({
      isOpen: false,
      viewingItem: null,
      openModal: vi.fn(),
      closeModal: vi.fn(),
    });
  });

  afterEach(() => {
    vi.clearAllMocks();
  });

  describe('Page Loading and Initial State', () => {
    test('renders lab results page with initial data', async () => {
      renderWithPatient(<LabResults />);

      expect(screen.getByTestId('page-header')).toBeInTheDocument();

      await waitFor(() => {
        expect(
          screen.getByText('Complete Blood Count (CBC)')
        ).toBeInTheDocument();
        expect(screen.getByText('Lipid Panel')).toBeInTheDocument();
        expect(screen.getByText('Thyroid Function Tests')).toBeInTheDocument();
      });
    });

    test('displays lab result details with categories and statuses', async () => {
      renderWithPatient(<LabResults />);

      await waitFor(() => {
        expect(
          screen.getByText('Complete Blood Count (CBC)')
        ).toBeInTheDocument();
      });

      expect(screen.getByText('Hematology')).toBeInTheDocument();
      expect(screen.getByText('Chemistry')).toBeInTheDocument();
      expect(screen.getByText('Endocrinology')).toBeInTheDocument();

      const completedStatuses = screen.getAllByText('completed');
      expect(completedStatuses.length).toBe(2);
      expect(screen.getByText('pending')).toBeInTheDocument();

      expect(screen.getByText('CBC')).toBeInTheDocument();
      expect(screen.getByText('LIPID')).toBeInTheDocument();
      expect(screen.getByText('TSH')).toBeInTheDocument();
    });

    test('shows ordered and completed dates', async () => {
      renderWithPatient(<LabResults />);

      await waitFor(() => {
        expect(
          screen.getByText('Complete Blood Count (CBC)')
        ).toBeInTheDocument();
      });

      expect(screen.getByText('2024-01-15')).toBeInTheDocument();
      expect(screen.getByText('2024-01-16')).toBeInTheDocument();
      expect(screen.getByText('2024-01-20')).toBeInTheDocument();
    });

    test('displays facilities', async () => {
      renderWithPatient(<LabResults />);

      await waitFor(() => {
        expect(screen.getByText('Quest Diagnostics')).toBeInTheDocument();
      });

      expect(screen.getByText('LabCorp')).toBeInTheDocument();
      expect(screen.getByText('Hospital Lab')).toBeInTheDocument();
    });
  });

  describe('Lab Result CRUD Operations', () => {
    test('edits a lab result through complete workflow', async () => {
      const mockUpdateItem = vi.fn().mockResolvedValue(true);
      useMedicalData.mockReturnValue({
        ...defaultMedicalData,
        updateItem: mockUpdateItem,
      });

      renderWithPatient(<LabResults />);

      await waitFor(() => {
        expect(
          screen.getByText('Complete Blood Count (CBC)')
        ).toBeInTheDocument();
      });

      const cbcWrapper = screen.getByTestId('card-wrapper-1');
      await userEvent.click(within(cbcWrapper).getByText('Edit'));

      const form = screen.getByTestId('form-modal');
      fireEvent.change(within(form).getByLabelText('Test Code'), {
        target: { value: 'GTT', name: 'test_code' },
      });
      fireEvent.change(within(form).getByLabelText('Facility'), {
        target: { value: 'Diabetes Center Lab', name: 'facility' },
      });
      fireEvent.change(within(form).getByLabelText('Notes'), {
        target: { value: 'Pre-diabetes screening', name: 'notes' },
      });

      fireEvent.click(within(form).getByText('Submit'));

      await waitFor(() => {
        expect(mockUpdateItem).toHaveBeenCalledWith(
          1,
          expect.objectContaining({
            test_code: 'GTT',
            facility: 'Diabetes Center Lab',
            notes: 'Pre-diabetes screening',
          })
        );
      });
    });

    test('saves the purpose of the conditions and procedures chosen in the Add form (#1128)', async () => {
      const { apiService } = await import('../../../services/api');
      apiService.createLabResultCondition.mockClear();
      apiService.createLabResultProcedure.mockClear();
      apiService.createLabResultMedication.mockClear();
      pendingLinks.current = {
        conditions: [
          { condition_id: 21, purpose: 'baseline', relevance_note: 'c' },
          { condition_id: 22, purpose: null, relevance_note: null },
        ],
        encounters: [],
        medications: [{ medication_id: 41, relevance_note: 'm' }],
        procedures: [
          { procedure_id: 31, purpose: 'safety', relevance_note: null },
        ],
        treatments: [],
      };
      // The full Add form, not the quick panel dialog
      // (localStorage is a mock in the test setup)
      localStorage.getItem.mockImplementation(key =>
        key === 'medikeep_labresults_advanced_create' ? 'true' : null
      );
      try {
        const mockCreateItem = vi.fn().mockResolvedValue({ id: 55 });
        useMedicalData.mockReturnValue({
          ...defaultMedicalData,
          createItem: mockCreateItem,
        });
        renderWithPatient(<LabResults />);
        await userEvent.click(screen.getByTestId('add-button'));
        const form = await screen.findByTestId('form-modal');
        fireEvent.change(within(form).getByLabelText('Test Name *'), {
          target: { value: 'CBC', name: 'test_name' },
        });
        fireEvent.click(within(form).getByText('Submit'));

        await waitFor(() => {
          expect(apiService.createLabResultCondition).toHaveBeenCalledTimes(2);
        });
        expect(apiService.createLabResultCondition).toHaveBeenCalledWith(55, {
          lab_result_id: 55,
          condition_id: 21,
          purpose: 'baseline',
          relevance_note: 'c',
        });
        expect(apiService.createLabResultCondition).toHaveBeenCalledWith(55, {
          lab_result_id: 55,
          condition_id: 22,
          purpose: null,
          relevance_note: null,
        });
        expect(apiService.createLabResultProcedure).toHaveBeenCalledWith(55, {
          lab_result_id: 55,
          procedure_id: 31,
          purpose: 'safety',
          relevance_note: null,
        });
        // Medication links have no purpose
        expect(apiService.createLabResultMedication).toHaveBeenCalledWith(55, {
          lab_result_id: 55,
          medication_id: 41,
          relevance_note: 'm',
        });
      } finally {
        pendingLinks.current = null;
        localStorage.getItem.mockReset();
      }
    });

    test('links the imaging studies chosen in the Add form, grouped by note (#1439)', async () => {
      const { apiService } = await import('../../../services/api');
      apiService.createRecordImagingStudyLinksBulk.mockClear();
      pendingLinks.current = {
        conditions: [],
        encounters: [],
        medications: [],
        procedures: [],
        treatments: [],
        imagingStudies: [
          { entityId: 61, relevanceNote: 'follow-up', purpose: null },
          { entityId: 62, relevanceNote: 'follow-up', purpose: null },
          { entityId: 63, relevanceNote: null, purpose: null },
        ],
      };
      localStorage.getItem.mockImplementation(key =>
        key === 'medikeep_labresults_advanced_create' ? 'true' : null
      );
      try {
        useMedicalData.mockReturnValue({
          ...defaultMedicalData,
          createItem: vi.fn().mockResolvedValue({ id: 56 }),
        });
        renderWithPatient(<LabResults />);
        await userEvent.click(screen.getByTestId('add-button'));
        const form = await screen.findByTestId('form-modal');
        fireEvent.change(within(form).getByLabelText('Test Name *'), {
          target: { value: 'CBC', name: 'test_name' },
        });
        fireEvent.click(within(form).getByText('Submit'));

        await waitFor(() => {
          expect(
            apiService.createRecordImagingStudyLinksBulk
          ).toHaveBeenCalledTimes(2);
        });
        expect(
          apiService.createRecordImagingStudyLinksBulk
        ).toHaveBeenCalledWith('lab-results', 56, {
          imaging_study_ids: [61, 62],
          relevance_note: 'follow-up',
        });
        expect(
          apiService.createRecordImagingStudyLinksBulk
        ).toHaveBeenCalledWith('lab-results', 56, {
          imaging_study_ids: [63],
          relevance_note: null,
        });
      } finally {
        pendingLinks.current = null;
        localStorage.getItem.mockReset();
      }
    });

    test('edits existing lab result with results and completion date', async () => {
      const mockUpdateItem = vi.fn().mockResolvedValue({});
      useMedicalData.mockReturnValue({
        ...defaultMedicalData,
        updateItem: mockUpdateItem,
      });

      renderWithPatient(<LabResults />);

      await waitFor(() => {
        expect(screen.getByText('Thyroid Function Tests')).toBeInTheDocument();
      });

      // Click edit on thyroid test card
      const thyroidWrapper = screen.getByTestId('card-wrapper-3');
      const editButton = within(thyroidWrapper).getByText('Edit');
      await userEvent.click(editButton);

      const form = screen.getByTestId('form-modal');
      expect(within(form).getByLabelText('Test Name *')).toHaveValue(
        'Thyroid Function Tests'
      );

      // Update status
      fireEvent.change(within(form).getByLabelText('Status'), {
        target: { value: 'completed', name: 'status' },
      });

      // Add results
      fireEvent.change(within(form).getByLabelText('Lab Results'), {
        target: { value: 'TSH: 2.1 mIU/L (Normal)', name: 'labs_result' },
      });

      // Update notes
      fireEvent.change(within(form).getByLabelText('Notes'), {
        target: { value: 'Normal thyroid function.', name: 'notes' },
      });

      fireEvent.click(within(form).getByText('Submit'));

      await waitFor(() => {
        expect(mockUpdateItem).toHaveBeenCalledWith(
          3,
          expect.objectContaining({
            status: 'completed',
            labs_result: 'TSH: 2.1 mIU/L (Normal)',
            notes: 'Normal thyroid function.',
          })
        );
      });
    });

    test('deletes lab result with confirmation', async () => {
      const mockDeleteItem = vi.fn().mockResolvedValue({});
      useMedicalData.mockReturnValue({
        ...defaultMedicalData,
        deleteItem: mockDeleteItem,
      });

      renderWithPatient(<LabResults />);

      await waitFor(() => {
        expect(
          screen.getByText('Complete Blood Count (CBC)')
        ).toBeInTheDocument();
      });

      const cbcWrapper = screen.getByTestId('card-wrapper-1');
      const deleteButton = within(cbcWrapper).getByText('Delete');
      await userEvent.click(deleteButton);

      expect(mockDeleteItem).toHaveBeenCalledWith(1);
    });
  });

  describe('File Management Integration', () => {
    test('submits lab result edit with form data', async () => {
      const mockUpdateItem = vi.fn().mockResolvedValue(true);
      useMedicalData.mockReturnValue({
        ...defaultMedicalData,
        updateItem: mockUpdateItem,
      });

      renderWithPatient(<LabResults />);

      await waitFor(() => {
        expect(screen.getByText('Lipid Panel')).toBeInTheDocument();
      });

      const lipidWrapper = screen.getByTestId('card-wrapper-2');
      await userEvent.click(within(lipidWrapper).getByText('Edit'));

      const form = screen.getByTestId('form-modal');
      fireEvent.change(within(form).getByLabelText('Notes'), {
        target: { value: 'Updated notes', name: 'notes' },
      });
      fireEvent.click(within(form).getByText('Submit'));

      await waitFor(() => {
        expect(mockUpdateItem).toHaveBeenCalled();
      });
    });

    test('views lab result with details', async () => {
      useViewModalNavigation.mockReturnValue({
        isOpen: true,
        viewingItem: mockLabResults[0],
        openModal: vi.fn(),
        closeModal: vi.fn(),
      });

      renderWithPatient(<LabResults />);

      const modal = screen.getByTestId('view-modal');
      expect(within(modal).getByText('Lab Result Details')).toBeInTheDocument();
      expect(
        within(modal).getByText('Complete Blood Count (CBC)')
      ).toBeInTheDocument();
    });

    describe('the saved links the page loads for the opened lab result', () => {
      const openFirstLabResult = () => {
        useViewModalNavigation.mockReturnValue({
          isOpen: true,
          viewingItem: mockLabResults[0],
          openModal: vi.fn(),
          closeModal: vi.fn(),
        });
        renderWithPatient(<LabResults />);
      };

      test('hands the dialog the list, so its tab can show the number', async () => {
        const { apiService } = await import('../../../services/api');
        apiService.getLabResultConditions.mockResolvedValueOnce([
          { id: 1 },
          { id: 2 },
        ]);
        openFirstLabResult();

        await waitFor(() =>
          expect(screen.getByTestId('view-modal')).toHaveAttribute(
            'data-conditions',
            '2'
          )
        );
      });

      test('keeps the newer list when an older request for the same lab result fails later', async () => {
        const { apiService } = await import('../../../services/api');
        let failOlder = () => undefined;
        apiService.getLabResultConditions
          .mockImplementationOnce(
            () =>
              new Promise((_resolve, reject) => {
                failOlder = () => reject(new Error('late'));
              })
          )
          .mockResolvedValueOnce([{ id: 1 }, { id: 2 }]);
        const viewing = isOpen => ({
          isOpen,
          viewingItem: mockLabResults[0],
          openModal: vi.fn(),
          closeModal: vi.fn(),
        });
        useViewModalNavigation.mockReturnValue(viewing(true));
        const { rerender } = renderWithPatient(<LabResults />);

        // Closed and opened again while the first request is still on its way
        useViewModalNavigation.mockReturnValue(viewing(false));
        rerender(<LabResults />);
        useViewModalNavigation.mockReturnValue(viewing(true));
        rerender(<LabResults />);
        await waitFor(() =>
          expect(screen.getByTestId('view-modal')).toHaveAttribute(
            'data-conditions',
            '2'
          )
        );

        await act(async () => {
          failOlder();
        });
        expect(screen.getByTestId('view-modal')).toHaveAttribute(
          'data-conditions',
          '2'
        );
      });

      test('marks the list as failed instead of leaving it loading, when the request fails', async () => {
        const { apiService } = await import('../../../services/api');
        apiService.getLabResultConditions.mockRejectedValueOnce(
          new Error('boom')
        );
        openFirstLabResult();

        await waitFor(() =>
          expect(screen.getByTestId('view-modal')).toHaveAttribute(
            'data-conditions',
            'null'
          )
        );
      });
    });

    test('views lab result with results text', async () => {
      useViewModalNavigation.mockReturnValue({
        isOpen: true,
        viewingItem: mockLabResults[0],
        openModal: vi.fn(),
        closeModal: vi.fn(),
      });

      renderWithPatient(<LabResults />);

      const modal = screen.getByTestId('view-modal');
      expect(within(modal).getByText(/WBC: 6.8 K\/uL/)).toBeInTheDocument();
    });
  });

  describe('Filtering and Search', () => {
    test('filters lab results by status', async () => {
      useDataManagement.mockReturnValue({
        ...mockDataManagement,
        data: mockLabResults.filter(r => r.status === 'completed'),
        hasActiveFilters: true,
      });

      renderWithPatient(<LabResults />);

      await waitFor(() => {
        expect(
          screen.getByText('Complete Blood Count (CBC)')
        ).toBeInTheDocument();
      });

      expect(screen.getByText('Lipid Panel')).toBeInTheDocument();
      expect(
        screen.queryByText('Thyroid Function Tests')
      ).not.toBeInTheDocument();
    });

    test('filters lab results by category', async () => {
      useDataManagement.mockReturnValue({
        ...mockDataManagement,
        data: mockLabResults.filter(r => r.test_category === 'Hematology'),
        hasActiveFilters: true,
      });

      renderWithPatient(<LabResults />);

      await waitFor(() => {
        expect(
          screen.getByText('Complete Blood Count (CBC)')
        ).toBeInTheDocument();
      });

      expect(screen.queryByText('Lipid Panel')).not.toBeInTheDocument();
      expect(
        screen.queryByText('Thyroid Function Tests')
      ).not.toBeInTheDocument();
    });

    test('searches lab results by test name', async () => {
      useDataManagement.mockReturnValue({
        ...mockDataManagement,
        data: mockLabResults.filter(r =>
          r.test_name.toLowerCase().includes('lipid')
        ),
        hasActiveFilters: true,
      });

      renderWithPatient(<LabResults />);

      await waitFor(() => {
        expect(screen.getByText('Lipid Panel')).toBeInTheDocument();
      });

      expect(
        screen.queryByText('Complete Blood Count (CBC)')
      ).not.toBeInTheDocument();
      expect(
        screen.queryByText('Thyroid Function Tests')
      ).not.toBeInTheDocument();
    });
  });

  describe('View Mode Toggle', () => {
    test('switches between panels and components view', async () => {
      const mockSetViewMode = vi.fn();
      usePersistedViewMode.mockReturnValue(['panels', mockSetViewMode]);

      renderWithPatient(<LabResults />);

      await waitFor(() => {
        expect(
          screen.getByText('Complete Blood Count (CBC)')
        ).toBeInTheDocument();
      });

      const componentsButton = screen.getByTestId('components-btn');
      await userEvent.click(componentsButton);

      expect(mockSetViewMode).toHaveBeenCalledWith('components');
    });

    test('defaults the persisted view mode to panels so the first render uses the card grid', () => {
      renderWithPatient(<LabResults />);

      expect(usePersistedViewMode).toHaveBeenCalledWith(
        'lab-results',
        'panels'
      );
    });

    test.each(['cards', 'table'])(
      'coerces legacy persisted "%s" view mode to panels',
      async legacyMode => {
        const mockSetViewMode = vi.fn();
        usePersistedViewMode.mockReturnValue([legacyMode, mockSetViewMode]);

        renderWithPatient(<LabResults />);

        await waitFor(() => {
          expect(mockSetViewMode).toHaveBeenCalledWith('panels');
        });
      }
    );
  });

  describe('Clinical Workflow Integration', () => {
    test('tracks lab result lifecycle from ordered to completed', async () => {
      renderWithPatient(<LabResults />);

      await waitFor(() => {
        expect(screen.getByText('Thyroid Function Tests')).toBeInTheDocument();
      });

      expect(screen.getByText('pending')).toBeInTheDocument();
    });

    test('handles abnormal results display', async () => {
      useViewModalNavigation.mockReturnValue({
        isOpen: true,
        viewingItem: mockLabResults[1],
        openModal: vi.fn(),
        closeModal: vi.fn(),
      });

      renderWithPatient(<LabResults />);

      const modal = screen.getByTestId('view-modal');
      expect(
        within(modal).getByText(/LDL: 115 mg\/dL \(Borderline High\)/)
      ).toBeInTheDocument();
      expect(
        within(modal).getByText(
          'LDL slightly elevated, recommend diet modification'
        )
      ).toBeInTheDocument();
    });

    test('manages follow-up recommendations by editing notes', async () => {
      const mockUpdateItem = vi.fn().mockResolvedValue(true);
      useMedicalData.mockReturnValue({
        ...defaultMedicalData,
        updateItem: mockUpdateItem,
      });

      renderWithPatient(<LabResults />);

      await waitFor(() => {
        expect(screen.getByText('Thyroid Function Tests')).toBeInTheDocument();
      });

      const thyroidWrapper = screen.getByTestId('card-wrapper-3');
      await userEvent.click(within(thyroidWrapper).getByText('Edit'));

      const form = screen.getByTestId('form-modal');
      fireEvent.change(within(form).getByLabelText('Notes'), {
        target: { value: 'Follow-up in 3 months.', name: 'notes' },
      });
      fireEvent.click(within(form).getByText('Submit'));

      await waitFor(() => {
        expect(mockUpdateItem).toHaveBeenCalledWith(
          3,
          expect.objectContaining({
            notes: 'Follow-up in 3 months.',
          })
        );
      });
    });
  });

  describe('Error Handling and Edge Cases', () => {
    test('handles API errors gracefully', async () => {
      const mockUpdateItem = vi.fn().mockResolvedValue(false);
      useMedicalData.mockReturnValue({
        ...defaultMedicalData,
        updateItem: mockUpdateItem,
      });

      renderWithPatient(<LabResults />);

      await waitFor(() => {
        expect(
          screen.getByText('Complete Blood Count (CBC)')
        ).toBeInTheDocument();
      });

      const cbcWrapper = screen.getByTestId('card-wrapper-1');
      await userEvent.click(within(cbcWrapper).getByText('Edit'));

      const form = screen.getByTestId('form-modal');
      fireEvent.click(within(form).getByText('Submit'));

      await waitFor(() => {
        expect(mockUpdateItem).toHaveBeenCalled();
      });
    });

    test('handles missing file attachments gracefully', () => {
      renderWithPatient(<LabResults />);

      expect(screen.getByTestId('page-header')).toBeInTheDocument();
      expect(
        screen.getByText('Complete Blood Count (CBC)')
      ).toBeInTheDocument();
    });

    test('displays empty state when no lab results exist', () => {
      useMedicalData.mockReturnValue({
        ...defaultMedicalData,
        items: [],
      });
      useDataManagement.mockReturnValue({
        ...mockDataManagement,
        data: [],
        totalCount: 0,
        filteredCount: 0,
      });

      renderWithPatient(<LabResults />);

      expect(screen.getByTestId('empty-state')).toBeInTheDocument();
    });
  });

  describe('Form Validation and Data Integrity', () => {
    test('edit form modal opens and has submit button', async () => {
      renderWithPatient(<LabResults />);

      await waitFor(() => {
        expect(
          screen.getByText('Complete Blood Count (CBC)')
        ).toBeInTheDocument();
      });

      const cbcWrapper = screen.getByTestId('card-wrapper-1');
      await userEvent.click(within(cbcWrapper).getByText('Edit'));

      const form = screen.getByTestId('form-modal');
      expect(form).toBeInTheDocument();
      expect(within(form).getByText('Submit')).toBeInTheDocument();
    });

    test('validates and submits date and field changes', async () => {
      const mockUpdateItem = vi.fn().mockResolvedValue(true);
      useMedicalData.mockReturnValue({
        ...defaultMedicalData,
        updateItem: mockUpdateItem,
      });

      renderWithPatient(<LabResults />);

      await waitFor(() => {
        expect(
          screen.getByText('Complete Blood Count (CBC)')
        ).toBeInTheDocument();
      });

      const cbcWrapper = screen.getByTestId('card-wrapper-1');
      await userEvent.click(within(cbcWrapper).getByText('Edit'));

      const form = screen.getByTestId('form-modal');
      fireEvent.change(within(form).getByLabelText('Notes'), {
        target: { value: 'Updated note', name: 'notes' },
      });
      fireEvent.click(within(form).getByText('Submit'));

      await waitFor(() => {
        expect(mockUpdateItem).toHaveBeenCalled();
      });
    });
  });

  describe('Editing a test result from the Table layout (#1470)', () => {
    test('shows why the server refused the change and keeps the entered values', async () => {
      usePersistedViewMode.mockReturnValue(['components', vi.fn()]);
      labTestComponentApi.getAllForPatient.mockResolvedValue([
        {
          id: 5,
          lab_result_id: 1,
          test_name: 'Glucose',
          value: 110,
          unit: 'mg/dL',
          ref_range_min: 70,
          ref_range_max: 99,
          status: 'high',
          category: 'chemistry',
          result_type: 'quantitative',
        },
      ]);
      const reason = 'A result of this type cannot hold a number';
      labTestComponentApi.update.mockRejectedValue(
        Object.assign(new Error(reason), { errorCode: 'VAL-422' })
      );
      const show = vi.spyOn(notifications, 'show');

      renderWithPatient(<LabResults />);
      await userEvent.click(screen.getByRole('button', { name: 'Table' }));
      await userEvent.click(await screen.findByTestId(/^expand-btn-/));
      await userEvent.click(screen.getByRole('button', { name: 'Edit' }));
      const dialog = await screen.findByRole('dialog');
      fireEvent.change(within(dialog).getByLabelText(/minimum/i), {
        target: { value: '100' },
      });
      await userEvent.click(
        within(dialog).getByRole('button', { name: /save changes/i })
      );

      await waitFor(() =>
        expect(show).toHaveBeenCalledWith(
          expect.objectContaining({
            message: expect.stringContaining(reason),
            color: 'red',
          })
        )
      );
      expect(screen.getByRole('dialog')).toBeInTheDocument();
      expect(within(dialog).getByLabelText(/minimum/i)).toHaveValue('100');
      show.mockRestore();
    });
  });
});
