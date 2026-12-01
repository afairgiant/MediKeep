import { useState } from 'react';
import type { ComponentType, FormEvent, ReactNode } from 'react';
import {
  Alert,
  Box,
  Button,
  Grid,
  Group,
  Modal,
  Select,
  Stack,
  Tabs,
  Text,
  TextInput,
  Textarea,
} from '@mantine/core';
import { IconFileText, IconLink, IconNotes } from '@tabler/icons-react';
import { useTranslation } from 'react-i18next';
import FormLoadingOverlay from '../../shared/FormLoadingOverlay';
import FormErrorPopup from '../../shared/FormErrorPopup';
import NotesField from '../../shared/NotesField';
import RecordForm from '../../shared/RecordForm';
import SubmitButtonJs from '../../shared/SubmitButton';
import TagsField from '../../shared/TagsField';
import PractitionerSelectWithCreate from '../practitioners/PractitionerSelectWithCreate';
import logger from '../../../services/logger';
import {
  IMAGING_NOTES_MAX_LENGTH,
  IMAGING_REPORT_MAX_LENGTH,
  IMAGING_TITLE_MAX_LENGTH,
  getStudyTitle,
} from '../../../constants/imagingConstants';
import type {
  ImagingStudy,
  ImagingStudyFormData,
  LinkOption,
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
  procedureOptions?: LinkOption[];
  encounterOptions?: LinkOption[];
  practitioners?: Practitioner[];
  linksLoading?: boolean;
  linksFailed?: boolean;
  formError?: string | null;
}

// SubmitButton is untyped JS; this declares the props this form passes
const SubmitButton = SubmitButtonJs as unknown as ComponentType<{
  loading: boolean;
  children: ReactNode;
}>;

const COMBOBOX_PROPS = { withinPortal: true, zIndex: 3000 };

const ImagingStudyFormWrapper = ({
  isOpen,
  onClose,
  study,
  formData,
  onFieldChange,
  onSubmit,
  procedureOptions = [],
  encounterOptions = [],
  practitioners = [],
  linksLoading = false,
  linksFailed = false,
  formError = null,
}: ImagingStudyFormWrapperProps) => {
  const { t } = useTranslation(['imaging', 'shared']);
  const [isSubmitting, setIsSubmitting] = useState(false);

  if (!isOpen || !study) return null;

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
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

  const linkSelect = (
    field: 'procedure_id' | 'encounter_id',
    label: string,
    placeholder: string,
    options: LinkOption[]
  ) => (
    <Select
      label={label}
      placeholder={
        linksLoading ? t('form.loadingOptions', 'Loading...') : placeholder
      }
      disabled={linksLoading}
      data={options}
      value={formData[field] || null}
      onChange={value => onFieldChange(field, value ?? '')}
      searchable
      clearable
      nothingFoundMessage={t('form.noMatches', 'No matches')}
      comboboxProps={COMBOBOX_PROPS}
    />
  );

  return (
    <Modal
      opened={isOpen}
      onClose={onClose}
      title={t('form.title', 'Edit Imaging Study')}
      size="xl"
      centered
      zIndex={2000}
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

          <Tabs defaultValue="links">
            <Tabs.List>
              <Tabs.Tab value="links" leftSection={<IconLink size={16} />}>
                {t('view.linkedRecords', 'Linked Records')}
              </Tabs.Tab>
              <Tabs.Tab value="report" leftSection={<IconFileText size={16} />}>
                {t('fields.report', 'Report')}
              </Tabs.Tab>
              <Tabs.Tab value="notes" leftSection={<IconNotes size={16} />}>
                {t('shared:tabs.notes', 'Notes')}
              </Tabs.Tab>
            </Tabs.List>

            <Tabs.Panel value="links">
              <Box mt="md">
                {linksFailed && (
                  <Alert color="red" variant="light" mb="md">
                    {t(
                      'form.linksError',
                      'Your procedures and visits could not be loaded. Close and reopen the study to try again.'
                    )}
                  </Alert>
                )}
                <Grid>
                  <Grid.Col span={{ base: 12, sm: 6 }}>
                    {linkSelect(
                      'procedure_id',
                      t('fields.procedure', 'Procedure'),
                      t('form.selectProcedure', 'Select a procedure'),
                      procedureOptions
                    )}
                  </Grid.Col>
                  <Grid.Col span={{ base: 12, sm: 6 }}>
                    {linkSelect(
                      'encounter_id',
                      t('fields.visit', 'Visit'),
                      t('form.selectVisit', 'Select a visit'),
                      encounterOptions
                    )}
                  </Grid.Col>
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
