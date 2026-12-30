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
} from '@mantine/core';
import { DateInput } from '../../adapters/DateInput';
import {
  IconInfoCircle,
  IconBandage,
  IconFileText,
  IconNotes,
} from '@tabler/icons-react';
import { useTranslation } from 'react-i18next';
import { useLinkPanelDescription } from '../../../hooks/useLinkPanelDescription';
import { useDateFormat } from '../../../hooks/useDateFormat';
import FormLoadingOverlay from '../../shared/FormLoadingOverlay';
import SubmitButton from '../../shared/SubmitButton';
import { useFormHandlers } from '../../../hooks/useFormHandlers';
import { parseDateInput, getTodayEndOfDay } from '../../../utils/dateUtils';
import DocumentManagerWithProgress from '../../shared/DocumentManagerWithProgress';
import TagsField from '../../shared/TagsField';
import InjuryTypeSelect from './InjuryTypeSelect';
import PractitionerSelectWithCreate from '../practitioners/PractitionerSelectWithCreate';
import logger from '../../../services/logger';
import RecordVisitsTab from '../../shared/RecordVisitsTab';
import { getRememberedEditTab } from '../../../utils/editTabHandoff';
import { useSubDialog } from '../../../contexts/SubDialogContext';
import RecordLinkPanels from '../../shared/RecordLinkPanels';
import { OWNER_LINK_KINDS } from '../../../constants/injurySymptomLinks';
import {
  PENDING_LINK_FIELDS,
  pendingByKind,
} from '../../../utils/pendingRecordLinks';
import RecordLinkTabButtons from '../../shared/RecordLinkTabButtons';
import NotesField from '../../shared/NotesField';
import FormErrorPopup from '../../shared/FormErrorPopup';
import RecordForm from '../../shared/RecordForm';

