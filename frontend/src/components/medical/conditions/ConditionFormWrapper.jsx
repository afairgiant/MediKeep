import { useState, useEffect } from 'react';
import PropTypes from 'prop-types';
import { useTranslation } from 'react-i18next';
import { useDateFormat } from '../../../hooks/useDateFormat';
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
} from '@mantine/core';
import { DateInput } from '../../adapters/DateInput';
import {
  IconInfoCircle,
  IconStethoscope,
  IconFileText,
  IconNotes,
} from '@tabler/icons-react';
import FormLoadingOverlay from '../../shared/FormLoadingOverlay';
import SubmitButton from '../../shared/SubmitButton';
import { useFormHandlers } from '../../../hooks/useFormHandlers';
import { parseDateInput, getTodayEndOfDay } from '../../../utils/dateUtils';
import DocumentManagerWithProgress from '../../shared/DocumentManagerWithProgress';
import TagsField from '../../shared/TagsField';
import RecordLinkCard from '../../shared/RecordLinkCard';
import RecordLinkPanels from '../../shared/RecordLinkPanels';
import { RECORD_OWNER_KINDS } from '../../../constants/injurySymptomLinks';
import {
  PENDING_LINK_FIELDS,
  pendingByKind,
} from '../../../utils/pendingRecordLinks';
import RecordLinkTabButtons from '../../shared/RecordLinkTabButtons';
import logger from '../../../services/logger';
import PractitionerSelectWithCreate from '../practitioners/PractitionerSelectWithCreate';
import RecordVisitsTab from '../../shared/RecordVisitsTab';
import { getRememberedEditTab } from '../../../utils/editTabHandoff';
import { useSubDialog } from '../../../contexts/SubDialogContext';
import { useLinkPanelDescription } from '../../../hooks/useLinkPanelDescription';
import NotesField from '../../shared/NotesField';
import FormErrorPopup from '../../shared/FormErrorPopup';
import RecordForm from '../../shared/RecordForm';

