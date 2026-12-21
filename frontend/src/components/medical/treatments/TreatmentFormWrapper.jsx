import { useState, useEffect } from 'react';
import {
  Modal,
  Tabs,
  Box,
  Stack,
  Group,
  Button,
  Grid,
  TextInput,
  Select,
  Text,
  Alert,
  SegmentedControl,
} from '@mantine/core';
import { DateInput } from '../../adapters/DateInput';
import {
  IconInfoCircle,
  IconCalendar,
  IconFileText,
  IconNotes,
  IconLink,
  IconPill,
  IconStethoscope,
  IconTestPipe,
  IconDeviceDesktop,
} from '@tabler/icons-react';
import { useTranslation } from 'react-i18next';
import { useDateFormat } from '../../../hooks/useDateFormat';
import { notifications } from '@mantine/notifications';
import FormLoadingOverlay from '../../shared/FormLoadingOverlay';
import SubmitButton from '../../shared/SubmitButton';
import { useFormHandlers } from '../../../hooks/useFormHandlers';
import {
  parseDateInput,
  formatDateInputChange,
} from '../../../utils/dateUtils';
import DocumentManagerWithProgress from '../../shared/DocumentManagerWithProgress';
import TagsField from '../../shared/TagsField';
import TreatmentRelationshipsManager from './TreatmentRelationshipsManager';
import TreatmentPlanSetup from './TreatmentPlanSetup';
import { apiService } from '../../../services/api';
import logger from '../../../services/logger';
import PractitionerSelectWithCreate from '../practitioners/PractitionerSelectWithCreate';
import { getRememberedEditTab } from '../../../utils/editTabHandoff';
import { listCountState } from '../../../utils/linkCountStore';
import { useTreatmentLinkCounts } from '../../../hooks/useTreatmentLinkCounts';
import RecordLinkPanels from '../../shared/RecordLinkPanels';
import { RECORD_OWNER_KINDS } from '../../../constants/injurySymptomLinks';
import { useTreatmentInjurySymptomTabs } from '../../../hooks/useTreatmentInjurySymptomTabs';
import { recordLinkSource } from '../../../constants/recordLinkSources';
import CollapsibleLinkTabs from '../../shared/CollapsibleLinkTabs';
import { useSubDialog } from '../../../contexts/SubDialogContext';
import NotesField from '../../shared/NotesField';
import FormErrorPopup from '../../shared/FormErrorPopup';
import RecordForm from '../../shared/RecordForm';

const EMPTY_PENDING_RELATIONSHIPS = {
  medications: [],
  encounters: [],
  labResults: [],
  equipment: [],
  injuries: [],
  symptoms: [],
};

