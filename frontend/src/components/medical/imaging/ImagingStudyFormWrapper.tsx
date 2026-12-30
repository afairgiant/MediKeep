import { useEffect, useState } from 'react';
import type { ComponentType, FormEvent, ReactNode } from 'react';
import {
  Box,
  Button,
  Grid,
  Group,
  Modal,
  Stack,
  Tabs,
  Text,
  TextInput,
  Textarea,
} from '@mantine/core';
import { IconFileText, IconInfoCircle, IconNotes } from '@tabler/icons-react';
import { useTranslation } from 'react-i18next';
import FormLoadingOverlay from '../../shared/FormLoadingOverlay';
import FormErrorPopup from '../../shared/FormErrorPopup';
import NotesField from '../../shared/NotesField';
import RecordForm from '../../shared/RecordForm';
import RecordLinkCard from '../../shared/RecordLinkCard';
import RecordLinkTabButtons from '../../shared/RecordLinkTabButtons';
import RecordVisitsTab from '../../shared/RecordVisitsTab';
import SubmitButtonJs from '../../shared/SubmitButton';
import TagsField from '../../shared/TagsField';
import PractitionerSelectWithCreate from '../practitioners/PractitionerSelectWithCreate';
import { useLinkPanelDescription } from '../../../hooks/useLinkPanelDescription';
import { useNestedDialog } from '../../../hooks/useNestedDialog';
import { getRememberedEditTab } from '../../../utils/editTabHandoff';
import logger from '../../../services/logger';
import {
  IMAGING_NOTES_MAX_LENGTH,
  IMAGING_REPORT_MAX_LENGTH,
  IMAGING_TITLE_MAX_LENGTH,
  getStudyTitle,
} from '../../../constants/imagingConstants';
import { IMAGING_STUDY_LINK_KINDS } from '../../../constants/imagingStudyLinks';
import type {
  ImagingStudy,
  ImagingStudyFormData,
  Practitioner,
} from '../../../types/imaging';

type FormField = keyof ImagingStudyFormData;

interface ImagingStudyFormWrapperProps {
  isOpen: boolean;
  onClose: () => void;
  study: ImagingStudy | null;
  formData: ImagingStudyFormData;
  onFieldChange: <K extends FormField>(
    _name: K,
    _value: ImagingStudyFormData[K]
  ) => void;
  onSubmit: (_event: FormEvent) => Promise<void>;
  practitioners?: Practitioner[];
  /** The study's patient, whose records the link tabs offer */
  patientId?: number | null;
  navigate?: (_path: string) => void;
  formError?: string | null;
}

// SubmitButton is untyped JS; this declares the props this form passes
const SubmitButton = SubmitButtonJs as unknown as ComponentType<{
  loading: boolean;
  children: ReactNode;
}>;