const InjuryFormWrapper = ({
  formError,
  patientId,
  navigate,
  isOpen,
  onClose,
  title,
  editingInjury = null,
  formData,
  onInputChange,
  onSubmit,
  practitionersOptions = [],
  practitionersLoading: _practitionersLoading = false,
  injuryTypes = [],
  injuryTypesLoading = false,
  isLoading = false,
  statusMessage,
  onDocumentManagerRef,
  onFileUploadComplete,
  onPractitionerCreated = undefined,
}) => {
  // Translation hooks
  const { t } = useTranslation(['medical', 'common', 'shared']);
  const linkPanelDescription = useLinkPanelDescription();
  // Set when this dialog was opened from inside another one (inline create)
  const subDialog = useSubDialog();
  const { dateInputFormat, dateParser } = useDateFormat();

  // Tab state management
  const [activeTab, setActiveTab] = useState('basic');
  const [isSubmitting, setIsSubmitting] = useState(false);

  // Form handlers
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
      message: `Document manager error in injuries ${editingInjury ? 'edit' : 'create'}`,
      injuryId: editingInjury?.id,
      error: error,
      component: 'InjuryFormWrapper',
    });
  };

  const handleDocumentUploadComplete = (
    success,
    completedCount,
    failedCount
  ) => {
    logger.info('injuries_upload_completed', {
      message: 'File upload completed in injuries form',
      injuryId: editingInjury?.id,
      success,
      completedCount,
      failedCount,
      component: 'InjuryFormWrapper',
    });

    if (onFileUploadComplete) {
      onFileUploadComplete(success, completedCount, failedCount);
    }
  };

  // Reset tab when modal opens/closes
  useEffect(() => {
    if (isOpen) {
      setActiveTab(
        subDialog ? 'basic' : getRememberedEditTab('injuries', 'basic')
      );
    }
    if (!isOpen) {
      setIsSubmitting(false);
    }
  }, [isOpen, subDialog]);

  // Handle form submission
  const handleSubmit = async e => {
    e.preventDefault();
    setIsSubmitting(true);

    try {
      await onSubmit(e);
      setIsSubmitting(false);
    } catch (error) {
      logger.error('injury_form_wrapper_error', {
        message: 'Error in InjuryFormWrapper',
        injuryId: editingInjury?.id,
        error: error.message,
        component: 'InjuryFormWrapper',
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
          t('injuries.messages.saving', 'Saving injury...')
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
                value="treatment"
                leftSection={<IconBandage size={16} />}
              >
                {t('shared:tabs.careAndRecovery', 'Care and Recovery')}
              </Tabs.Tab>
              {!subDialog && (
                <RecordLinkTabButtons
                  recordPath="injuries"
                  recordId={editingInjury?.id}
                  pendingLinks={{
                    visits: formData.pending_visit_links,
                    ...pendingByKind(formData, OWNER_LINK_KINDS.injuries),
                  }}
                  activeTab={activeTab}
                  onSelectTab={setActiveTab}
                />
              )}
              <Tabs.Tab
                value="documents"
                leftSection={<IconFileText size={16} />}
              >
                {editingInjury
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
                      label={t('injuries.injuryName.label', 'Injury Name')}
                      value={formData.injury_name || ''}
                      onChange={handleTextInputChange('injury_name')}
                      placeholder={t(
                        'injuries.injuryName.placeholder',
                        'e.g., Right ankle sprain'
                      )}
                      required
                      description={t(
                        'injuries.injuryName.description',
                        'A descriptive name for this injury'
                      )}
                    />
                  </Grid.Col>
                  <Grid.Col span={{ base: 12, sm: 6 }}>
                    <InjuryTypeSelect
                      value={formData.injury_type_id}
                      onChange={value => {
                        onInputChange({
                          target: {
                            name: 'injury_type_id',
                            value: value || null,
                          },
                        });
                      }}
                      injuryTypes={injuryTypes}
                      loading={injuryTypesLoading}
                    />
                  </Grid.Col>
                  <Grid.Col span={{ base: 12, sm: 6 }}>
                    <TextInput
                      label={t('injuries.bodyPart.label', 'Body Part')}
                      value={formData.body_part || ''}
                      onChange={handleTextInputChange('body_part')}
                      placeholder={t(
                        'injuries.bodyPart.placeholder',
                        'e.g., Ankle, Wrist, Knee'
                      )}
                      required
                      description={t(
                        'injuries.bodyPart.description',
                        'The affected body part or area'
                      )}
                    />
                  </Grid.Col>
                  <Grid.Col span={{ base: 12, sm: 6 }}>
                    <Select
                      label={t('injuries.laterality.label', 'Side')}
                      value={formData.laterality || null}
                      data={[
                        {
                          value: 'left',
                          label: t('injuries.laterality.options.left', 'Left'),
                        },
                        {
                          value: 'right',
                          label: t(
                            'injuries.laterality.options.right',
                            'Right'
                          ),
                        },
                        {
                          value: 'bilateral',
                          label: t(
                            'injuries.laterality.options.bilateral',
                            'Both Sides'
                          ),
                        },
                        {
                          value: 'not_applicable',
                          label: t(
                            'injuries.laterality.options.notApplicable',
                            'Not Applicable'
                          ),
                        },
                      ]}
                      onChange={handleSelectChange('laterality')}
                      placeholder={t(
                        'injuries.laterality.placeholder',
                        'Select side'
                      )}
                      clearable
                      comboboxProps={{ withinPortal: true, zIndex: 3000 }}
                      description={t(
                        'injuries.laterality.description',
                        'Which side of the body is affected'
                      )}
                    />
                  </Grid.Col>
                  <Grid.Col span={{ base: 12, sm: 6 }}>
                    <DateInput
                      label={t('injuries.dateOfInjury.label', 'Date of Injury')}
                      value={parseDateInput(formData.date_of_injury)}
                      onChange={handleDateChange('date_of_injury')}
                      placeholder={dateInputFormat}
                      valueFormat={dateInputFormat}
                      dateParser={dateParser}
                      maxDate={today}
                      clearable
                      firstDayOfWeek={0}
                      popoverProps={{ withinPortal: true, zIndex: 3000 }}
                      description={t(
                        'injuries.dateOfInjury.description',
                        'The date when the injury happened (optional if unknown)'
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
                            'injuries.severity.options.none',
                            'None - No discomfort'
                          ),
                        },
                        {
                          value: 'mild',
                          label: t(
                            'injuries.severity.options.mild',
                            'Mild - Minor discomfort'
                          ),
                        },
                        {
                          value: 'moderate',
                          label: t(
                            'injuries.severity.options.moderate',
                            'Moderate - Noticeable impact'
                          ),
                        },
                        {
                          value: 'severe',
                          label: t(
                            'injuries.severity.options.severe',
                            'Severe - Significant impact'
                          ),
                        },
                        {
                          value: 'life-threatening',
                          label: t(
                            'injuries.severity.options.lifeThreatening',
                            'Life-threatening - Emergency care needed'
                          ),
                        },
                      ]}
                      onChange={handleSelectChange('severity')}
                      placeholder={t(
                        'injuries.severity.placeholder',
                        'Select severity'
                      )}
                      clearable
                      comboboxProps={{ withinPortal: true, zIndex: 3000 }}
                      description={t(
                        'injuries.severity.description',
                        'How severe is this injury'
                      )}
                    />
                  </Grid.Col>
                  <Grid.Col span={{ base: 12, sm: 6 }}>
                    <Select
                      label={t('shared:fields.status', 'Status')}
                      value={formData.status || 'active'}
                      data={[
                        {
                          value: 'active',
                          label: t(
                            'injuries.status.options.active',
                            'Active - Currently being treated'
                          ),
                        },
                        {
                          value: 'healing',
                          label: t(
                            'injuries.status.options.healing',
                            'Healing - In recovery'
                          ),
                        },
                        {
                          value: 'resolved',
                          label: t(
                            'injuries.status.options.resolved',
                            'Resolved - Fully healed'
                          ),
                        },
                        {
                          value: 'chronic',
                          label: t(
                            'injuries.status.options.chronic',
                            'Chronic - Long-term effects'
                          ),
                        },
                      ]}
                      onChange={handleSelectChange('status')}
                      required
                      allowDeselect={false}
                      comboboxProps={{ withinPortal: true, zIndex: 3000 }}
                      description={t(
                        'injuries.status.description',
                        'Current status of this injury'
                      )}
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
                            value: value ? parseInt(value, 10) : null,
                          },
                        })
                      }
                      practitioners={practitionersOptions}
                      label={t(
                        'injuries.practitioner.label',
                        'Treating Practitioner'
                      )}
                      placeholder={t(
                        'shared:fields.selectPractitioner',
                        'Select practitioner'
                      )}
                      description={t(
                        'injuries.practitioner.description',
                        'The healthcare provider treating this injury'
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
                        'common:fields.tags.description',
                        'Add tags to help organize and search'
                      )}
                      placeholder={t(
                        'common:fields.tags.placeholder',
                        'Add tags to organize...'
                      )}
                    />
                  </Grid.Col>
                </Grid>
              </Box>
            </Tabs.Panel>

            {/* Treatment Tab */}
            <Tabs.Panel value="treatment">
              <Box mt="md">
                <Grid>
                  <Grid.Col span={12}>
                    <NotesField
                      name="mechanism"
                      label={t('injuries.mechanism.label', 'How It Happened')}
                      value={formData.mechanism || ''}
                      onChange={handleTextInputChange('mechanism')}
                      placeholder={t(
                        'injuries.mechanism.placeholder',
                        'e.g., Fell while hiking'
                      )}
                      description={t(
                        'injuries.mechanism.description',
                        'Describe how the injury occurred'
                      )}
                    />
                  </Grid.Col>
                  <Grid.Col span={12}>
                    <NotesField
                      name="treatment_received"
                      label={t(
                        'shared:fields.treatmentReceived',
                        'Treatment Received'
                      )}
                      value={formData.treatment_received || ''}
                      onChange={handleTextInputChange('treatment_received')}
                      placeholder={t(
                        'injuries.treatmentReceived.placeholder',
                        'e.g., RICE protocol, cast applied'
                      )}
                      description={t(
                        'injuries.treatmentReceived.description',
                        'Description of treatment received'
                      )}
                    />
                  </Grid.Col>
                  <Grid.Col span={12}>
                    <NotesField
                      name="recovery_notes"
                      label={t(
                        'injuries.recoveryNotes.label',
                        'Recovery Notes'
                      )}
                      value={formData.recovery_notes || ''}
                      onChange={handleTextInputChange('recovery_notes')}
                      placeholder={t(
                        'injuries.recoveryNotes.placeholder',
                        'Progress updates, milestones, or observations'
                      )}
                      description={t(
                        'injuries.recoveryNotes.description',
                        'Notes about recovery progress'
                      )}
                    />
                  </Grid.Col>
                </Grid>
              </Box>
            </Tabs.Panel>

            {/* Documents Tab */}
            <Tabs.Panel value="documents">
              <Box mt="md">
                <DocumentManagerWithProgress
                  entityType="injury"
                  entityId={editingInjury?.id || null}
                  mode={editingInjury ? 'edit' : 'create'}
                  onUploadPendingFiles={handleDocumentManagerRef}
                  showProgressModal={true}
                  onUploadComplete={handleDocumentUploadComplete}
                  onError={handleDocumentError}
                />
              </Box>
            </Tabs.Panel>

            {/* Linked record tabs (not offered in a sub-dialog, like Visits below) */}
            {!subDialog && (
              <RecordLinkPanels
                parentForm={formData}
                kinds={OWNER_LINK_KINDS.injuries}
                recordPath="injuries"
                record="injury"
                recordId={editingInjury?.id}
                activeTab={activeTab}
                patientId={patientId}
                pendingLinks={pendingByKind(
                  formData,
                  OWNER_LINK_KINDS.injuries
                )}
                onPendingChange={(kind, next) =>
                  onInputChange({
                    target: { name: PENDING_LINK_FIELDS[kind], value: next },
                  })
                }
                navigate={navigate}
              />
            )}

            {/* Visits Tab (not offered in a sub-dialog: nesting stays one level deep) */}
            {!subDialog && (
              <Tabs.Panel value="visits">
                <Box mt="md">
                  {activeTab === 'visits' && (
                    <RecordVisitsTab
                      recordType="injuries"
                      parentForm={formData}
                      recordId={editingInjury?.id}
                      description={linkPanelDescription('visits', 'injury')}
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

            {/* Notes Tab */}
            <Tabs.Panel value="notes">
              <Box mt="md">
                <Grid>
                  <Grid.Col span={12}>
                    <NotesField
                      name="notes"
                      label={t(
                        'shared:fields.additionalNotes',
                        'Additional Notes'
                      )}
                      value={formData.notes || ''}
                      onChange={handleTextInputChange('notes')}
                      placeholder={t(
                        'injuries.notes.placeholder',
                        'Any other relevant information...'
                      )}
                      description={t(
                        'injuries.notes.description',
                        'General notes or additional details'
                      )}
                    />
                  </Grid.Col>
                </Grid>
              </Box>
            </Tabs.Panel>
          </Tabs>

          {/* Form Actions */}
          <Group justify="flex-end" mt="xl">
            <Button variant="subtle" onClick={onClose} disabled={isSubmitting}>
              {t('shared:fields.cancel', 'Cancel')}
            </Button>
            <SubmitButton loading={isLoading || isSubmitting}>
              {editingInjury
                ? t('common:buttons.saveChanges', 'Save Changes')
                : t('common:buttons.create', 'Create')}
            </SubmitButton>
          </Group>
        </Stack>
      </RecordForm>
    </Modal>
  );
};

InjuryFormWrapper.propTypes = {
  formError: PropTypes.string,
  patientId: PropTypes.number,
  navigate: PropTypes.func,
};

export default InjuryFormWrapper;
