import { useState, useEffect } from 'react';
import PropTypes from 'prop-types';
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
  NumberInput,
} from '@mantine/core';
import { DateInput } from '../../adapters/DateInput';
import {
  IconInfoCircle,
  IconStethoscope,
  IconFileText,
  IconNotes,
} from '@tabler/icons-react';
import { useTranslation } from 'react-i18next';
import { useLinkPanelDescription } from '../../../hooks/useLinkPanelDescription';
import { useDateFormat } from '../../../hooks/useDateFormat';
import FormLoadingOverlay from '../../shared/FormLoadingOverlay';
import SubmitButton from '../../shared/SubmitButton';
import { useFormHandlers } from '../../../hooks/useFormHandlers';
import {
  parseDateInput,
  formatDateInputChange,
} from '../../../utils/dateUtils';
import DocumentManagerWithProgress from '../../shared/DocumentManagerWithProgress';
import TagsField from '../../shared/TagsField';
import logger from '../../../services/logger';
import PractitionerSelectWithCreate from '../practitioners/PractitionerSelectWithCreate';
import RecordVisitsTab from '../../shared/RecordVisitsTab';
import { getRememberedEditTab } from '../../../utils/editTabHandoff';
import { useSubDialog } from '../../../contexts/SubDialogContext';
import RecordLinkCard from '../../shared/RecordLinkCard';
import RecordLinkPanels from '../../shared/RecordLinkPanels';
import { RECORD_OWNER_KINDS } from '../../../constants/injurySymptomLinks';
import {
  PENDING_LINK_FIELDS,
  pendingByKind,
} from '../../../utils/pendingRecordLinks';
import RecordLinkTabButtons from '../../shared/RecordLinkTabButtons';
import NotesField from '../../shared/NotesField';
import FormErrorPopup from '../../shared/FormErrorPopup';
import RecordForm from '../../shared/RecordForm';