const TreatmentFormWrapper = ({
  isOpen,
  onClose,
  title,
  editingTreatment = null,
  formData,
  onInputChange,
  onSubmit,
  conditionsOptions = [],
  conditionsLoading = false,
  practitionersOptions = [],
  isLoading = false,
  statusMessage,
  onDocumentManagerRef,
  onFileUploadComplete,
  formError = undefined,
  patientId = undefined,
  onPractitionerCreated = undefined,
}) => {
  const { t } = useTranslation(['common', 'shared']);
  const subDialog = useSubDialog();
  const { dateInputFormat, dateParser } = useDateFormat();

  // Tab state management
  const [activeTab, setActiveTab] = useState('basic');
  const [isSubmitting, setIsSubmitting] = useState(false);

  // Relationship counts for the tab labels (edit mode): loaded when the dialog opens, and
  // kept current by the relationship panels
  const savedCounts = useTreatmentLinkCounts(editingTreatment?.id, isOpen);

  // Track pending relationships for creation mode
  const [pendingRelationships, setPendingRelationships] = useState(
    EMPTY_PENDING_RELATIONSHIPS
  );

  // Injuries and symptoms are linked on their own tabs, not as part of the plan
  const injurySymptomTabs = useTreatmentInjurySymptomTabs(
    isOpen ? editingTreatment?.id : null,
    pendingRelationships
  );
  const pendingInjurySymptomCount = RECORD_OWNER_KINDS.treatments.reduce(
    (sum, kind) => sum + (pendingRelationships[kind]?.length || 0),
    0
  );

  const handleDocumentManagerRef = methods => {
    if (onDocumentManagerRef) {
      onDocumentManagerRef(methods);
    }
  };

  const handleDocumentError = error => {
    logger.error('document_manager_error', {
      message: `Document manager error in treatments ${editingTreatment ? 'edit' : 'create'}`,
      treatmentId: editingTreatment?.id,
      error: error,
      component: 'TreatmentFormWrapper',
    });
  };

  const handleDocumentUploadComplete = (
    success,
    completedCount,
    failedCount
  ) => {
    logger.info('treatments_upload_completed', {
      message: 'File upload completed in treatments form',
      treatmentId: editingTreatment?.id,
      success,
      completedCount,
      failedCount,
      component: 'TreatmentFormWrapper',
    });

    if (onFileUploadComplete) {
      onFileUploadComplete(success, completedCount, failedCount);
    }
  };

  // Form handlers
  const { handleTextInputChange } = useFormHandlers(onInputChange);

  // Reset state when modal opens/closes
  useEffect(() => {
    if (isOpen) {
      // A sub-dialog has no link tabs, so a remembered one would show a blank panel
      setActiveTab(
        subDialog ? 'basic' : getRememberedEditTab('treatments', 'basic')
      );
      setPendingRelationships(EMPTY_PENDING_RELATIONSHIPS);
    }
    if (!isOpen) {
      setIsSubmitting(false);
      setPendingRelationships(EMPTY_PENDING_RELATIONSHIPS);
    }
  }, [isOpen, subDialog]);

  // Calculate pending relationship count for badge
  const pendingCount =
    (pendingRelationships.medications?.length || 0) +
    (pendingRelationships.encounters?.length || 0) +
    (pendingRelationships.labResults?.length || 0) +
    (pendingRelationships.equipment?.length || 0);

  // Handle form submission with pending relationships
  const handleSubmit = async e => {
    e.preventDefault();
    setIsSubmitting(true);

    try {
      // First, create/update the treatment
      const result = await onSubmit(e);

      // If this is a new treatment and we have pending relationships, create them
      if (
        !editingTreatment &&
        result?.id &&
        pendingCount + pendingInjurySymptomCount > 0
      ) {
        const treatmentId = result.id;

        // Create all pending relationships in parallel, tracking failures
        const promises = [];
        let failedCount = 0;

        const trackFailure = label => err => {
          failedCount++;
          logger.error(`Failed to link ${label}`, { error: err.message });
        };

        // Handle medications - create each individually to preserve metadata
        const meds = pendingRelationships.medications || [];
        for (const med of meds) {
          const medData = typeof med === 'object' ? med : { id: med };
          promises.push(
            apiService
              .linkTreatmentMedication(treatmentId, {
                medication_id: parseInt(medData.id),
                specific_dosage: medData.specific_dosage || null,
                specific_frequency: medData.specific_frequency || null,
                specific_duration: medData.specific_duration || null,
                timing_instructions: medData.timing_instructions || null,
                relevance_note: medData.relevance_note || null,
                specific_prescriber_id: medData.specific_prescriber_id
                  ? parseInt(medData.specific_prescriber_id)
                  : null,
                specific_pharmacy_id: medData.specific_pharmacy_id
                  ? parseInt(medData.specific_pharmacy_id)
                  : null,
                specific_start_date: medData.specific_start_date || null,
                specific_end_date: medData.specific_end_date || null,
              })
              .catch(trackFailure('medication'))
          );
        }

        // Handle encounters - create each individually to preserve metadata
        const encs = pendingRelationships.encounters || [];
        for (const enc of encs) {
          const encData = typeof enc === 'object' ? enc : { id: enc };
          promises.push(
            apiService
              .linkTreatmentEncounter(treatmentId, {
                encounter_id: parseInt(encData.id),
                visit_label: encData.visit_label || null,
                visit_sequence: encData.visit_sequence
                  ? parseInt(encData.visit_sequence)
                  : null,
                relevance_note: encData.relevance_note || null,
              })
              .catch(trackFailure('encounter'))
          );
        }

        // Handle lab results - create each individually to preserve metadata
        const labs = pendingRelationships.labResults || [];
        for (const lab of labs) {
          const labData = typeof lab === 'object' ? lab : { id: lab };
          promises.push(
            apiService
              .linkTreatmentLabResult(treatmentId, {
                lab_result_id: parseInt(labData.id),
                purpose: labData.purpose || null,
                expected_frequency: labData.expected_frequency || null,
                relevance_note: labData.relevance_note || null,
              })
              .catch(trackFailure('lab result'))
          );
        }

        // Handle equipment - create each individually
        const equips = pendingRelationships.equipment || [];
        for (const equip of equips) {
          const equipData = typeof equip === 'object' ? equip : { id: equip };
          promises.push(
            apiService
              .linkTreatmentEquipment(treatmentId, {
                equipment_id: parseInt(equipData.id),
                usage_frequency: equipData.usage_frequency || null,
                specific_settings: equipData.specific_settings || null,
                relevance_note: equipData.relevance_note || null,
              })
              .catch(trackFailure('equipment'))
          );
        }

        for (const kind of RECORD_OWNER_KINDS.treatments) {
          const source = recordLinkSource(
            kind,
            'treatments',
            treatmentId,
            null
          );
          for (const link of pendingRelationships[kind] || []) {
            promises.push(
              source
                .createLinks([link.entityId], link.relevanceNote, null)
                .catch(trackFailure(kind))
            );
          }
        }

        // Wait for all relationships to be created
        await Promise.all(promises);

        if (failedCount > 0) {
          notifications.show({
            title: t(
              'treatments.form.linkingPartialFailure',
              'Some items could not be linked'
            ),
            message: t(
              'treatments.form.linkingPartialFailureMessage',
              `Treatment was created, but ${failedCount} item${failedCount !== 1 ? 's' : ''} failed to link. You can add them from the edit form.`
            ),
            color: 'yellow',
            autoClose: 8000,
          });
        }
      }

      setIsSubmitting(false);
    } catch (error) {
      logger.error('treatment_form_wrapper_error', {
        message: 'Error in TreatmentFormWrapper',
        treatmentId: editingTreatment?.id,
        error: error.message,
        component: 'TreatmentFormWrapper',
      });
      setIsSubmitting(false);
    }
  };

  if (!isOpen) return null;

  // Relationship tab values and their corresponding child activeSection values
  // Simple mode has the Visits, Lab Results and Equipment relationship tabs; Treatment
  // Plan mode also has Medications (Simple mode records the medication on the treatment)
  const RELATIONSHIP_TABS =
    formData.mode === 'advanced'
      ? ['medications', 'visits', 'labs', 'equipment']
      : ['visits', 'labs', 'equipment'];
  const TAB_TO_SECTION = {
    medications: 'medications',
    visits: 'encounters',
    labs: 'labs',
    equipment: 'equipment',
  };
  const TAB_TO_COUNT_KEY = {
    medications: 'medications',
    visits: 'encounters',
    labs: 'labResults',
    equipment: 'equipment',
  };

  // Count shown on a relationship tab: what is held for a new treatment, or what a saved
  // one is linked to (undefined until known, so the tab shows only its label)
  const getTabCountState = tabValue => {
    const countKey = TAB_TO_COUNT_KEY[tabValue];
    if (editingTreatment) {
      return savedCounts[countKey];
    }
    return listCountState(pendingRelationships[countKey] || []);
  };
  const getTabCount = tabValue => getTabCountState(tabValue).count;

  // A saved treatment's links are removed on their own tab, never by switching mode
  const getSavedSimpleModeBlock = () => {
    const { count, loading } = getTabCountState('medications');
    if (count > 0) {
      return t(
        'treatments.mode.simpleBlockedByMedications',
        'A saved treatment plan cannot switch to Simple mode while it has linked medications. Unlink them on the Medications tab first.'
      );
    }
    // An unknown count is safe for a saved Simple treatment: links added here are counted
    if (count !== undefined || editingTreatment.mode !== 'advanced') {
      return null;
    }
    return loading
      ? t(
          'treatments.mode.simpleBlockedWhileChecking',
          'Still checking whether this treatment plan has linked medications. Try again in a moment.'
        )
      : t(
          'treatments.mode.simpleBlockedUnchecked',
          "Couldn't check whether this treatment plan has linked medications, so it stays a treatment plan. Close and reopen it to try again."
        );
  };

  // Visits, Lab Results and Equipment are available in both Simple and Treatment Plan
  // modes; Medications only in Treatment Plan mode (and no link tabs in a sub-dialog).
  // Only the types that hold links are tabs; a "Link" menu offers the rest.
  const visitsItem = {
    key: 'visits',
    label: t('shared:tabs.visits'),
    icon: IconStethoscope,
    ...getTabCountState('visits'),
  };
  const labsItem = {
    key: 'labs',
    label: t('shared:categories.lab_results'),
    icon: IconTestPipe,
    ...getTabCountState('labs'),
  };
  const equipmentItem = {
    key: 'equipment',
    label: t('shared:categories.medical_equipment'),
    icon: IconDeviceDesktop,
    ...getTabCountState('equipment'),
  };
  const linkTabItems =
    formData.mode === 'advanced'
      ? [
          {
            key: 'medications',
            label: t('shared:categories.medications'),
            icon: IconPill,
            ...getTabCountState('medications'),
          },
          visitsItem,
          labsItem,
          equipmentItem,
          ...injurySymptomTabs,
        ]
      : [visitsItem, labsItem, equipmentItem, ...injurySymptomTabs];

  // Total badge count for Basic Info alert
  const totalBadgeCount = editingTreatment
    ? ['medications', 'encounters', 'labResults', 'equipment'].reduce(
        (sum, key) => sum + (savedCounts[key].count || 0),
        0
      )
    : pendingCount;

  return (
    <Modal
      opened={isOpen}
      onClose={onClose}
      title={title}
      size="xl"
      centered
      zIndex={subDialog?.zIndex ?? 2000}
      closeOnClickOutside={!isLoading}
      closeOnEscape={!isLoading}
      // The loading overlay covers the body, so it covers the whole form when scrolled
      styles={{ body: { position: 'relative' } }}
    >
      <FormLoadingOverlay
        visible={isSubmitting || isLoading}
        message={
          statusMessage?.title ||
          (isSubmitting &&
          pendingCount + pendingInjurySymptomCount > 0 &&
          !editingTreatment
            ? t(
                'treatments.form.creatingWithLinks',
                'Creating treatment and linking items...'
              )
            : t('treatments.form.savingTreatment', 'Saving treatment...'))
        }
        submessage={statusMessage?.message}
        type={statusMessage?.type || 'loading'}
      />

      {/* Mark mandatory fields `required`: RecordForm checks them on every tab */}
      <RecordForm onSubmit={handleSubmit}>
        {/* Why a save failed, in a popup over the form (dismissed with OK) */}
        <FormErrorPopup error={formError} />
        <Stack gap="lg">
          <Tabs value={activeTab} onChange={setActiveTab}>
            <Tabs.List>
              <Tabs.Tab
                value="basic"
                leftSection={<IconInfoCircle size={16} />}
              >
                {t('shared:tabs.basicInfo', 'Basic Info')}
              </Tabs.Tab>
              {formData.mode !== 'advanced' && (
                <Tabs.Tab
                  value="schedule"
                  leftSection={<IconCalendar size={16} />}
                >
                  {t(
                    'treatments.form.tabs.scheduleDosage',
                    'Schedule & Dosage'
                  )}
                </Tabs.Tab>
              )}
              {!subDialog && (
                <CollapsibleLinkTabs
                  items={linkTabItems}
                  activeTab={activeTab}
                  onSelectTab={setActiveTab}
                />
              )}
              <Tabs.Tab
                value="documents"
                leftSection={<IconFileText size={16} />}
              >
                {editingTreatment
                  ? t('shared:tabs.documents', 'Documents')
                  : t('shared:tabs.addFiles', 'Add Files')}
              </Tabs.Tab>
              <Tabs.Tab value="notes" leftSection={<IconNotes size={16} />}>
                {t('shared:tabs.notes', 'Notes')}
              </Tabs.Tab>
            </Tabs.List>

            {/* Basic Info Tab */}
            <Tabs.Panel value="basic">
              <Box mt="md">
                <Grid>
                  {/* A treatment created from another dialog is always Simple: the plan tabs
                      are not available there, so the toggle would only hide the schedule */}
                  {!subDialog && (
                    <Grid.Col span={12}>
                      <Stack gap={4}>
                        <Text size="sm" fw={500}>
                          {t('treatments.mode.label', 'Treatment Mode')}
                        </Text>
                        <SegmentedControl
                          value={formData.mode || 'simple'}
                          onChange={value => {
                            // Simple mode has no Medications tab to show linked medications
                            if (value === 'simple' && editingTreatment) {
                              const block = getSavedSimpleModeBlock();
                              if (block) {
                                notifications.show({
                                  message: block,
                                  color: 'yellow',
                                  autoClose: 8000,
                                });
                                return;
                              }
                            } else if (
                              value === 'simple' &&
                              getTabCount('medications') > 0
                            ) {
                              if (
                                !window.confirm(
                                  t(
                                    'treatments.mode.confirmSimpleDropsMedications',
                                    'Simple mode does not link medications. Switch to Simple and remove the medications you selected?'
                                  )
                                )
                              ) {
                                return;
                              }
                              setPendingRelationships(prev => ({
                                ...prev,
                                medications: [],
                              }));
                            }
                            onInputChange({ target: { name: 'mode', value } });
                            // Reset to basic tab when hiding current tab (Simple mode
                            // keeps every relationship tab except Medications)
                            if (
                              value === 'simple' &&
                              activeTab === 'medications'
                            ) {
                              setActiveTab('basic');
                            }
                            if (
                              value === 'advanced' &&
                              activeTab === 'schedule'
                            ) {
                              setActiveTab('basic');
                            }
                          }}
                          data={[
                            {
                              value: 'simple',
                              label: t('treatments.mode.simple', 'Simple'),
                            },
                            {
                              value: 'advanced',
                              label: t(
                                'shared:labels.treatmentPlan',
                                'Treatment Plan'
                              ),
                            },
                          ]}
                          size="sm"
                        />
                        <Text size="xs" c="dimmed">
                          {formData.mode === 'advanced'
                            ? t(
                                'treatments.mode.advancedDescription',
                                'Medication-centric plan with per-medication overrides'
                              )
                            : t(
                                'treatments.mode.simpleDescription',
                                'Basic tracking with schedule and dosage'
                              )}
                        </Text>
                      </Stack>
                    </Grid.Col>
                  )}
                  <Grid.Col span={{ base: 12, sm: 6 }}>
                    <TextInput
                      label={t('shared:fields.treatmentName', 'Treatment Name')}
                      value={formData.treatment_name || ''}
                      onChange={handleTextInputChange('treatment_name')}
                      placeholder={t(
                        'treatments.form.enterTreatmentName',
                        'Enter treatment name'
                      )}
                      required
                      description={t(
                        'treatments.form.treatmentNameDesc',
                        'Name of the treatment'
                      )}
                    />
                  </Grid.Col>
                  <Grid.Col span={{ base: 12, sm: 6 }}>
                    <Select
                      label={t(
                        'shared:fields.treatmentType',
                        'Treatment Category'
                      )}
                      value={formData.treatment_type || null}
                      data={(() => {
                        const predefinedOptions = [
                          {
                            value: 'medication_therapy',
                            label: 'Medication Therapy',
                          },
                          {
                            value: 'physical_therapy',
                            label: 'Physical Therapy',
                          },
                          {
                            value: 'surgery_procedure',
                            label: 'Surgery / Procedure',
                          },
                          {
                            value: 'lifestyle_dietary',
                            label: 'Lifestyle / Dietary',
                          },
                          {
                            value: 'monitoring',
                            label: 'Monitoring / Observation',
                          },
                          {
                            value: 'mental_health',
                            label: 'Mental Health / Counseling',
                          },
                          { value: 'rehabilitation', label: 'Rehabilitation' },
                          {
                            value: 'alternative',
                            label: 'Alternative / Complementary',
                          },
                          {
                            value: 'combination',
                            label: 'Combination Therapy',
                          },
                          { value: 'other', label: 'Other' },
                        ];
                        // If current value is custom (not in predefined list), add it
                        const currentValue = formData.treatment_type;
                        if (
                          currentValue &&
                          !predefinedOptions.find(o => o.value === currentValue)
                        ) {
                          return [
                            { value: currentValue, label: currentValue },
                            ...predefinedOptions,
                          ];
                        }
                        return predefinedOptions;
                      })()}
                      onChange={value => {
                        onInputChange({
                          target: {
                            name: 'treatment_type',
                            value: value || '',
                          },
                        });
                      }}
                      placeholder={t(
                        'treatments.form.treatmentTypePlaceholder',
                        'Select or type category'
                      )}
                      description={t(
                        'treatments.form.treatmentTypeDesc',
                        'Select a category or type your own'
                      )}
                      clearable
                      searchable
                      creatable
                      getCreateLabel={query => `+ Use "${query}"`}
                      onCreate={query => {
                        onInputChange({
                          target: { name: 'treatment_type', value: query },
                        });
                        return { value: query, label: query };
                      }}
                      comboboxProps={{ withinPortal: true, zIndex: 3000 }}
                    />
                  </Grid.Col>
                  <Grid.Col span={{ base: 12, sm: 6 }}>
                    <Select
                      label={t('shared:fields.status', 'Status')}
                      value={formData.status || null}
                      data={[
                        {
                          value: 'planned',
                          label: t('treatments.form.statusPlanned', 'Planned'),
                        },
                        {
                          value: 'active',
                          label: t('shared:labels.active', 'Active'),
                        },
                        {
                          value: 'on_hold',
                          label: t('treatments.form.statusOnHold', 'On-Hold'),
                        },
                        {
                          value: 'completed',
                          label: t('shared:fields.completed', 'Completed'),
                        },
                        {
                          value: 'cancelled',
                          label: t('shared:fields.cancelled', 'Cancelled'),
                        },
                      ]}
                      onChange={value => {
                        onInputChange({
                          target: { name: 'status', value: value || '' },
                        });
                      }}
                      placeholder={t(
                        'shared:fields.selectStatus',
                        'Select status'
                      )}
                      description={t(
                        'treatments.form.statusDesc',
                        'Current treatment status'
                      )}
                      clearable
                      comboboxProps={{ withinPortal: true, zIndex: 3000 }}
                    />
                  </Grid.Col>
                  <Grid.Col span={{ base: 12, sm: 6 }}>
                    <Select
                      label={t(
                        'shared:labels.relatedCondition',
                        'Related Condition'
                      )}
                      value={formData.condition_id || null}
                      data={conditionsOptions.map(condition => ({
                        value: condition.id.toString(),
                        label: `${condition.diagnosis}${condition.severity ? ` (${condition.severity})` : ''}`,
                      }))}
                      onChange={value => {
                        onInputChange({
                          target: { name: 'condition_id', value: value || '' },
                        });
                      }}
                      placeholder={t(
                        'treatments.form.selectCondition',
                        'Select condition'
                      )}
                      description={t(
                        'treatments.form.relatedConditionDesc',
                        'Link this treatment to a condition'
                      )}
                      searchable
                      clearable
                      comboboxProps={{ withinPortal: true, zIndex: 3000 }}
                      disabled={conditionsLoading}
                    />
                  </Grid.Col>
                  <Grid.Col span={{ base: 12, sm: 6 }}>
                    <PractitionerSelectWithCreate
                      value={
                        formData.practitioner_id
                          ? String(formData.practitioner_id)
                          : null
                      }
                      onChange={value =>
                        onInputChange({
                          target: {
                            name: 'practitioner_id',
                            value: value || '',
                          },
                        })
                      }
                      practitioners={practitionersOptions}
                      onPractitionerCreated={onPractitionerCreated}
                      label={t('shared:fields.practitioner', 'Practitioner')}
                      placeholder={t(
                        'shared:fields.selectPractitioner',
                        'Select practitioner'
                      )}
                      description={t(
                        'treatments.form.practitionerDesc',
                        'Healthcare provider administering treatment'
                      )}
                    />
                  </Grid.Col>
                  <Grid.Col span={{ base: 12, sm: 6 }}>
                    <DateInput
                      label={t('shared:labels.startDate', 'Start Date')}
                      value={parseDateInput(formData.start_date)}
                      onChange={date => {
                        const formattedDate = formatDateInputChange(date);
                        onInputChange({
                          target: { name: 'start_date', value: formattedDate },
                        });
                      }}
                      placeholder={dateInputFormat}
                      valueFormat={dateInputFormat}
                      dateParser={dateParser}
                      description={t(
                        'treatments.form.startDateDesc',
                        'When treatment is planned to begin or began'
                      )}
                      clearable
                      firstDayOfWeek={0}
                      popoverProps={{ withinPortal: true, zIndex: 3000 }}
                    />
                  </Grid.Col>
                  <Grid.Col span={{ base: 12, sm: 6 }}>
                    <DateInput
                      label={t('shared:labels.endDate', 'End Date')}
                      value={parseDateInput(formData.end_date)}
                      onChange={date => {
                        const formattedDate = formatDateInputChange(date);
                        onInputChange({
                          target: { name: 'end_date', value: formattedDate },
                        });
                      }}
                      placeholder={dateInputFormat}
                      valueFormat={dateInputFormat}
                      dateParser={dateParser}
                      description={t(
                        'treatments.form.endDateDesc',
                        'When treatment ends (if applicable)'
                      )}
                      clearable
                      firstDayOfWeek={0}
                      minDate={parseDateInput(formData.start_date) || undefined}
                      popoverProps={{ withinPortal: true, zIndex: 3000 }}
                    />
                  </Grid.Col>
                  {/* Inpatient or outpatient: the API's treatment_category, which is not the
                      Treatment Type above */}
                  <Grid.Col span={{ base: 12, sm: 6 }}>
                    <TextInput
                      label={t('shared:fields.careSetting', 'Care Setting')}
                      value={formData.treatment_category || ''}
                      onChange={handleTextInputChange('treatment_category')}
                      maxLength={200}
                      placeholder={t(
                        'treatments.form.careSettingPlaceholder',
                        'e.g., Inpatient, Outpatient'
                      )}
                      description={t(
                        'treatments.form.careSettingDesc',
                        'Type of care, such as inpatient or outpatient'
                      )}
                    />
                  </Grid.Col>
                  <Grid.Col span={{ base: 12, sm: 6 }}>
                    <TextInput
                      label={t('shared:labels.location', 'Location')}
                      value={formData.location || ''}
                      onChange={handleTextInputChange('location')}
                      maxLength={200}
                      description={t(
                        'treatments.form.locationDesc',
                        'Where the treatment is given'
                      )}
                    />
                  </Grid.Col>
                  <Grid.Col span={{ base: 12, sm: 6 }}>
                    <TextInput
                      label={t(
                        'shared:fields.expectedOutcome',
                        'Expected Outcome'
                      )}
                      value={formData.outcome || ''}
                      onChange={handleTextInputChange('outcome')}
                      maxLength={200}
                      description={t(
                        'treatments.form.expectedOutcomeDesc',
                        'What the treatment is expected to achieve'
                      )}
                    />
                  </Grid.Col>
                  <Grid.Col span={12}>
                    <NotesField
                      name="description"
                      label={t('shared:labels.description', 'Description')}
                      value={formData.description || ''}
                      onChange={handleTextInputChange('description')}
                      placeholder={t(
                        'treatments.form.descriptionPlaceholder',
                        'Describe the treatment'
                      )}
                      description={t(
                        'treatments.form.descriptionDesc',
                        'Brief description of the treatment'
                      )}
                    />
                  </Grid.Col>
                  <Grid.Col span={12}>
                    <TagsField
                      value={formData.tags || []}
                      onChange={tags => {
                        onInputChange({
                          target: { name: 'tags', value: tags },
                        });
                      }}
                      description={t(
                        'treatments.form.tagsDesc',
                        'Add tags to categorize and organize treatments'
                      )}
                      placeholder={t('shared:fields.addTags', 'Add tags...')}
                    />
                  </Grid.Col>
                </Grid>

                {/* Show relationship indicator if relationships exist (edit mode) or pending (create mode) - only in advanced mode */}
                {formData.mode === 'advanced' && totalBadgeCount > 0 && (
                  <Alert
                    variant="light"
                    color="blue"
                    icon={<IconLink size={16} />}
                    mt="md"
                  >
                    <Group justify="space-between">
                      <Text size="sm">
                        {editingTreatment
                          ? `This treatment has ${totalBadgeCount} linked item${totalBadgeCount !== 1 ? 's' : ''} in the Treatment Plan`
                          : `${totalBadgeCount} item${totalBadgeCount !== 1 ? 's' : ''} selected to link when treatment is created`}
                      </Text>
                      <Button
                        variant="subtle"
                        size="xs"
                        onClick={() => setActiveTab('medications')}
                      >
                        {editingTreatment ? 'View' : 'Edit'}
                      </Button>
                    </Group>
                  </Alert>
                )}
              </Box>
            </Tabs.Panel>

            {/* Schedule & Dosage Tab (simple mode only) */}
            {formData.mode !== 'advanced' && (
              <Tabs.Panel value="schedule">
                <Box mt="md">
                  <Grid>
                    <Grid.Col span={{ base: 12, sm: 6 }}>
                      <TextInput
                        label={t(
                          'treatments.form.dosageAmount',
                          'Dosage/Amount'
                        )}
                        value={formData.dosage || ''}
                        onChange={handleTextInputChange('dosage')}
                        placeholder={t(
                          'treatments.form.dosagePlaceholder',
                          'e.g., 10mg, 1 session'
                        )}
                        description={t(
                          'treatments.form.dosageDesc',
                          'Amount or dosage per treatment'
                        )}
                      />
                    </Grid.Col>
                    <Grid.Col span={{ base: 12, sm: 6 }}>
                      <TextInput
                        label={t('shared:fields.frequency', 'Frequency')}
                        value={formData.frequency || ''}
                        onChange={handleTextInputChange('frequency')}
                        placeholder={t(
                          'treatments.form.frequencyPlaceholder',
                          'e.g., Daily, Twice weekly'
                        )}
                        description={t(
                          'treatments.form.frequencyDesc',
                          'How often treatment is administered'
                        )}
                      />
                    </Grid.Col>
                  </Grid>
                </Box>
              </Tabs.Panel>
            )}

            {/* Injuries and Symptoms Tabs (not offered in a sub-dialog: nesting stays one level deep) */}
            {!subDialog && (
              <RecordLinkPanels
                parentForm={formData}
                kinds={RECORD_OWNER_KINDS.treatments}
                recordPath="treatments"
                record="treatment"
                recordId={editingTreatment?.id}
                activeTab={activeTab}
                patientId={patientId}
                pendingLinks={pendingRelationships}
                onPendingChange={(kind, next) =>
                  setPendingRelationships(prev => ({ ...prev, [kind]: next }))
                }
              />
            )}

            {/* Documents Tab */}
            <Tabs.Panel value="documents">
              <Box mt="md">
                <DocumentManagerWithProgress
                  entityType="treatment"
                  entityId={editingTreatment?.id || null}
                  mode={editingTreatment ? 'edit' : 'create'}
                  onUploadPendingFiles={handleDocumentManagerRef}
                  showProgressModal={true}
                  onUploadComplete={handleDocumentUploadComplete}
                  onError={handleDocumentError}
                />
              </Box>
            </Tabs.Panel>

            {/* Notes Tab */}
            <Tabs.Panel value="notes">
              <Box mt="md">
                <NotesField
                  name="notes"
                  label={t('treatments.form.treatmentNotes', 'Treatment Notes')}
                  value={formData.notes || ''}
                  onChange={handleTextInputChange('notes')}
                  placeholder={t(
                    'treatments.form.notesPlaceholder',
                    'Enter treatment notes, observations, or additional details'
                  )}
                  description={t(
                    'treatments.form.notesDesc',
                    'Additional information about this treatment'
                  )}
                />
              </Box>
            </Tabs.Panel>
          </Tabs>

          {/* Relationship content - rendered outside Tabs to preserve state across tab switches.
              Simple mode has no Medications tab, so there it mounts only while one of its
              relationship tabs is active. */}
          {!subDialog &&
            (formData.mode === 'advanced' ||
              RELATIONSHIP_TABS.includes(activeTab)) && (
              <Box
                mt="md"
                style={{
                  display: RELATIONSHIP_TABS.includes(activeTab)
                    ? 'block'
                    : 'none',
                }}
              >
                {editingTreatment ? (
                  <TreatmentRelationshipsManager
                    activeSection={TAB_TO_SECTION[activeTab] || 'medications'}
                    treatmentId={editingTreatment.id}
                    patientId={editingTreatment.patient_id}
                    treatmentForm={formData}
                    isViewMode={false}
                  />
                ) : (
                  <TreatmentPlanSetup
                    activeSection={TAB_TO_SECTION[activeTab] || 'medications'}
                    pendingRelationships={pendingRelationships}
                    patientId={patientId}
                    treatmentForm={formData}
                    onRelationshipsChange={setPendingRelationships}
                  />
                )}
              </Box>
            )}

          {/* Form Actions */}
          <Group justify="flex-end" gap="sm">
            <Button
              variant="default"
              onClick={onClose}
              disabled={isLoading || isSubmitting}
            >
              {t('shared:fields.cancel', 'Cancel')}
            </Button>
            <SubmitButton
              loading={isLoading || isSubmitting}
              disabled={!formData.treatment_name?.trim()}
            >
              {editingTreatment
                ? t('treatments.form.updateTreatment', 'Update Treatment')
                : t('treatments.form.createTreatment', 'Create Treatment')}
            </SubmitButton>
          </Group>
        </Stack>
      </RecordForm>
    </Modal>
  );
};

export default TreatmentFormWrapper;
