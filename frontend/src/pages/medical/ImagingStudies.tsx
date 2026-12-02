import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { ComponentType, FormEvent, ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { Container, Paper, Stack } from '@mantine/core';
import { IconBodyScan, IconUpload } from '@tabler/icons-react';
import { useMedicalData } from '../../hooks/useMedicalData';
import { useViewModalNavigation } from '../../hooks/useViewModalNavigation';
import { usePersistedViewMode } from '../../hooks/usePersistedViewMode';
import { useResponsive } from '../../hooks/useResponsive';
import { usePagination } from '../../hooks/usePagination';
import { useDataManagement } from '../../hooks/useDataManagement';
import { useDateFormat } from '../../hooks/useDateFormat';
import { usePatientPermissions } from '../../hooks/usePatientPermissions';
import { usePractitioners } from '../../hooks/useGlobalData';
import { apiService } from '../../services/api';
import logger from '../../services/logger';
import { PageHeader as PageHeaderJs } from '../../components';
import { ResponsiveTable as ResponsiveTableJs } from '../../components/adapters';
import PaginationControls from '../../components/shared/PaginationControls';
import MedicalPageFilters from '../../components/shared/MedicalPageFilters';
import MedicalPageActionsJs from '../../components/shared/MedicalPageActions';
import EmptyState from '../../components/shared/EmptyState';
import MedicalPageLoading from '../../components/shared/MedicalPageLoading';
import AnimatedCardGridJs from '../../components/shared/AnimatedCardGrid';
import MedicalPageAlerts from '../../components/shared/MedicalPageAlerts';
import {
  ImagingImportModal,
  ImagingStudyCard,
  ImagingStudyFormWrapper,
  ImagingStudyViewModal,
} from '../../components/medical/imaging';
import {
  getModalityFilterOptions,
  getModalityLabels,
  getStudyTitle,
} from '../../constants/imagingConstants';
import type {
  ImagingStudy,
  ImagingStudyFormData,
  LinkOption,
  Practitioner,
} from '../../types/imaging';

interface DatedRecord {
  id: number;
  date?: string | null;
  procedure_name?: string;
  reason?: string;
}

interface DateFormatHook {
  formatDate: (_date: string | null | undefined) => string;
}

interface ViewModalNavigation {
  isOpen: boolean;
  viewingItem: ImagingStudy | null;
  openModal: (_study: ImagingStudy) => void;
  closeModal: () => void;
}

interface DataManagement {
  data: ImagingStudy[];
  hasActiveFilters: boolean;
  filters: { type: string };
  updateFilter: (_key: string, _value: string) => void;
  sortBy: string;
  sortOrder: string;
  handleSortChange: (_field: string) => void;
}

// The shared page components are untyped JS; these declare the props this page passes
const PageHeader = PageHeaderJs as ComponentType<{
  title: string;
  icon: ReactNode;
}>;
const MedicalPageActions = MedicalPageActionsJs as unknown as ComponentType<{
  primaryAction: {
    label: string;
    onClick: () => void;
    leftSection: ReactNode;
    size: string;
    disabled: boolean;
    tooltip?: string;
  };
  viewMode: string;
  onViewModeChange: (_mode: string) => void;
  viewToggleSize: string;
  mb: number;
}>;
const AnimatedCardGrid = AnimatedCardGridJs as unknown as ComponentType<{
  items: ImagingStudy[];
  columns: Record<string, number>;
  renderCard: (_study: ImagingStudy) => ReactNode;
}>;
const ResponsiveTable = ResponsiveTableJs as ComponentType<
  Record<string, unknown>
>;

const EMPTY_FORM_DATA: ImagingStudyFormData = {
  title: '',
  notes: '',
  report_text: '',
  procedure_id: '',
  encounter_id: '',
  practitioner_id: '',
  tags: [],
};

const NO_PRACTITIONERS: Practitioner[] = [];

const toId = (value: string): number | null => (value ? Number(value) : null);
const toText = (value: string): string | null => (value.trim() ? value : null);
const toFormId = (value: number | null): string =>
  value === null ? '' : String(value);

const toDatedOptions = (
  records: DatedRecord[],
  nameField: 'procedure_name' | 'reason',
  formatDate: DateFormatHook['formatDate']
): LinkOption[] =>
  records.map(record => ({
    value: String(record.id),
    label: [record[nameField], formatDate(record.date)]
      .filter(Boolean)
      .join(' - '),
  }));

/** The patient's procedures and visits for the link pickers, loaded once a study is opened. */
const useLinkTargets = (patientId: number | undefined, enabled: boolean) => {
  const [procedures, setProcedures] = useState<DatedRecord[]>([]);
  const [encounters, setEncounters] = useState<DatedRecord[]>([]);
  const [loading, setLoading] = useState(false);
  const [failed, setFailed] = useState(false);
  const loadedFor = useRef<number | null>(null);

  useEffect(() => {
    if (loadedFor.current === patientId) return undefined;
    // Stale or failed lists must not show while the next load runs
    setProcedures([]);
    setEncounters([]);
    setFailed(false);
    loadedFor.current = null;
    if (!enabled || !patientId) return undefined;
    loadedFor.current = patientId;
    const controller = new AbortController();
    let settled = false;
    setLoading(true);
    // Settled separately so one failing list still leaves the other usable
    Promise.allSettled([
      apiService.getPatientProcedures(patientId, controller.signal),
      apiService.getPatientEncounters(patientId, controller.signal),
    ]).then(([procedureResult, encounterResult]) => {
      settled = true;
      if (controller.signal.aborted) return;
      if (procedureResult.status === 'fulfilled') {
        setProcedures(procedureResult.value ?? []);
      }
      if (encounterResult.status === 'fulfilled') {
        setEncounters(encounterResult.value ?? []);
      }
      const rejected = [procedureResult, encounterResult].filter(
        result => result.status === 'rejected'
      );
      if (rejected.length > 0) {
        // Opening a study again retries
        loadedFor.current = null;
        setFailed(true);
        logger.error('imaging_link_targets_error', {
          message: 'Failed to load procedures or visits for imaging links',
          failedCount: rejected.length,
          component: 'ImagingStudies',
        });
      }
      setLoading(false);
    });
    return () => {
      controller.abort();
      if (!settled) {
        loadedFor.current = null;
        setLoading(false);
      }
    };
  }, [patientId, enabled]);

  return { procedures, encounters, loading, failed };
};

const ImagingStudies = () => {
  const responsive = useResponsive();
  const { t } = useTranslation(['imaging', 'shared']);
  const { formatDate } = useDateFormat() as DateFormatHook;
  const { isViewOnly, viewOnlyTooltip } = usePatientPermissions();
  const { practitioners: loadedPractitioners } = usePractitioners() as {
    practitioners: Practitioner[] | null;
  };
  const practitioners = loadedPractitioners ?? NO_PRACTITIONERS;
  const [viewMode, setViewMode] = usePersistedViewMode('imaging-studies');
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

  const {
    items,
    currentPatient,
    listLoading,
    refreshData,
    error,
    successMessage,
    updateItem,
    deleteItem,
    clearError,
    formError,
    setFormError,
  } = useMedicalData({
    entityName: 'imaging_study',
    entityLabel: t('entityName', 'imaging study'),
    apiMethodsConfig: {
      getAll: (signal: AbortSignal) => apiService.getImagingStudies(signal),
      getByPatient: (patientId: number, signal: AbortSignal) =>
        apiService.getPatientImagingStudies(patientId, signal),
      update: (id: number, data: object, signal: AbortSignal) =>
        apiService.updateImagingStudy(id, data, signal),
      delete: (id: number, signal: AbortSignal) =>
        apiService.deleteImagingStudy(id, signal),
    },
    requiresPatient: true,
  });
  const studies = items as ImagingStudy[];

  const filterConfig = useMemo(
    () => ({
      filtering: {
        searchFields: [
          'title',
          'study_description',
          'body_part',
          'institution_name',
          'referring_physician',
          'accession_number',
          'notes',
        ],
        typeField: 'modalities',
        typeOptions: [
          {
            value: 'all',
            label: t('filters.allModalities', 'All Modalities'),
          },
          ...getModalityFilterOptions(studies, t),
        ],
        dateField: 'study_date',
      },
      sorting: {
        defaultSortBy: 'study_date',
        defaultSortOrder: 'desc',
        sortOptions: [
          {
            value: 'study_date',
            label: t('fields.studyDate', 'Study Date'),
          },
          {
            value: 'name',
            label: t('shared:fields.name', 'Name'),
          },
          {
            value: 'body_part',
            label: t('fields.bodyPart', 'Body Part'),
          },
        ],
        sortTypes: {
          study_date: 'date',
          body_part: 'string',
          modalities: 'string',
          instance_count: 'number',
        },
        customSortFunctions: {
          // Sorts by the name shown, which may be the user's title
          name: (a: ImagingStudy, b: ImagingStudy, order: string) =>
            (order === 'asc' ? 1 : -1) *
            getStudyTitle(a, t).localeCompare(getStudyTitle(b, t)),
        },
      },
      filterControls: {
        searchPlaceholder: 'searchPlaceholders.generic',
        showStatus: false,
        showType: true,
        showCategory: false,
        showDateRange: true,
        typePlaceholder: t('fields.modality', 'Modality'),
      },
    }),
    [t, studies]
  );
  const dataManagement = useDataManagement(
    studies,
    filterConfig
  ) as DataManagement;

  const {
    isOpen: showViewModal,
    viewingItem: viewingStudy,
    openModal: handleViewStudy,
    closeModal: handleCloseViewModal,
  } = useViewModalNavigation({
    items: studies,
    loading: listLoading,
  }) as ViewModalNavigation;

  const [editingStudy, setEditingStudy] = useState<ImagingStudy | null>(null);
  const [showImport, setShowImport] = useState(false);
  const [formData, setFormData] =
    useState<ImagingStudyFormData>(EMPTY_FORM_DATA);
  const editingRef = useRef<ImagingStudy | null>(null);

  useEffect(() => {
    editingRef.current = editingStudy;
  }, [editingStudy]);

  useEffect(() => {
    setEditingStudy(null);
  }, [currentPatient?.id]);

  const {
    procedures,
    encounters,
    loading: linksLoading,
    failed: linksFailed,
  } = useLinkTargets(
    currentPatient?.id,
    showViewModal || editingStudy !== null
  );

  const procedureOptions = useMemo(
    () => toDatedOptions(procedures, 'procedure_name', formatDate),
    [procedures, formatDate]
  );
  const encounterOptions = useMemo(
    () => toDatedOptions(encounters, 'reason', formatDate),
    [encounters, formatDate]
  );
  const practitionerOptions = useMemo<LinkOption[]>(
    () =>
      practitioners.map(practitioner => ({
        value: String(practitioner.id),
        label: practitioner.name,
      })),
    [practitioners]
  );

  const handleEditStudy = (study: ImagingStudy) => {
    setEditingStudy(study);
    setFormData({
      title: study.title ?? '',
      notes: study.notes ?? '',
      report_text: study.report_text ?? '',
      procedure_id: toFormId(study.procedure_id),
      encounter_id: toFormId(study.encounter_id),
      practitioner_id: toFormId(study.practitioner_id),
      tags: study.tags ?? [],
    });
    setFormError(null);
  };

  const handleCloseForm = () => setEditingStudy(null);

  const handleFieldChange = useCallback(
    <K extends keyof ImagingStudyFormData>(
      name: K,
      value: ImagingStudyFormData[K]
    ) => setFormData(prev => ({ ...prev, [name]: value })),
    []
  );

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    if (!editingStudy) return;
    const submitted = editingStudy;

    // Cleared fields are sent as null; the API leaves out-of-payload fields unchanged
    const success = await updateItem(submitted.id, {
      title: toText(formData.title),
      notes: toText(formData.notes),
      report_text: toText(formData.report_text),
      procedure_id: toId(formData.procedure_id),
      encounter_id: toId(formData.encounter_id),
      practitioner_id: toId(formData.practitioner_id),
      tags: formData.tags,
    });

    // The form may have been closed and another study opened while this saved
    if (editingRef.current !== submitted) {
      if (!success) setFormError(null);
      return;
    }
    if (success) {
      setEditingStudy(null);
    }
  };

  const { filters, updateFilter } = dataManagement;
  useEffect(() => {
    // A modality no study has any more has no option left to clear it from
    if (
      filters.type !== 'all' &&
      !studies.some(study => (study.modalities ?? []).includes(filters.type))
    ) {
      updateFilter('type', 'all');
    }
  }, [filters.type, studies, updateFilter]);

  const filteredStudies = dataManagement.data;
  const paginatedStudies = paginateData(filteredStudies) as ImagingStudy[];

  useEffect(() => {
    resetPage();
  }, [dataManagement.hasActiveFilters, resetPage]);
  useEffect(() => {
    clampPage(filteredStudies.length);
  }, [filteredStudies.length, clampPage]);

  const patientName = [currentPatient?.first_name, currentPatient?.last_name]
    .filter(Boolean)
    .join(' ');

  // A reload keeps the list on screen; the modals stay mounted either way so an import's summary survives
  return (
    <>
      {listLoading && studies.length === 0 ? (
        <MedicalPageLoading
          message={t('loading', 'Loading imaging studies...')}
          hint={t(
            'shared:labels.ifThisTakesTooLongPleaseRefreshThePage',
            'If this takes too long, please refresh the page'
          )}
        />
      ) : (
        <Container size="xl" py="sm">
          <PageHeader
            title={t('shared:categories.imaging_studies', 'Imaging Studies')}
            icon={<IconBodyScan size={24} />}
          />

          <Stack gap="sm" mt="md">
            <MedicalPageAlerts
              error={error}
              successMessage={successMessage}
              onClearError={clearError}
            />

            <MedicalPageActions
              primaryAction={{
                label: t('import.button', 'Import Files'),
                onClick: () => setShowImport(true),
                leftSection: <IconUpload size={16} />,
                size: 'sm',
                disabled: isViewOnly,
                tooltip: viewOnlyTooltip,
              }}
              viewMode={viewMode}
              onViewModeChange={setViewMode}
              viewToggleSize="sm"
              mb={0}
            />

            <MedicalPageFilters
              dataManagement={dataManagement}
              config={filterConfig}
            />

            {filteredStudies.length === 0 ? (
              <EmptyState
                icon={IconBodyScan}
                title={t('empty.title', 'No Imaging Studies Found')}
                hasActiveFilters={dataManagement.hasActiveFilters}
                filteredMessage={t(
                  'shared:emptyStates.adjustSearch',
                  'Try adjusting your search or filter criteria.'
                )}
                noDataMessage={t(
                  'empty.noData',
                  'Imaging studies appear here once you import DICOM files.'
                )}
              />
            ) : (
              <>
                {viewMode === 'cards' ? (
                  <AnimatedCardGrid
                    items={paginatedStudies}
                    columns={{ base: 12, sm: 6, lg: 4 }}
                    renderCard={study => (
                      <ImagingStudyCard
                        study={study}
                        onEdit={handleEditStudy}
                        onDelete={deleteItem}
                        onView={handleViewStudy}
                        disableActions={isViewOnly}
                        disableActionsTooltip={viewOnlyTooltip}
                      />
                    )}
                  />
                ) : (
                  <Paper shadow="sm" radius="md" withBorder>
                    <ResponsiveTable
                      persistKey="imaging-studies"
                      data={paginatedStudies}
                      pagination={false}
                      sortBy={dataManagement.sortBy}
                      sortDirection={dataManagement.sortOrder}
                      onSort={dataManagement.handleSortChange}
                      disableEdit={isViewOnly}
                      disableDelete={isViewOnly}
                      disableActionsTooltip={viewOnlyTooltip}
                      columns={[
                        {
                          header: t('fields.studyDate', 'Study Date'),
                          accessor: 'study_date',
                          priority: 'high',
                          width: 130,
                          render: (value: string | null) =>
                            value ? formatDate(value) : '',
                        },
                        {
                          header: t('shared:fields.name', 'Name'),
                          accessor: 'name',
                          priority: 'high',
                          width: 220,
                          render: (_value: unknown, row: ImagingStudy) =>
                            getStudyTitle(row, t),
                        },
                        {
                          header: t('fields.modality', 'Modality'),
                          accessor: 'modalities',
                          priority: 'medium',
                          width: 150,
                          render: (value: string[] | null) =>
                            getModalityLabels(value, t),
                        },
                        {
                          header: t('fields.bodyPart', 'Body Part'),
                          accessor: 'body_part',
                          priority: 'low',
                          width: 130,
                        },
                        {
                          header: t('fields.images', 'Images'),
                          accessor: 'instance_count',
                          priority: 'low',
                          width: 90,
                        },
                      ]}
                      patientData={currentPatient}
                      tableName={t(
                        'shared:categories.imaging_studies',
                        'Imaging Studies'
                      )}
                      onView={handleViewStudy}
                      onEdit={handleEditStudy}
                      onDelete={deleteItem}
                      dataType="medical"
                      responsive={responsive}
                    />
                  </Paper>
                )}
                <PaginationControls
                  page={page}
                  totalPages={totalPages(filteredStudies.length)}
                  pageSize={pageSize}
                  totalRecords={filteredStudies.length}
                  onPageChange={setPage}
                  onPageSizeChange={handlePageSizeChange}
                  pageSizeOptions={PAGE_SIZE_OPTIONS}
                />
              </>
            )}
          </Stack>
        </Container>
      )}

      <ImagingImportModal
        isOpen={showImport}
        onClose={() => setShowImport(false)}
        patientId={currentPatient?.id}
        patientName={patientName}
        studies={studies}
        onImported={refreshData}
      />

      <ImagingStudyFormWrapper
        isOpen={editingStudy !== null}
        onClose={handleCloseForm}
        study={editingStudy}
        formData={formData}
        onFieldChange={handleFieldChange}
        onSubmit={handleSubmit}
        procedureOptions={procedureOptions}
        encounterOptions={encounterOptions}
        practitioners={practitioners}
        linksLoading={linksLoading}
        linksFailed={linksFailed}
        formError={formError}
      />

      <ImagingStudyViewModal
        isOpen={showViewModal}
        onClose={handleCloseViewModal}
        study={viewingStudy}
        onEdit={handleEditStudy}
        procedureOptions={procedureOptions}
        encounterOptions={encounterOptions}
        practitionerOptions={practitionerOptions}
        linksLoading={linksLoading}
        disableEdit={isViewOnly}
        disableEditTooltip={viewOnlyTooltip}
      />
    </>
  );
};

export default ImagingStudies;