const ConditionFormWrapper = ({
  formError,
  patientId,
  isOpen,
  onClose,
  title,
  formData,
  onInputChange,
  onSubmit,
  editingCondition = null,
  practitioners = [],
  isLoading = false,
  statusMessage,
  onDocumentManagerRef,
  onFileUploadComplete,
  navigate,
  onPractitionerCreated = undefined,
}) => {
  const { t } = useTranslation(['common', 'shared']);
  const linkPanelDescription = useLinkPanelDescription();
  // Set when this dialog was opened from inside another one (inline create)
  const subDialog = useSubDialog();
  const { dateInputFormat, dateParser } = useDateFormat();

  // Tab state management
  const [activeTab, setActiveTab] = useState('basic');
  const [isSubmitting, setIsSubmitting] = useState(false);

  // Use the standardized form handlers hook
  const { handleTextInputChange, handleSelectChange, handleDateChange } =
    useFormHandlers(onInputChange);

  // Get today's date for date picker constraints
  const today = getTodayEndOfDay();

  const handleDocumentManagerRef = methods => {
    if (onDocumentManagerRef) {
      onDocumentManagerRef(methods);
    }
  };

  const handleDocumentError = error => {
    logger.error('document_manager_error', {
      message: `Document manager error in conditions ${editingCondition ? 'edit' : 'create'}`,
      conditionId: editingCondition?.id,
      error: error,
      component: 'ConditionFormWrapper',
    });
  };

  const handleDocumentUploadComplete = (
    success,
    completedCount,
    failedCount
  ) => {
    logger.info('conditions_upload_completed', {
      message: 'File upload completed in conditions form',
      conditionId: editingCondition?.id,
      success,
      completedCount,
      failedCount,
      component: 'ConditionFormWrapper',
    });

    if (onFileUploadComplete) {
      onFileUploadComplete(success, completedCount, failedCount);
    }
  };

  // Reset state when modal opens/closes
  useEffect(() => {
    if (isOpen) {
      setActiveTab(
        subDialog ? 'basic' : getRememberedEditTab('conditions', 'basic')
      );
    } else {
      setIsSubmitting(false);
    }
  }, [isOpen, subDialog]);

  // Handle form submission
  const handleSubmit = async e => {
    e.preventDefault();
    setIsSubmitting(true);

    try {
      await onSubmit(e);
    } finally {
      setIsSubmitting(false);
    }
  };

  if (!isOpen) return null;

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
          t('conditions.form.saving', 'Saving condition...')
        }
        submessage={statusMessage?.message}
        type={statusMessage?.type || 'loading'}
      />

      {/* Mark mandatory fields `required`: RecordForm checks them on every tab */}
      <RecordForm onSubmit={handleSubmit}>
        {/* Why a save failed, in a popup over the form (dismissed with OK) */}
        <FormErrorPopup error={formError} />
        <Stack gap="lg">
          {/* Tabbed Content */}
          <Tabs value={activeTab} onChange={setActiveTab}>
            <Tabs.List>
              <Tabs.Tab
                value="basic"
                leftSection={<IconInfoCircle size={16} />}
              >
                {t('shared:labels.basicInformation', 'Basic Info')}
              </Tabs.Tab>
              <Tabs.Tab
                value="clinical"
                leftSection={<IconStethoscope size={16} />}
              >
                {t('shared:tabs.clinicalDetails', 'Clinical Details')}
              </Tabs.Tab>
              {!subDialog && (
                <RecordLinkTabButtons
                  recordPath="conditions"
                  recordId={editingCondition?.id}
                  pendingLinks={{
                    visits: formData.pending_visit_links,
                    labResults: formData.pending_lab_result_links,
                    imagingStudies: formData.pending_imaging_study_links,
                    medications: formData.pending_medication_links,
                    ...pendingByKind(formData, RECORD_OWNER_KINDS.conditions),
                  }}
                  activeTab={activeTab}
                  onSelectTab={setActiveTab}
                />
              )}
              <Tabs.Tab
                value="documents"
                leftSection={<IconFileText size={16} />}
              >
                {editingCondition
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
                  <Grid.Col span={{ base: 12, sm: 6 }}>
                    <TextInput
                      label={t('shared:labels.diagnosis', 'Diagnosis')}
                      value={formData.diagnosis || ''}
                      onChange={handleTextInputChange('diagnosis')}
                      placeholder={t(
                        'conditions.form.placeholders.diagnosis',
                        'Enter diagnosis'
                      )}
                      required
                      description={t(
                        'conditions.form.descriptions.diagnosis',
                        'Primary diagnosis or condition'
                      )}
                    />
                  </Grid.Col>
                  <Grid.Col span={{ base: 12, sm: 6 }}>
                    <TextInput
                      label={t('shared:fields.conditionName', 'Condition Name')}
                      value={formData.condition_name || ''}
                      onChange={handleTextInputChange('condition_name')}
                      placeholder={t(
                        'conditions.form.placeholders.conditionName',
                        'Enter condition name'
                      )}
                      description={t(
                        'conditions.form.descriptions.conditionName',
                        'Optional alternative name'
                      )}
                    />
                  </Grid.Col>
                  <Grid.Col span={{ base: 12, sm: 6 }}>
                    <Select
                      label={t('shared:fields.severity', 'Severity')}
                      value={formData.severity || null}
                      data={[
                        {
                          value: 'none',
                          label: t(
                            'conditions.form.severity.none',
                            'None - No discomfort'
                          ),
                        },
                        {
                          value: 'mild',
                          label: t('conditions.form.severity.mild', 'Mild'),
                        },
                        {
                          value: 'moderate',
                          label: t(
                            'conditions.form.severity.moderate',
                            'Moderate'
                          ),
                        },
                        {
                          value: 'severe',
                          label: t('conditions.form.severity.severe', 'Severe'),
                        },
                        {
                          value: 'life-threatening',
                          label: t(
                            'conditions.form.severity.lifeThreatening',
                            'Life-threatening'
                          ),
                        },
                      ]}
                      onChange={handleSelectChange('severity')}
                      placeholder={t(
                        'conditions.form.placeholders.severity',
                        'Select severity'
                      )}
                      clearable
                      comboboxProps={{ withinPortal: true, zIndex: 3000 }}
                    />
                  </Grid.Col>
                  <Grid.Col span={{ base: 12, sm: 6 }}>
                    <Select
                      label={t('shared:fields.status', 'Status')}
                      value={formData.status || null}
                      data={[
                        {
                          value: 'active',
                          label: t('shared:labels.active', 'Active'),
                        },
                        {
                          value: 'inactive',
                          label: t('shared:labels.inactive', 'Inactive'),
                        },
                        {
                          value: 'resolved',
                          label: t('shared:labels.resolved', 'Resolved'),
                        },
                        {
                          value: 'chronic',
                          label: t('conditions.form.status.chronic', 'Chronic'),
                        },
                      ]}
                      onChange={handleSelectChange('status')}
                      placeholder={t(
                        'shared:fields.selectStatus',
                        'Select status'
                      )}
                      clearable
                      comboboxProps={{ withinPortal: true, zIndex: 3000 }}
                    />
                  </Grid.Col>
                  <Grid.Col span={{ base: 12, sm: 6 }}>
                    <DateInput
                      label={t('shared:fields.onsetDate', 'Onset Date')}
                      value={parseDateInput(formData.onset_date)}
                      onChange={handleDateChange('onset_date')}
                      placeholder={dateInputFormat}
                      valueFormat={dateInputFormat}
                      dateParser={dateParser}
                      description={t(
                        'conditions.form.descriptions.onsetDate',
                        'When the condition started'
                      )}
                      clearable
                      firstDayOfWeek={0}
                      maxDate={today}
                      popoverProps={{ withinPortal: true, zIndex: 3000 }}
                    />
                  </Grid.Col>
                  <Grid.Col span={{ base: 12, sm: 6 }}>
                    <DateInput
                      label={t('shared:labels.endDate', 'End Date')}
                      value={parseDateInput(formData.end_date)}
                      onChange={handleDateChange('end_date')}
                      placeholder={dateInputFormat}
                      valueFormat={dateInputFormat}
                      dateParser={dateParser}
                      description={t(
                        'conditions.form.descriptions.endDate',
                        'When the condition ended (if applicable)'
                      )}
                      clearable
                      firstDayOfWeek={0}
                      minDate={parseDateInput(formData.onset_date) || undefined}
                      maxDate={today}
                      popoverProps={{ withinPortal: true, zIndex: 3000 }}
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
                      practitioners={practitioners}
                      label={t('shared:fields.practitioner', 'Practitioner')}
                      placeholder={t(
                        'shared:fields.selectPractitioner',
                        'Select practitioner'
                      )}
                      description={t(
                        'conditions.form.descriptions.practitioner',
                        'Associated healthcare provider'
                      )}
                      onPractitionerCreated={onPractitionerCreated}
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
                        'conditions.form.descriptions.tags',
                        'Add tags to categorize and organize conditions'
                      )}
                      placeholder={t('shared:fields.addTags', 'Add tags...')}
                    />
                  </Grid.Col>
                </Grid>
              </Box>
            </Tabs.Panel>

            {/* Clinical Details Tab */}
            <Tabs.Panel value="clinical">
              <Box mt="md">
                <Grid>
                  <Grid.Col span={{ base: 12, sm: 6 }}>
                    <TextInput
                      label={t('shared:fields.icd10Code', 'ICD-10 Code')}
                      value={formData.icd10_code || ''}
                      onChange={handleTextInputChange('icd10_code')}
                      placeholder={t(
                        'conditions.form.placeholders.icd10Code',
                        'e.g., E11.9'
                      )}
                      description={t(
                        'conditions.form.descriptions.icd10Code',
                        'International Classification of Diseases code'
                      )}
                    />
                  </Grid.Col>
                  <Grid.Col span={{ base: 12, sm: 6 }}>
                    <TextInput
                      label={t('shared:fields.snomedCode', 'SNOMED Code')}
                      value={formData.snomed_code || ''}
                      onChange={handleTextInputChange('snomed_code')}
                      placeholder={t(
                        'conditions.form.placeholders.snomedCode',
                        'e.g., 44054006'
                      )}
                      description={t(
                        'conditions.form.descriptions.snomedCode',
                        'SNOMED CT code'
                      )}
                    />
                  </Grid.Col>
                  <Grid.Col span={12}>
                    <TextInput
                      label={t(
                        'shared:fields.codeDescription',
                        'Code Description'
                      )}
                      value={formData.code_description || ''}
                      onChange={handleTextInputChange('code_description')}
                      placeholder={t(
                        'conditions.form.placeholders.codeDescription',
                        'Description of the medical code'
                      )}
                      description={t(
                        'conditions.form.descriptions.codeDescription',
                        'Human-readable description of the medical codes'
                      )}
                    />
                  </Grid.Col>
                </Grid>
              </Box>
            </Tabs.Panel>

            {/* Medications Tab (not offered in a sub-dialog: nesting stays one level deep) */}
            {!subDialog && (
              <Tabs.Panel value="medications">
                <Box mt="md">
                  {activeTab === 'medications' && (
                    <RecordLinkCard
                      kind="medications"
                      parentForm={formData}
                      recordPath="conditions"
                      recordId={editingCondition?.id}
                      description={linkPanelDescription(
                        'medications',
                        'condition'
                      )}
                      patientId={patientId}
                      pendingLinks={formData.pending_medication_links}
                      onPendingChange={next =>
                        onInputChange({
                          target: {
                            name: 'pending_medication_links',
                            value: next,
                          },
                        })
                      }
                      navigate={navigate}
                    />
                  )}
                </Box>
              </Tabs.Panel>
            )}

            {/* Lab Results Tab */}
            {!subDialog && (
              <Tabs.Panel value="labResults">
                <Box mt="md">
                  {activeTab === 'labResults' && (
                    <RecordLinkCard
                      kind="labResults"
                      parentForm={formData}
                      recordPath="conditions"
                      recordId={editingCondition?.id}
                      description={linkPanelDescription(
                        'labResults',
                        'condition'
                      )}
                      patientId={patientId}
                      pendingLinks={formData.pending_lab_result_links}
                      onPendingChange={next =>
                        onInputChange({
                          target: {
                            name: 'pending_lab_result_links',
                            value: next,
                          },
                        })
                      }
                      navigate={navigate}
                    />
                  )}
                </Box>
              </Tabs.Panel>
            )}

            {/* Visits Tab */}
            {!subDialog && (
              <Tabs.Panel value="visits">
                <Box mt="md">
                  {activeTab === 'visits' && (
                    <RecordVisitsTab
                      recordType="conditions"
                      parentForm={formData}
                      recordId={editingCondition?.id}
                      description={linkPanelDescription('visits', 'condition')}
                      patientId={patientId}
                      pendingLinks={formData.pending_visit_links}
                      onPendingChange={next =>
                        onInputChange({
                          target: { name: 'pending_visit_links', value: next },
                        })
                      }
                      navigate={navigate}
                    />
                  )}
                </Box>
              </Tabs.Panel>
            )}

            {/* Imaging Studies Tab (not offered in a sub-dialog: nesting stays one level deep) */}
            {!subDialog && (
              <Tabs.Panel value="imagingStudies">
                <Box mt="md">
                  {activeTab === 'imagingStudies' && (
                    <RecordLinkCard
                      kind="imagingStudies"
                      recordPath="conditions"
                      recordId={editingCondition?.id}
                      description={linkPanelDescription(
                        'imagingStudies',
                        'condition'
                      )}
                      patientId={patientId}
                      pendingLinks={formData.pending_imaging_study_links}
                      onPendingChange={next =>
                        onInputChange({
                          target: {
                            name: 'pending_imaging_study_links',
                            value: next,
                          },
                        })
                      }
                      navigate={navigate}
                    />
                  )}
                </Box>
              </Tabs.Panel>
            )}

            {/* Injuries and Symptoms Tabs (not offered in a sub-dialog: nesting stays one level deep) */}
            {!subDialog && (
              <RecordLinkPanels
                parentForm={formData}
                kinds={RECORD_OWNER_KINDS.conditions}
                recordPath="conditions"
                record="condition"
                recordId={editingCondition?.id}
                activeTab={activeTab}
                patientId={patientId}
                pendingLinks={pendingByKind(
                  formData,
                  RECORD_OWNER_KINDS.conditions
                )}
                onPendingChange={(kind, next) =>
                  onInputChange({
                    target: { name: PENDING_LINK_FIELDS[kind], value: next },
                  })
                }
                navigate={navigate}
              />
            )}

            {/* Notes Tab */}
            <Tabs.Panel value="notes">
              <Box mt="md">
                <NotesField
                  name="notes"
                  label={t('shared:labels.clinicalNotes', 'Clinical Notes')}
                  value={formData.notes || ''}
                  onChange={handleTextInputChange('notes')}
                  placeholder={t(
                    'conditions.form.placeholders.notes',
                    'Enter clinical notes, observations, or additional details'
                  )}
                  description={t(
                    'conditions.form.descriptions.notes',
                    'Additional information about this condition'
                  )}
                />
              </Box>
            </Tabs.Panel>

            {/* Documents Tab */}
            <Tabs.Panel value="documents">
              <Box mt="md">
                <DocumentManagerWithProgress
                  entityType="condition"
                  entityId={editingCondition?.id || null}
                  mode={editingCondition ? 'edit' : 'create'}
                  onUploadPendingFiles={handleDocumentManagerRef}
                  showProgressModal={true}
                  onUploadComplete={handleDocumentUploadComplete}
                  onError={handleDocumentError}
                />
              </Box>
            </Tabs.Panel>
          </Tabs>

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
              disabled={!formData.diagnosis?.trim()}
            >
              {editingCondition
                ? t('conditions.form.updateCondition', 'Update Condition')
                : t('conditions.form.createCondition', 'Create Condition')}
            </SubmitButton>
          </Group>
        </Stack>
      </RecordForm>
    </Modal>
  );
};

ConditionFormWrapper.propTypes = {
  formError: PropTypes.string,
  patientId: PropTypes.number,
};

export default ConditionFormWrapper;
