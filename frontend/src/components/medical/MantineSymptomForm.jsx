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
  Checkbox,
  Text,
} from '@mantine/core';
import { DateInput } from '../adapters/DateInput';
import {
  IconInfoCircle,
  IconClipboard,
  IconFileText,
  IconNotes,
} from '@tabler/icons-react';
import { useTranslation } from 'react-i18next';
import { useLinkPanelDescription } from '../../hooks/useLinkPanelDescription';
import { useDateFormat } from '../../hooks/useDateFormat';
import FormLoadingOverlay from '../shared/FormLoadingOverlay';
import SubmitButton from '../shared/SubmitButton';
import { useFormHandlers } from '../../hooks/useFormHandlers';
import {
  parseDateInput,
  getTodayEndOfDay,
  formatDateInputChange,
} from '../../utils/dateUtils';
import DocumentManagerWithProgress from '../shared/DocumentManagerWithProgress';
import { TagInput } from '../common/TagInput';
import TagsField from '../shared/TagsField';
import logger from '../../services/logger';
import RecordVisitsTab from '../shared/RecordVisitsTab';
import { getRememberedEditTab } from '../../utils/editTabHandoff';
import { useSubDialog } from '../../contexts/SubDialogContext';
import RecordLinkTabButtons from '../shared/RecordLinkTabButtons';
import RecordLinkPanels from '../shared/RecordLinkPanels';
import { OWNER_LINK_KINDS } from '../../constants/injurySymptomLinks';
import {
  PENDING_LINK_FIELDS,
  pendingByKind,
} from '../../utils/pendingRecordLinks';
import NotesField from '../shared/NotesField';
import FormErrorPopup from '../shared/FormErrorPopup';
import RecordForm from '../shared/RecordForm';

/**
 * Form for creating/editing a symptom definition (parent record).
 * Uses a tabbed layout with document support, matching the AllergyFormWrapper pattern.
 *
 * Usage:
 *   <MantineSymptomForm
 *     isOpen={showForm}
 *     onClose={handleClose}
 *     title="Add New Symptom"
 *     formData={symptomFormData}
 *     onInputChange={handleInputChange}
 *     onSubmit={handleSubmit}
 *     editingSymptom={null}
 *     isLoading={isBlocking}
 *     statusMessage={statusMessage}
 *     onDocumentManagerRef={setDocumentManagerMethods}
 *     onFileUploadComplete={(success) => { if (success) fetchSymptoms(); }}
 *   />
 */