const ImagingStudyFormWrapper = ({
  isOpen,
  onClose,
  study,
  formData,
  onFieldChange,
  onSubmit,
  practitioners = [],
  patientId,
  navigate,
  formError = null,
}: ImagingStudyFormWrapperProps) => {
  const { t } = useTranslation(['imaging', 'shared']);
  const linkPanelDescription = useLinkPanelDescription();
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [activeTab, setActiveTab] = useState<string | null>('details');

  useEffect(() => {
    if (isOpen) setActiveTab(getRememberedEditTab('imagingStudies', 'details'));
  }, [isOpen, study?.id]);

  // Opened over the import dialog or a record form, which Escape must leave open
  useNestedDialog(isOpen && study !== null, () => {
    if (!isSubmitting) onClose();
  });

  if (!isOpen || !study) return null;

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    // React passes a portal's submit up to the record form this dialog was opened from
    event.stopPropagation();
    setIsSubmitting(true);
    try {
      await onSubmit(event);
    } catch (error) {
      logger.error('imaging_study_form_error', {
        message: 'Error in ImagingStudyFormWrapper',
        studyId: study.id,
        error: (error as Error)?.message,
        component: 'ImagingStudyFormWrapper',
      });
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <Modal
      opened={isOpen}
      onClose={onClose}
      title={t('form.title', 'Edit Imaging Study')}
      size="xl"
      centered
      // Above the import dialog and the record forms, which can open it
      zIndex={2001}
      closeOnClickOutside={!isSubmitting}
      closeOnEscape={!isSubmitting}
      styles={{ body: { position: 'relative' } }}
    >
      <FormLoadingOverlay
        visible={isSubmitting}
        message={t('form.saving', 'Saving study...')}
      />

      <RecordForm onSubmit={handleSubmit}>
        <FormErrorPopup error={formError} />
        <Stack gap="lg">
          <div>
            <Text fw={600}>{getStudyTitle(study, t)}</Text>
            <Text size="sm" c="dimmed">
              {t(
                'form.readOnlyNote',
                "The other study details come from the imported files and can't be edited."
              )}
            </Text>
          </div>

          <TextInput
            label={t('shared:fields.name', 'Name')}
            description={t(
              'form.nameHint',
              'Leave blank to use the name from the imported files.'
            )}
            value={formData.title}
            onChange={event =>
              onFieldChange('title', event.currentTarget.value)
            }
            placeholder={getStudyTitle({ ...study, title: null }, t)}
            maxLength={IMAGING_TITLE_MAX_LENGTH}
          />

          <Tabs value={activeTab} onChange={setActiveTab}>
            <Tabs.List>
              <Tabs.Tab
                value="details"
                leftSection={<IconInfoCircle size={16} />}
              >
                {t('shared:tabs.details', 'Details')}
              </Tabs.Tab>
              <RecordLinkTabButtons
                recordPath="imaging-studies"
                recordId={study.id}
                activeTab={activeTab}
                onSelectTab={setActiveTab}
              />
              <Tabs.Tab value="report" leftSection={<IconFileText size={16} />}>
                {t('fields.report', 'Report')}
              </Tabs.Tab>
              <Tabs.Tab value="notes" leftSection={<IconNotes size={16} />}>
                {t('shared:tabs.notes', 'Notes')}
              </Tabs.Tab>
            </Tabs.List>

            <Tabs.Panel value="details">
              <Box mt="md">
                <Grid>
                  <Grid.Col span={{ base: 12, sm: 6 }}>
                    <PractitionerSelectWithCreate
                      value={formData.practitioner_id || null}
                      onChange={value =>
                        onFieldChange('practitioner_id', value ?? '')
                      }
                      practitioners={practitioners}
                      label={t('fields.practitioner', 'Practitioner')}
                      placeholder={t(
                        'form.selectPractitioner',
                        'Select a practitioner'
                      )}
                    />
                  </Grid.Col>
                  <Grid.Col span={12}>
                    <TagsField
                      value={formData.tags}
                      onChange={(tags: string[]) => onFieldChange('tags', tags)}
                      placeholder={t('shared:fields.addTags', 'Add tags...')}
                    />
                  </Grid.Col>
                </Grid>
              </Box>
            </Tabs.Panel>

            <Tabs.Panel value="visits">
              <Box mt="md">
                {activeTab === 'visits' && (
                  <RecordVisitsTab
                    recordType="imaging-studies"
                    recordId={study.id}
                    description={linkPanelDescription('visits', 'imagingStudy')}
                    patientId={patientId}
                    navigate={navigate}
                  />
                )}
              </Box>
            </Tabs.Panel>

            {IMAGING_STUDY_LINK_KINDS.map(kind => (
              <Tabs.Panel key={kind} value={kind}>
                <Box mt="md">
                  {activeTab === kind && (
                    <RecordLinkCard
                      kind={kind}
                      recordPath="imaging-studies"
                      recordId={study.id}
                      description={linkPanelDescription(kind, 'imagingStudy')}
                      patientId={patientId}
                      navigate={navigate}
                    />
                  )}
                </Box>
              </Tabs.Panel>
            ))}

            <Tabs.Panel value="report">
              <Box mt="md">
                <Textarea
                  label={t('fields.report', 'Report')}
                  value={formData.report_text}
                  onChange={event =>
                    onFieldChange('report_text', event.currentTarget.value)
                  }
                  placeholder={t(
                    'form.reportPlaceholder',
                    'Paste the radiology report here'
                  )}
                  maxLength={IMAGING_REPORT_MAX_LENGTH}
                  autosize
                  minRows={6}
                  maxRows={20}
                />
              </Box>
            </Tabs.Panel>

            <Tabs.Panel value="notes">
              <Box mt="md">
                <NotesField
                  name="notes"
                  label={t('shared:tabs.notes', 'Notes')}
                  value={formData.notes}
                  onChange={event => onFieldChange('notes', event.target.value)}
                  placeholder={t(
                    'form.notesPlaceholder',
                    'Your notes about this study'
                  )}
                  maxLength={IMAGING_NOTES_MAX_LENGTH}
                />
              </Box>
            </Tabs.Panel>
          </Tabs>

          <Group justify="flex-end" gap="sm">
            <Button variant="default" onClick={onClose} disabled={isSubmitting}>
              {t('shared:fields.cancel', 'Cancel')}
            </Button>
            <SubmitButton loading={isSubmitting}>
              {t('form.save', 'Update Study')}
            </SubmitButton>
          </Group>
        </Stack>
      </RecordForm>
    </Modal>
  );
};

export default ImagingStudyFormWrapper;
