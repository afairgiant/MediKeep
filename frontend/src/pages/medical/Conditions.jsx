import { useState, useRef, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { motion } from 'framer-motion';
import { Container, Paper, Stack } from '@mantine/core';
import { IconPlus, IconShieldCheck } from '@tabler/icons-react';
import {
  useMedicalData,
  useDataManagement,
  useEntityFileCounts,
  useViewModalNavigation,
} from '../../hooks';
import { usePersistedViewMode } from '../../hooks/usePersistedViewMode';
import { usePagination } from '../../hooks/usePagination';
import { apiService } from '../../services/api';
import { useDateFormat } from '../../hooks/useDateFormat';
import { getMedicalPageConfig } from '../../utils/medicalPageConfigs';
import { getEntityFormatters } from '../../utils/tableFormatters';
import { PageHeader } from '../../components';
import { ResponsiveTable } from '../../components/adapters';
import MedicalPageFilters from '../../components/shared/MedicalPageFilters';
import MedicalPageActions from '../../components/shared/MedicalPageActions';
import MedicalPageLoading from '../../components/shared/MedicalPageLoading';
import AnimatedCardGrid from '../../components/shared/AnimatedCardGrid';
import PaginationControls from '../../components/shared/PaginationControls';
import EmptyState from '../../components/shared/EmptyState';
import MedicalPageAlerts from '../../components/shared/MedicalPageAlerts';
import { withResponsive } from '../../hoc/withResponsive';
import { useResponsive } from '../../hooks/useResponsive';
import logger from '../../services/logger';
import { useFormSubmissionWithUploads } from '../../hooks/useFormSubmissionWithUploads';
import { linkPendingVisitsOrWarn } from '../../utils/recordVisitLinks';
import {
  linkPendingRecordLinksOrWarn,
  pendingByKind,
} from '../../utils/pendingRecordLinks';
import { RECORD_OWNER_KINDS } from '../../constants/injurySymptomLinks';
import { linkPendingLabResultsOrWarn } from '../../utils/recordLabResultLinks';
import { linkPendingImagingStudiesOrWarn } from '../../utils/recordImagingStudyLinks';
import { linkPendingConditionMedicationsOrWarn } from '../../utils/conditionMedicationLinks';
import {
  ConditionCard,
  ConditionViewModal,
  ConditionFormWrapper,
} from '../../components/medical/conditions';
import { usePatientPermissions } from '../../hooks/usePatientPermissions';
import {
  INITIAL_CONDITION_FORM_DATA,
  buildConditionPayload,
  validateConditionForm,
} from '../../utils/conditionFormUtils';

const Conditions = () => {
  const { t } = useTranslation(['common', 'shared']);
  const { isViewOnly, viewOnlyTooltip } = usePatientPermissions();
  const { formatDate } = useDateFormat();
  const navigate = useNavigate();
  const responsive = useResponsive();
  const [viewMode, setViewMode] = usePersistedViewMode('conditions');
  const {
    page,
    setPage,
    pageSize,
    handlePageSizeChange,
    paginateData,
    totalPages,
    resetPage,
    clampPage,
    PAGE_SIZE_OPTIONS,
  } = usePagination();

  // Practitioners for the practitioner dropdown
  const [practitioners, setPractitioners] = useState([]);

  // Standardized data management
  const {
    items: conditions,
    currentPatient,
    loading,
    listLoading,
    error,
    successMessage,
    createItem,
    updateItem,
    deleteItem,
    refreshData,
    clearError,
    formError,
    setFormError,
  } = useMedicalData({
    entityName: 'condition',
    entityLabel: t('medical:entityNames.condition'),
    apiMethodsConfig: {
      getAll: signal => apiService.getConditions(signal),
      getByPatient: (patientId, signal) =>
        apiService.getPatientConditions(patientId, signal),
      create: (data, signal) => apiService.createCondition(data, signal),
      update: (id, data, signal) =>
        apiService.updateCondition(id, data, signal),
      delete: (id, signal) => apiService.deleteCondition(id, signal),
    },
    requiresPatient: true,
  });

  // Standardized filtering and sorting using configuration
  const config = getMedicalPageConfig('conditions');
  const dataManagement = useDataManagement(conditions, config);

  // File count management for cards
  const { fileCounts, fileCountsLoading, cleanupFileCount, refreshFileCount } =
    useEntityFileCounts('condition', conditions);

  // View modal navigation with URL deep linking
  const {
    isOpen: showViewModal,
    viewingItem: viewingCondition,
    openModal: handleViewCondition,
    closeModal: handleCloseViewModal,
  } = useViewModalNavigation({
    items: conditions,
    loading,
  });

  // Get standardized formatters for conditions
  const conditionsFormatters = getEntityFormatters(
    'conditions',
    [],
    navigate,
    null,
    formatDate
  );

  // Form and UI state
  const [showModal, setShowModal] = useState(false);
  const [editingCondition, setEditingCondition] = useState(null);
  const [formData, setFormData] = useState({
    ...INITIAL_CONDITION_FORM_DATA,
    pending_medication_links: [], // Linked once the condition is created
    pending_lab_result_links: [],
    pending_visit_links: [],
    pending_injury_links: [],
    pending_symptom_links: [],
    pending_imaging_study_links: [],
  });

  // Document management state
  const [documentManagerMethods, setDocumentManagerMethods] = useState(null);

  // Track if we need to refresh after form submission
  const needsRefreshAfterSubmissionRef = useRef(false);

  const {
    startSubmission,
    completeFormSubmission,
    startFileUpload,
    completeFileUpload,
    handleSubmissionFailure,
    resetSubmission,
    isBlocking,
    canSubmit,
    statusMessage,
  } = useFormSubmissionWithUploads({
    entityType: 'condition',
    onFormError: setFormError,
    onSuccess: () => {
      setShowModal(false);
      setEditingCondition(null);
      setFormData({
        condition_name: '',
        diagnosis: '',
        notes: '',
        status: 'active',
        severity: '',
        practitioner_id: '',
        icd10_code: '',
        snomed_code: '',
        code_description: '',
        onset_date: '',
        end_date: '',
        tags: [],
        pending_medication_links: [],
        pending_lab_result_links: [],
        pending_visit_links: [],
        pending_injury_links: [],
        pending_symptom_links: [],
        pending_imaging_study_links: [],
      });
      setDocumentManagerMethods(null);

      if (needsRefreshAfterSubmissionRef.current) {
        needsRefreshAfterSubmissionRef.current = false;
        refreshData();
      }
    },
    onError: error => {
      logger.error('conditions_form_error', {
        message: 'Form submission error in conditions',
        error,
        component: 'Conditions',
      });
    },
    component: 'Conditions',
  });

  const handleAddCondition = () => {
    resetSubmission();
    setFormError(null);
    setDocumentManagerMethods(null);
    setEditingCondition(null);
    setFormData({
      ...INITIAL_CONDITION_FORM_DATA,
      pending_medication_links: [],
      pending_lab_result_links: [],
      pending_visit_links: [],
      pending_injury_links: [],
      pending_symptom_links: [],
      pending_imaging_study_links: [],
    });
    setShowModal(true);
  };

  // Load practitioners for the dropdown
  useEffect(() => {
    if (currentPatient?.id) {
      apiService
        .getPractitioners()
        .then(response => {
          setPractitioners(response || []);
        })
        .catch(error => {
          logger.error('Failed to fetch practitioners:', error);
          setPractitioners([]);
        });
    }
  }, [currentPatient?.id]);

  const handleEditCondition = condition => {
    resetSubmission();
    setFormError(null);
    setEditingCondition(condition);
    // Apply default status early if condition doesn't have one
    setFormData({
      condition_name: condition.condition_name || '',
      diagnosis: condition.diagnosis || '',
      notes: condition.notes || '',
      status: condition.status || 'active', // Default status applied early for consistency
      severity: condition.severity || '',
      practitioner_id: condition.practitioner_id
        ? condition.practitioner_id.toString()
        : '',
      icd10_code: condition.icd10_code || '',
      snomed_code: condition.snomed_code || '',
      code_description: condition.code_description || '',
      onset_date: condition.onset_date
        ? condition.onset_date.split('T')[0]
        : '',
      end_date: condition.end_date ? condition.end_date.split('T')[0] : '',
      tags: condition.tags || [],
      pending_medication_links: [], // Not used during edit, but keeps formData shape consistent
      pending_lab_result_links: [],
      pending_visit_links: [],
      pending_injury_links: [],
      pending_symptom_links: [],
      pending_imaging_study_links: [],
    });
    setShowModal(true);
  };

  const handleDeleteCondition = async conditionId => {
    const success = await deleteItem(conditionId);
    if (success) {
      cleanupFileCount(conditionId);
      await refreshData();
    }
  };

  const handlePractitionerClick = practitionerId => {
    navigate(`/practitioners?view=${practitionerId}`);
  };

  const handleSubmit = async e => {
    e.preventDefault();

    const validationError = validateConditionForm(formData, currentPatient?.id);
    if (validationError) {
      setFormError(validationError);
      return;
    }

    startSubmission();

    if (!canSubmit) {
      return;
    }

    const conditionData = buildConditionPayload(formData, currentPatient.id);

    try {
      let success;
      let resultId;
      let createdCondition = null;

      if (editingCondition) {
        const result = await updateItem(editingCondition.id, conditionData);
        success = !!result;
        resultId = editingCondition.id;
      } else {
        const result = await createItem(conditionData);
        success = !!result;
        resultId = result?.id;
        if (success) {
          createdCondition = result;
          needsRefreshAfterSubmissionRef.current = true;
        }
      }

      // Link what was chosen in the Add form now that the record exists
      if (success && resultId && !editingCondition) {
        await Promise.allSettled([
          linkPendingRecordLinksOrWarn(
            'conditions',
            resultId,
            pendingByKind(formData, RECORD_OWNER_KINDS.conditions)
          ),
          linkPendingVisitsOrWarn(
            'conditions',
            resultId,
            formData.pending_visit_links
          ),
          linkPendingLabResultsOrWarn(
            'conditions',
            resultId,
            formData.pending_lab_result_links
          ),
          linkPendingConditionMedicationsOrWarn(
            resultId,
            formData.pending_medication_links
          ),
          linkPendingImagingStudiesOrWarn(
            'conditions',
            resultId,
            formData.pending_imaging_study_links
          ),
        ]);
      }

      completeFormSubmission(success, resultId);

      if (success && resultId) {
        const hasPendingFiles = documentManagerMethods?.hasPendingFiles?.();

        if (hasPendingFiles) {
          logger.info('conditions_starting_file_upload', {
            message: 'Starting file upload process',
            conditionId: resultId,
            pendingFilesCount: documentManagerMethods.getPendingFilesCount(),
            component: 'Conditions',
          });

          const pendingCount = documentManagerMethods.getPendingFilesCount();

          startFileUpload();

          try {
            await documentManagerMethods.uploadPendingFiles(resultId);
            completeFileUpload(true, pendingCount, 0);
          } catch (uploadError) {
            logger.error('conditions_file_upload_error', {
              message: 'File upload failed',
              conditionId: resultId,
              error: uploadError.message,
              component: 'Conditions',
            });
            completeFileUpload(false, 0, pendingCount);
            // Saved now, so Save again updates it instead of adding a copy
            if (createdCondition) setEditingCondition(createdCondition);
          }
        } else {
          completeFileUpload(true, 0, 0);
        }
      }
    } catch (error) {
      logger.error('conditions_submission_error', {
        message: 'Form submission failed',
        error: error.message,
        component: 'Conditions',
      });
      handleSubmissionFailure(error, 'form');
    }
  };

  const handleInputChange = e => {
    const { name, value } = e.target;
    setFormData(prev => ({
      ...prev,
      [name]: value,
    }));
  };

  const filteredConditions = dataManagement.data;
  const paginatedConditions = paginateData(filteredConditions);

  useEffect(() => {
    resetPage();
  }, [dataManagement.hasActiveFilters, resetPage]);
  useEffect(() => {
    clampPage(filteredConditions.length);
  }, [filteredConditions.length, clampPage]);

  if (listLoading) {
    return (
      <MedicalPageLoading
        message={t('conditions.loading', 'Loading conditions...')}
      />
    );
  }

  return (
    <Container size="xl" py="sm">
      <PageHeader
        title={t('shared:labels.medicalConditions', 'Medical Conditions')}
        icon="🩺"
      />

      <Stack gap="sm" mt="md">
        <MedicalPageAlerts
          error={error}
          successMessage={successMessage}
          onClearError={clearError}
        />

        <MedicalPageActions
          primaryAction={{
            label: t('conditions.addNew', 'Add New Condition'),
            onClick: handleAddCondition,
            leftSection: <IconPlus size={16} />,
            size: 'sm',
            disabled: isViewOnly,
            tooltip: viewOnlyTooltip,
          }}
          viewMode={viewMode}
          onViewModeChange={setViewMode}
          viewToggleSize="sm"
          mb={0}
        />

        {/* Mantine Filter Controls */}
        <MedicalPageFilters dataManagement={dataManagement} config={config} />

        {/* Form Modal */}
        <ConditionFormWrapper
          formError={formError}
          isOpen={showModal}
          patientId={currentPatient?.id}
          onClose={() => {
            if (isBlocking) return;
            // Files added in the Edit form are attached straight away, so refresh
            // the card's count even when the form closes without saving
            if (editingCondition) refreshFileCount(editingCondition.id);
            setShowModal(false);
            // A new record whose upload failed is saved but not listed yet
            if (needsRefreshAfterSubmissionRef.current) {
              needsRefreshAfterSubmissionRef.current = false;
              refreshData();
            }
          }}
          title={
            editingCondition
              ? t('conditions.editTitle', 'Edit Condition')
              : t('conditions.addTitle', 'Add New Condition')
          }
          formData={formData}
          onInputChange={handleInputChange}
          onSubmit={handleSubmit}
          editingCondition={editingCondition}
          practitioners={practitioners}
          onPractitionerCreated={p => setPractitioners(prev => [...prev, p])}
          isLoading={isBlocking}
          statusMessage={statusMessage}
          onDocumentManagerRef={setDocumentManagerMethods}
          onFileUploadComplete={(success, _completedCount, _failedCount) => {
            if (success && editingCondition?.id) {
              refreshFileCount(editingCondition.id);
            }
          }}
          navigate={navigate}
        />

        {/* Content */}
        <motion.div
          initial={{ opacity: 0, y: 20 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.5, delay: 0.2 }}
        >
          {filteredConditions.length === 0 ? (
            <EmptyState
              icon={IconShieldCheck}
              title={t('conditions.noResults', 'No medical conditions found')}
              hasActiveFilters={dataManagement.hasActiveFilters}
              filteredMessage={t(
                'shared:emptyStates.adjustSearch',
                'Try adjusting your search or filter criteria.'
              )}
              noDataMessage={t(
                'conditions.getStarted',
                'Click "Add New Condition" to get started.'
              )}
            />
          ) : viewMode === 'cards' ? (
            <AnimatedCardGrid
              items={paginatedConditions}
              renderCard={condition => (
                <ConditionCard
                  condition={condition}
                  onView={handleViewCondition}
                  onEdit={handleEditCondition}
                  onDelete={handleDeleteCondition}
                  navigate={navigate}
                  fileCount={fileCounts[condition.id] || 0}
                  fileCountLoading={fileCountsLoading[condition.id] || false}
                  disableActions={isViewOnly}
                  disableActionsTooltip={viewOnlyTooltip}
                />
              )}
            />
          ) : (
            <Paper shadow="sm" radius="md" withBorder>
              <ResponsiveTable
                data={paginatedConditions}
                pagination={false}
                sortBy={dataManagement.sortBy}
                sortDirection={dataManagement.sortOrder}
                onSort={dataManagement.handleSortChange}
                disableEdit={isViewOnly}
                disableDelete={isViewOnly}
                disableActionsTooltip={viewOnlyTooltip}
                columns={[
                  {
                    header: t('shared:labels.condition', 'Condition'),
                    accessor: 'diagnosis',
                    priority: 'high',
                    width: 200,
                  },
                  {
                    header: t('shared:fields.severity', 'Severity'),
                    accessor: 'severity',
                    priority: 'high',
                    width: 120,
                  },
                  {
                    header: t('shared:fields.onsetDate', 'Onset Date'),
                    accessor: 'onset_date',
                    priority: 'medium',
                    width: 130,
                  },
                  {
                    header: t('shared:labels.endDate', 'End Date'),
                    accessor: 'end_date',
                    priority: 'low',
                    width: 130,
                  },
                  {
                    header: t('shared:fields.status', 'Status'),
                    accessor: 'status',
                    priority: 'high',
                    width: 100,
                  },
                  {
                    header: t('conditions.table.icd10', 'ICD-10'),
                    accessor: 'icd10_code',
                    priority: 'low',
                    width: 100,
                  },
                  {
                    header: t('shared:tabs.notes', 'Notes'),
                    accessor: 'notes',
                    priority: 'low',
                    width: 200,
                  },
                ]}
                patientData={currentPatient}
                tableName={t('shared:labels.medicalConditions', 'Conditions')}
                onView={handleViewCondition}
                onEdit={handleEditCondition}
                onDelete={handleDeleteCondition}
                formatters={{
                  diagnosis: conditionsFormatters.condition_name,
                  severity: conditionsFormatters.severity,
                  onset_date: conditionsFormatters.onset_date,
                  end_date: conditionsFormatters.end_date,
                  status: conditionsFormatters.status,
                  icd10_code: conditionsFormatters.simple,
                  notes: conditionsFormatters.notes,
                }}
                dataType="medical"
                responsive={responsive}
              />
            </Paper>
          )}
          {filteredConditions.length > 0 && (
            <PaginationControls
              page={page}
              totalPages={totalPages(filteredConditions.length)}
              pageSize={pageSize}
              totalRecords={filteredConditions.length}
              onPageChange={setPage}
              onPageSizeChange={handlePageSizeChange}
              pageSizeOptions={PAGE_SIZE_OPTIONS}
            />
          )}
        </motion.div>

        {/* Condition View Modal */}
        <ConditionViewModal
          isOpen={showViewModal}
          onClose={handleCloseViewModal}
          condition={viewingCondition}
          onEdit={handleEditCondition}
          practitioners={practitioners}
          onPractitionerClick={handlePractitionerClick}
          navigate={navigate}
          disableEdit={isViewOnly}
          disableEditTooltip={viewOnlyTooltip}
        />
      </Stack>
    </Container>
  );
};

// Wrap with responsive HOC for enhanced responsive capabilities
export default withResponsive(Conditions, {
  injectResponsive: true,
  displayName: 'ResponsiveConditions',
});