const ProcedureFormWrapper = ({
  formError,
  patientId,
  navigate,
  isOpen,
  onClose,
  title,
  formData,
  onInputChange,
  onSubmit,
  editingItem = null,
  practitioners = [],
  isLoading = false,
  statusMessage,
  onDocumentManagerRef,
  onFileUploadComplete,
}) => {
  const { t } = useTranslation(['common', 'shared']);
  const linkPanelDescription = useLinkPanelDescription();
  // Set when this dialog was opened from inside another one (inline create)
  const subDialog = useSubDialog();
  const { dateInputFormat, dateParser } = useDateFormat();

  // Tab state management
  const [activeTab, setActiveTab] = useState('basic');
  const [isSubmitting, setIsSubmitting] = useState(false);

  // Form handlers
  const { handleTextInputChange } = useFormHandlers(onInputChange);

  // Reset tab when modal opens/closes
  useEffect(() => {
    if (isOpen) {
      setActiveTab(
        subDialog ? 'basic' : getRememberedEditTab('procedures', 'basic')
      );
    }
    if (!isOpen) {
      setIsSubmitting(false);
    }
  }, [isOpen, subDialog]);

  const handleDocumentManagerRef = methods => {
    if (onDocumentManagerRef) {
      onDocumentManagerRef(methods);
    }
  };

  const handleDocumentError = error => {
    logger.error('document_manager_error', {
      message: `Document manager error in procedures ${editingItem ? 'edit' : 'create'}`,
      procedureId: editingItem?.id,
      error: error,
      component: 'ProcedureFormWrapper',
    });
  };

  const handleDocumentUploadComplete = (
    success,
    completedCount,
    failedCount
  ) => {
    logger.info('procedures_upload_completed', {
      message: 'File upload completed in procedures form',
      procedureId: editingItem?.id,
      success,
      completedCount,
      failedCount,
      component: 'ProcedureFormWrapper',
    });

    if (onFileUploadComplete) {
      onFileUploadComplete(success, completedCount, failedCount);
    }
  };

  // Handle form submission
  const handleSubmit = async e => {
    e.preventDefault();
    setIsSubmitting(true);

    try {
      await onSubmit(e);
      setIsSubmitting(false);
    } catch (error) {
      logger.error('procedure_form_submit_error', {
        message: 'Error submitting procedure form',
        procedureId: editingItem?.id,
        error: error.message,
        component: 'ProcedureFormWrapper',
      });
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
          t('procedures.form.savingProcedure', 'Saving procedure...')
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
                {t('shared:tabs.basicInfo', 'Basic Info')}
              </Tabs.Tab>
              <Tabs.Tab
                value="clinical"
                leftSection={<IconStethoscope size={16} />}
              >
                {t('shared:tabs.clinicalDetails', 'Clinical Details')}
              </Tabs.Tab>
              {!subDialog && (
                <RecordLinkTabButtons
                  recordPath="procedures"
                  recordId={editingItem?.id}
                  pendingLinks={{
                    visits: formData.pending_visit_links,
                    labResults: formData.pending_lab_result_links,
                    imagingStudies: formData.pending_imaging_study_links,
                    ...pendingByKind(formData, RECORD_OWNER_KINDS.procedures),
                  }}
                  activeTab={activeTab}
                  onSelectTab={setActiveTab}
                />
              )}
              <Tabs.Tab
                value="documents"
                leftSection={<IconFileText size={16} />}
              >
                {editingItem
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
                      label={t('shared:fields.procedureName', 'Procedure Name')}
                      value={formData.procedure_name || ''}
                      onChange={handleTextInputChange('procedure_name')}
                      placeholder={t(
                        'procedures.form.procedureNamePlaceholder',
                        'Enter procedure name'
                      )}
                      required
                      description={t(
                        'procedures.form.procedureNameDesc',
                        'Name of the procedure'
                      )}
                    />
                  </Grid.Col>
                  <Grid.Col span={{ base: 12, sm: 6 }}>
                    <TextInput
                      label={t('shared:fields.procedureType', 'Procedure Type')}
                      value={formData.procedure_type || ''}
                      onChange={handleTextInputChange('procedure_type')}
                      placeholder={t(
                        'procedures.form.procedureTypePlaceholder',
                        'e.g., Surgical, Diagnostic'
                      )}
                      description={t(
                        'procedures.form.procedureTypeDesc',
                        'Type or category of procedure'
                      )}
                    />
                  </Grid.Col>
                  <Grid.Col span={{ base: 12, sm: 6 }}>
                    <TextInput
                      label={t('shared:fields.procedureCode', 'Procedure Code')}
                      value={formData.procedure_code || ''}
                      onChange={handleTextInputChange('procedure_code')}
                      placeholder={t(
                        'procedures.form.procedureCodePlaceholder',
                        'e.g., CPT code'
                      )}
                      description={t(
                        'procedures.form.procedureCodeDesc',
                        'Medical billing code'
                      )}
                    />
                  </Grid.Col>
                  <Grid.Col span={{ base: 12, sm: 6 }}>
                    <DateInput
                      label={t(
                        'procedures.form.procedureDate',
                        'Procedure Date'
                      )}
                      value={parseDateInput(formData.procedure_date)}
                      onChange={date => {
                        const formattedDate = formatDateInputChange(date);
                        onInputChange({
                          target: {
                            name: 'procedure_date',
                            value: formattedDate,
                          },
                        });
                      }}
                      required
                      placeholder={dateInputFormat}
                      valueFormat={dateInputFormat}
                      dateParser={dateParser}
                      description={t(
                        'procedures.form.procedureDateDesc',
                        'When the procedure is scheduled or was performed'
                      )}
                      clearable
                      firstDayOfWeek={0}
                      popoverProps={{ withinPortal: true, zIndex: 3000 }}
                    />
                  </Grid.Col>
                  <Grid.Col span={{ base: 12, sm: 6 }}>
                    <Select
                      label={t('shared:fields.status', 'Status')}
                      value={formData.status || null}
                      data={[
                        {
                          value: 'scheduled',
                          label: t(
                            'procedures.form.statusScheduled',
                            'Scheduled'
                          ),
                        },
                        {
                          value: 'in_progress',
                          label: t(
                            'procedures.form.statusInProgress',
                            'In Progress'
                          ),
                        },
                        {
                          value: 'completed',
                          label: t('shared:fields.completed', 'Completed'),
                        },
                        {
                          value: 'postponed',
                          label: t(
                            'procedures.form.statusPostponed',
                            'Postponed'
                          ),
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
                        'procedures.form.statusDesc',
                        'Current procedure status'
                      )}
                      clearable
                      comboboxProps={{ withinPortal: true, zIndex: 3000 }}
                    />
                  </Grid.Col>
                  <Grid.Col span={{ base: 12, sm: 6 }}>
                    <Select
                      label={t('shared:fields.outcome', 'Outcome')}
                      value={formData.outcome || null}
                      data={[
                        {
                          value: 'successful',
                          label: t(
                            'procedures.form.outcomeSuccessful',
                            'Successful'
                          ),
                        },
                        {
                          value: 'abnormal',
                          label: t(
                            'procedures.form.outcomeAbnormal',
                            'Abnormal'
                          ),
                        },
                        {
                          value: 'complications',
                          label: t(
                            'shared:fields.complications',
                            'Complications'
                          ),
                        },
                        {
                          value: 'inconclusive',
                          label: t(
                            'procedures.form.outcomeInconclusive',
                            'Inconclusive'
                          ),
                        },
                        {
                          value: 'pending',
                          label: t('shared:fields.pending', 'Pending'),
                        },
                      ]}
                      onChange={value => {
                        onInputChange({
                          target: { name: 'outcome', value: value || '' },
                        });
                      }}
                      placeholder={t(
                        'procedures.form.outcomePlaceholder',
                        'Select outcome'
                      )}
                      description={t(
                        'procedures.form.outcomeDesc',
                        'Result or outcome of the procedure'
                      )}
                      clearable
                      comboboxProps={{ withinPortal: true, zIndex: 3000 }}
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
                      label={t(
                        'shared:fields.performingPractitioner',
                        'Performing Practitioner'
                      )}
                      placeholder={t(
                        'shared:fields.selectPractitioner',
                        'Select practitioner'
                      )}
                      description={t(
                        'procedures.form.practitionerDesc',
                        'Healthcare provider performing procedure'
                      )}
                    />
                  </Grid.Col>
                  <Grid.Col span={{ base: 12, sm: 6 }}>
                    <TextInput
                      label={t('shared:labels.setting', 'Setting')}
                      value={formData.procedure_setting || ''}
                      onChange={handleTextInputChange('procedure_setting')}
                      placeholder={t(
                        'procedures.form.settingPlaceholder',
                        'e.g., Inpatient, Outpatient'
                      )}
                      description={t(
                        'procedures.form.settingDesc',
                        'Where the procedure was performed'
                      )}
                    />
                  </Grid.Col>
                  <Grid.Col span={{ base: 12, sm: 6 }}>
                    <TextInput
                      label={t('shared:labels.facility', 'Facility')}
                      value={formData.facility || ''}
                      onChange={handleTextInputChange('facility')}
                      placeholder={t(
                        'procedures.form.facilityPlaceholder',
                        'e.g., Hospital name'
                      )}
                      description={t(
                        'procedures.form.facilityDesc',
                        'Medical facility'
                      )}
                    />
                  </Grid.Col>
                  <Grid.Col span={{ base: 12, sm: 6 }}>
                    <NumberInput
                      label={t(
                        'shared:fields.durationMinutes',
                        'Duration (minutes)'
                      )}
                      value={formData.procedure_duration || ''}
                      onChange={value => {
                        onInputChange({
                          target: {
                            name: 'procedure_duration',
                            value: value || '',
                          },
                        });
                      }}
                      placeholder={t(
                        'procedures.form.durationPlaceholder',
                        'Enter duration'
                      )}
                      description={t(
                        'procedures.form.durationDesc',
                        'How long the procedure took'
                      )}
                      min={0}
                    />
                  </Grid.Col>
                  <Grid.Col span={12}>
                    <NotesField
                      name="description"
                      label={t('shared:labels.description', 'Description')}
                      value={formData.description || ''}
                      onChange={handleTextInputChange('description')}
                      placeholder={t(
                        'procedures.form.descriptionPlaceholder',
                        'Describe the procedure'
                      )}
                      description={t(
                        'procedures.form.descriptionDesc',
                        'Brief description of the procedure'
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
                        'procedures.form.tagsDesc',
                        'Add tags to categorize and organize procedures'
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
                      label={t(
                        'shared:fields.anesthesiaType',
                        'Anesthesia Type'
                      )}
                      value={formData.anesthesia_type || ''}
                      onChange={handleTextInputChange('anesthesia_type')}
                      placeholder={t(
                        'procedures.form.anesthesiaTypePlaceholder',
                        'e.g., General, Local, Regional'
                      )}
                      description={t(
                        'procedures.form.anesthesiaTypeDesc',
                        'Type of anesthesia used'
                      )}
                    />
                  </Grid.Col>
                  <Grid.Col span={12}>
                    <NotesField
                      name="anesthesia_notes"
                      label={t(
                        'shared:fields.anesthesiaNotes',
                        'Anesthesia Notes'
                      )}
                      value={formData.anesthesia_notes || ''}
                      onChange={handleTextInputChange('anesthesia_notes')}
                      placeholder={t(
                        'procedures.form.anesthesiaNotesPlaceholder',
                        'Enter anesthesia details and notes'
                      )}
                      description={t(
                        'procedures.form.anesthesiaNotesDesc',
                        'Additional anesthesia information'
                      )}
                    />
                  </Grid.Col>
                  <Grid.Col span={12}>
                    <NotesField
                      name="procedure_complications"
                      label={t('shared:fields.complications', 'Complications')}
                      value={formData.procedure_complications || ''}
                      onChange={handleTextInputChange(
                        'procedure_complications'
                      )}
                      placeholder={t(
                        'procedures.form.complicationsPlaceholder',
                        'Document any complications'
                      )}
                      description={t(
                        'procedures.form.complicationsDesc',
                        'Any issues or complications that occurred'
                      )}
                    />
                  </Grid.Col>
                </Grid>
              </Box>
            </Tabs.Panel>

            {/* Visits Tab (not offered in a sub-dialog: nesting stays one level deep) */}
            {!subDialog && (
              <Tabs.Panel value="visits">
                <Box mt="md">
                  {activeTab === 'visits' && (
                    <RecordVisitsTab
                      recordType="procedures"
                      parentForm={formData}
                      recordId={editingItem?.id}
                      description={linkPanelDescription('visits', 'procedure')}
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

            {/* Lab Results Tab (not offered in a sub-dialog: nesting stays one level deep) */}
            {!subDialog && (
              <Tabs.Panel value="labResults">
                <Box mt="md">
                  {activeTab === 'labResults' && (
                    <RecordLinkCard
                      kind="labResults"
                      parentForm={formData}
                      recordPath="procedures"
                      recordId={editingItem?.id}
                      description={linkPanelDescription(
                        'labResults',
                        'procedure'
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

            {/* Imaging Studies Tab (not offered in a sub-dialog: nesting stays one level deep) */}
            {!subDialog && (
              <Tabs.Panel value="imagingStudies">
                <Box mt="md">
                  {activeTab === 'imagingStudies' && (
                    <RecordLinkCard
                      kind="imagingStudies"
                      recordPath="procedures"
                      recordId={editingItem?.id}
                      description={linkPanelDescription(
                        'imagingStudies',
                        'procedure'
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
                kinds={RECORD_OWNER_KINDS.procedures}
                recordPath="procedures"
                record="procedure"
                recordId={editingItem?.id}
                activeTab={activeTab}
                patientId={patientId}
                pendingLinks={pendingByKind(
                  formData,
                  RECORD_OWNER_KINDS.procedures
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
                    'procedures.form.clinicalNotesPlaceholder',
                    'Enter clinical notes, observations, or additional details'
                  )}
                  description={t(
                    'procedures.form.clinicalNotesDesc',
                    'Additional information about this procedure'
                  )}
                />
              </Box>
            </Tabs.Panel>

            {/* Documents Tab */}
            <Tabs.Panel value="documents">
              <Box mt="md">
                <DocumentManagerWithProgress
                  entityType="procedure"
                  entityId={editingItem?.id || null}
                  mode={editingItem ? 'edit' : 'create'}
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
              disabled={!formData.procedure_name?.trim()}
            >
              {editingItem
                ? t('procedures.form.updateProcedure', 'Update Procedure')
                : t('procedures.form.createProcedure', 'Create Procedure')}
            </SubmitButton>
          </Group>
        </Stack>
      </RecordForm>
    </Modal>
  );
};

ProcedureFormWrapper.propTypes = {
  formError: PropTypes.string,
  patientId: PropTypes.number,
  navigate: PropTypes.func,
};

export default ProcedureFormWrapper;