const MantineSymptomForm = ({
  formError,
  patientId,
  navigate,
  isOpen,
  onClose,
  title,
  formData,
  onInputChange,
  onSubmit,
  editingSymptom = null,
  isLoading = false,
  statusMessage,
  onDocumentManagerRef,
  onFileUploadComplete,
}) => {
  const { t } = useTranslation(['medical', 'common', 'shared']);
  const linkPanelDescription = useLinkPanelDescription();
  // Set when this dialog was opened from inside another one (inline create)
  const subDialog = useSubDialog();
  const { dateInputFormat, dateParser } = useDateFormat();

  const [activeTab, setActiveTab] = useState('basic');
  const [isSubmitting, setIsSubmitting] = useState(false);

  const { handleTextInputChange } = useFormHandlers(onInputChange);

  const today = getTodayEndOfDay();

  const handleDocumentManagerRef = methods => {
    if (onDocumentManagerRef) {
      onDocumentManagerRef(methods);
    }
  };

  const handleDocumentError = error => {
    logger.error('document_manager_error', {
      message: `Document manager error in symptoms ${editingSymptom ? 'edit' : 'create'}`,
      symptomId: editingSymptom?.id,
      error: error,
      component: 'MantineSymptomForm',
    });
  };

  const handleDocumentUploadComplete = (
    success,
    completedCount,
    failedCount
  ) => {
    logger.info('symptoms_upload_completed', {
      message: 'File upload completed in symptoms form',
      symptomId: editingSymptom?.id,
      success,
      completedCount,
      failedCount,
      component: 'MantineSymptomForm',
    });

    if (onFileUploadComplete) {
      onFileUploadComplete(success, completedCount, failedCount);
    }
  };

  // Reset tab when modal opens; clear submitting flag when it closes
  useEffect(() => {
    if (isOpen) {
      setActiveTab(
        subDialog ? 'basic' : getRememberedEditTab('symptoms', 'basic')
      );
    }
    if (!isOpen) {
      setIsSubmitting(false);
    }
  }, [isOpen, subDialog]);

  const handleSubmit = async e => {
    e.preventDefault();
    setIsSubmitting(true);

    try {
      await onSubmit(e);
      setIsSubmitting(false);
    } catch (error) {
      logger.error('symptom_form_wrapper_error', {
        message: 'Error in MantineSymptomForm',
        symptomId: editingSymptom?.id,
        error: error.message,
        component: 'MantineSymptomForm',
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
        message={statusMessage?.title || t('symptoms.messages.saving')}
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
                {t('shared:tabs.basicInfo')}
              </Tabs.Tab>
              <Tabs.Tab
                value="details"
                leftSection={<IconClipboard size={16} />}
              >
                {t('shared:tabs.details')}
              </Tabs.Tab>
              {!subDialog && (
                <RecordLinkTabButtons
                  recordPath="symptoms"
                  recordId={editingSymptom?.id}
                  pendingLinks={{
                    visits: formData.pending_visit_links,
                    ...pendingByKind(formData, OWNER_LINK_KINDS.symptoms),
                  }}
                  activeTab={activeTab}
                  onSelectTab={setActiveTab}
                />
              )}
              <Tabs.Tab
                value="documents"
                leftSection={<IconFileText size={16} />}
              >
                {editingSymptom
                  ? t('shared:tabs.documents')
                  : t('shared:tabs.addFiles')}
              </Tabs.Tab>
              <Tabs.Tab value="notes" leftSection={<IconNotes size={16} />}>
                {t('shared:tabs.notes')}
              </Tabs.Tab>
            </Tabs.List>

            {/* Basic Info Tab */}
            <Tabs.Panel value="basic">
              <Box mt="md">
                <Grid>
                  <Grid.Col span={{ base: 12, sm: 8 }}>
                    <TextInput
                      label={t('shared:labels.symptomName')}
                      value={formData.symptom_name || ''}
                      onChange={handleTextInputChange('symptom_name')}
                      placeholder={t('symptoms.parent.symptomName.placeholder')}
                      description={t('symptoms.parent.symptomName.description')}
                      required
                      maxLength={200}
                    />
                  </Grid.Col>
                  <Grid.Col span={{ base: 12, sm: 4 }}>
                    <TextInput
                      label={t('shared:labels.category')}
                      value={formData.category || ''}
                      onChange={handleTextInputChange('category')}
                      placeholder={t('symptoms.parent.category.placeholder')}
                      description={t('symptoms.parent.category.description')}
                      maxLength={100}
                    />
                  </Grid.Col>
                  <Grid.Col span={{ base: 12, sm: 6 }}>
                    <DateInput
                      label={t('symptoms.parent.firstOccurrenceDate.label')}
                      value={parseDateInput(formData.first_occurrence_date)}
                      onChange={date => {
                        const formattedDate = formatDateInputChange(date);
                        onInputChange({
                          target: {
                            name: 'first_occurrence_date',
                            value: formattedDate,
                          },
                        });
                      }}
                      placeholder={dateInputFormat}
                      valueFormat={dateInputFormat}
                      dateParser={dateParser}
                      required
                      maxDate={today}
                      clearable
                      firstDayOfWeek={0}
                      popoverProps={{ withinPortal: true, zIndex: 3000 }}
                    />
                  </Grid.Col>
                  <Grid.Col span={{ base: 12, sm: 6 }}>
                    <Select
                      label={t('symptoms.parent.status.label')}
                      value={formData.status || null}
                      data={[
                        {
                          value: 'active',
                          label: t('symptoms.parent.statusOptions.active'),
                        },
                        {
                          value: 'resolved',
                          label: t('symptoms.parent.statusOptions.resolved'),
                        },
                        {
                          value: 'recurring',
                          label: t('symptoms.parent.statusOptions.recurring'),
                        },
                      ]}
                      onChange={value => {
                        onInputChange({
                          target: { name: 'status', value: value || '' },
                        });
                      }}
                      placeholder={t('shared:fields.selectStatus')}
                      required
                      comboboxProps={{ withinPortal: true, zIndex: 3000 }}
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
                      description={t('common:fields.tags.description')}
                      placeholder={t('common:fields.tags.placeholder')}
                    />
                  </Grid.Col>
                </Grid>
              </Box>
            </Tabs.Panel>

            {/* Details Tab */}
            <Tabs.Panel value="details">
              <Box mt="md">
                <Grid>
                  <Grid.Col span={{ base: 12, sm: 6 }}>
                    <DateInput
                      label={t('symptoms.parent.resolvedDate.label')}
                      value={parseDateInput(formData.resolved_date)}
                      onChange={date => {
                        const formattedDate = formatDateInputChange(date);
                        onInputChange({
                          target: {
                            name: 'resolved_date',
                            value: formattedDate,
                          },
                        });
                      }}
                      placeholder={dateInputFormat}
                      valueFormat={dateInputFormat}
                      dateParser={dateParser}
                      maxDate={today}
                      clearable
                      firstDayOfWeek={0}
                      popoverProps={{ withinPortal: true, zIndex: 3000 }}
                    />
                  </Grid.Col>
                  <Grid.Col span={{ base: 12, sm: 6 }}>
                    <Checkbox
                      label={t('symptoms.parent.isChronic.label')}
                      description={t('symptoms.parent.isChronic.description')}
                      checked={formData.is_chronic || false}
                      onChange={e =>
                        onInputChange({
                          target: {
                            name: 'is_chronic',
                            value: e.currentTarget.checked,
                          },
                        })
                      }
                      mt="xl"
                    />
                  </Grid.Col>
                  <Grid.Col span={12}>
                    <Box>
                      <Text size="sm" fw={500} mb="xs">
                        {t('symptoms.parent.typicalTriggers.label')}
                      </Text>
                      <TagInput
                        value={formData.typical_triggers || []}
                        onChange={tags => {
                          onInputChange({
                            target: { name: 'typical_triggers', value: tags },
                          });
                        }}
                        placeholder={t(
                          'symptoms.parent.typicalTriggers.placeholder'
                        )}
                      />
                    </Box>
                  </Grid.Col>
                </Grid>
              </Box>
            </Tabs.Panel>

            {/* Documents Tab */}
            <Tabs.Panel value="documents">
              <Box mt="md">
                <DocumentManagerWithProgress
                  entityType="symptom"
                  entityId={editingSymptom?.id || null}
                  mode={editingSymptom ? 'edit' : 'create'}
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
                kinds={OWNER_LINK_KINDS.symptoms}
                recordPath="symptoms"
                record="symptom"
                recordId={editingSymptom?.id}
                activeTab={activeTab}
                patientId={patientId}
                pendingLinks={pendingByKind(
                  formData,
                  OWNER_LINK_KINDS.symptoms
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
                      recordType="symptoms"
                      parentForm={formData}
                      recordId={editingSymptom?.id}
                      description={linkPanelDescription('visits', 'symptom')}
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
                      name="general_notes"
                      label={t('symptoms.parent.generalNotes.label')}
                      value={formData.general_notes || ''}
                      onChange={handleTextInputChange('general_notes')}
                      placeholder={t(
                        'symptoms.parent.generalNotes.placeholder'
                      )}
                      maxLength={2000}
                    />
                  </Grid.Col>
                </Grid>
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
              {t('shared:fields.cancel')}
            </Button>
            <SubmitButton
              loading={isLoading || isSubmitting}
              disabled={!formData.symptom_name?.trim()}
            >
              {editingSymptom
                ? t('common:buttons.update')
                : t('common:buttons.create')}{' '}
              {t('shared:categories.symptoms')}
            </SubmitButton>
          </Group>
        </Stack>
      </RecordForm>
    </Modal>
  );
};

MantineSymptomForm.propTypes = {
  formError: PropTypes.string,
  patientId: PropTypes.number,
  navigate: PropTypes.func,
};

export default MantineSymptomForm;
