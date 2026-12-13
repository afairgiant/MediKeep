import { useState, useEffect } from 'react';
import {
  Modal,
  Tabs,
  Stack,
  Group,
  Text,
  Title,
  Badge,
  Box,
  SimpleGrid,
  Paper,
} from '@mantine/core';
import {
  IconInfoCircle,
  IconStethoscope,
  IconNotes,
  IconFileText,
} from '@tabler/icons-react';
import { useTranslation } from 'react-i18next';
import StatusBadge from '../StatusBadge';
import DocumentManagerWithProgress from '../../shared/DocumentManagerWithProgress';
import { useDateFormat } from '../../../hooks/useDateFormat';
import { useTagColors } from '../../../hooks/useTagColors';
import { ClickableTagBadge } from '../../common/ClickableTagBadge';
import { navigateToEntity } from '../../../utils/linkNavigation';
import logger from '../../../services/logger';
import RecordVisitsTab from '../../shared/RecordVisitsTab';
import RecordLinkCard from '../../shared/RecordLinkCard';
import RecordLinkPanels from '../../shared/RecordLinkPanels';
import { RECORD_OWNER_KINDS } from '../../../constants/injurySymptomLinks';
import RecordLinkTabButtons from '../../shared/RecordLinkTabButtons';
import { rememberEditTab } from '../../../utils/editTabHandoff';
import ViewModalFooter from '../../shared/ViewModalFooter';
import NotesView from '../../shared/NotesView';

const ProcedureViewModal = ({
  isOpen,
  onClose,
  procedure,
  onEdit,
  practitioners = [],
  navigate,
  onError,
  disableEdit = false,
  disableEditTooltip,
}) => {
  const { t } = useTranslation(['common', 'shared']);
  const { formatDate } = useDateFormat();
  const { getTagColor } = useTagColors();
  const [activeTab, setActiveTab] = useState('overview');

  // Reset tab when modal opens or procedure changes
  useEffect(() => {
    if (isOpen) {
      setActiveTab('overview');
    }
  }, [isOpen, procedure?.id]);

  const handleError = (error, context) => {
    logger.error('procedure_view_modal_error', {
      message: `Error in ProcedureViewModal during ${context}`,
      procedureId: procedure?.id,
      error: error.message,
      component: 'ProcedureViewModal',
    });

    if (onError) {
      onError(error);
    }
  };

  // The document manager shows its errors inside this dialog. They are only
  // logged here: passing them to onError would show them again on the page.
  const handleDocumentError = error => {
    logger.error('document_manager_error', {
      message: 'Document manager error in procedure view',
      procedureId: procedure?.id,
      error,
      component: 'ProcedureViewModal',
    });
  };

  const handleEditClick = () => {
    try {
      rememberEditTab('procedures', activeTab);
      onClose();
      onEdit(procedure);
    } catch (error) {
      handleError(error, 'edit_navigation');
    }
  };

  if (!isOpen || !procedure) {
    return null;
  }

  try {
    // Find practitioner for this procedure
    const practitioner = practitioners.find(
      p => p.id === procedure.practitioner_id
    );

    return (
      <Modal
        opened={isOpen}
        onClose={onClose}
        title={t('procedures.viewModal.title', 'Procedure Details')}
        size="xl"
        centered
        zIndex={2000}
      >
        <Stack gap="lg">
          {/* Header Card */}
          <Paper
            withBorder
            p="md"
            style={{ backgroundColor: 'var(--color-bg-secondary)' }}
          >
            <Group justify="space-between" align="center">
              <div>
                <Title order={3} mb="xs">
                  {procedure.procedure_name}
                </Title>
                <Group gap="xs">
                  {procedure.procedure_type && (
                    <Badge variant="light" color="blue" size="sm">
                      {procedure.procedure_type}
                    </Badge>
                  )}
                  <StatusBadge status={procedure.status} />
                </Group>
              </div>
              {procedure.date && (
                <Badge variant="light" color="gray" size="lg">
                  {formatDate(procedure.date)}
                </Badge>
              )}
            </Group>
          </Paper>

          <Tabs value={activeTab} onChange={setActiveTab}>
            <Tabs.List>
              <Tabs.Tab
                value="overview"
                leftSection={<IconInfoCircle size={16} />}
              >
                {t('shared:tabs.overview', 'Overview')}
              </Tabs.Tab>
              <Tabs.Tab
                value="clinical"
                leftSection={<IconStethoscope size={16} />}
              >
                {t('shared:tabs.clinicalDetails', 'Clinical Details')}
              </Tabs.Tab>
              <RecordLinkTabButtons
                recordPath="procedures"
                recordId={procedure.id}
                isViewMode
              />
              <Tabs.Tab
                value="documents"
                leftSection={<IconFileText size={16} />}
              >
                {t('shared:tabs.documents', 'Documents')}
              </Tabs.Tab>
              <Tabs.Tab value="notes" leftSection={<IconNotes size={16} />}>
                {t('shared:tabs.notes', 'Notes')}
              </Tabs.Tab>
            </Tabs.List>

            {/* Overview Tab */}
            <Tabs.Panel value="overview">
              <Box mt="md">
                <Stack gap="lg">
                  {/* Basic Information */}
                  <div>
                    <Title order={4} mb="sm">
                      {t('shared:labels.basicInformation', 'Basic Information')}
                    </Title>
                    <SimpleGrid cols={{ base: 1, sm: 2 }} spacing="md">
                      <Stack gap="xs">
                        <Text fw={500} size="sm" c="dimmed">
                          {t('shared:fields.procedureName', 'Procedure Name')}
                        </Text>
                        <Text size="sm">{procedure.procedure_name}</Text>
                      </Stack>
                      <Stack gap="xs">
                        <Text fw={500} size="sm" c="dimmed">
                          {t('shared:fields.procedureType', 'Procedure Type')}
                        </Text>
                        <Text
                          size="sm"
                          c={procedure.procedure_type ? 'inherit' : 'dimmed'}
                        >
                          {procedure.procedure_type ||
                            t('shared:labels.notSpecified', 'Not specified')}
                        </Text>
                      </Stack>
                      <Stack gap="xs">
                        <Text fw={500} size="sm" c="dimmed">
                          {t('shared:fields.procedureCode', 'Procedure Code')}
                        </Text>
                        <Text
                          size="sm"
                          c={procedure.procedure_code ? 'inherit' : 'dimmed'}
                        >
                          {procedure.procedure_code ||
                            t('shared:labels.notSpecified', 'Not specified')}
                        </Text>
                      </Stack>
                      <Stack gap="xs">
                        <Text fw={500} size="sm" c="dimmed">
                          {t('shared:labels.date', 'Date')}
                        </Text>
                        <Text
                          size="sm"
                          c={procedure.date ? 'inherit' : 'dimmed'}
                        >
                          {procedure.date
                            ? formatDate(procedure.date)
                            : t('shared:labels.notSpecified', 'Not specified')}
                        </Text>
                      </Stack>
                      <Stack gap="xs">
                        <Text fw={500} size="sm" c="dimmed">
                          {t('shared:fields.status', 'Status')}
                        </Text>
                        <StatusBadge status={procedure.status} />
                      </Stack>
                      <Stack gap="xs">
                        <Text fw={500} size="sm" c="dimmed">
                          {t('shared:fields.outcome', 'Outcome')}
                        </Text>
                        {procedure.outcome ? (
                          <StatusBadge status={procedure.outcome} />
                        ) : (
                          <Text size="sm" c="dimmed">
                            {t('shared:labels.notSpecified', 'Not specified')}
                          </Text>
                        )}
                      </Stack>
                      <Stack gap="xs">
                        <Text fw={500} size="sm" c="dimmed">
                          {t('shared:labels.setting', 'Setting')}
                        </Text>
                        <Text
                          size="sm"
                          c={procedure.procedure_setting ? 'inherit' : 'dimmed'}
                        >
                          {procedure.procedure_setting ||
                            t('shared:labels.notSpecified', 'Not specified')}
                        </Text>
                      </Stack>
                      <Stack gap="xs">
                        <Text fw={500} size="sm" c="dimmed">
                          {t('shared:labels.duration', 'Duration')}
                        </Text>
                        <Text
                          size="sm"
                          c={
                            procedure.procedure_duration ? 'inherit' : 'dimmed'
                          }
                        >
                          {procedure.procedure_duration
                            ? t(
                                'shared:labels.minutesMinutes',
                                '{{minutes}} minutes',
                                { minutes: procedure.procedure_duration }
                              )
                            : t('shared:labels.notSpecified', 'Not specified')}
                        </Text>
                      </Stack>
                      <Stack gap="xs">
                        <Text fw={500} size="sm" c="dimmed">
                          {t('shared:labels.facility', 'Facility')}
                        </Text>
                        <Text
                          size="sm"
                          c={procedure.facility ? 'inherit' : 'dimmed'}
                        >
                          {procedure.facility ||
                            t('shared:labels.notSpecified', 'Not specified')}
                        </Text>
                      </Stack>
                    </SimpleGrid>
                  </div>

                  {/* Practitioner Information */}
                  <div>
                    <Title order={4} mb="sm">
                      {t('shared:fields.practitioner', 'Practitioner')}
                    </Title>
                    <SimpleGrid cols={{ base: 1, sm: 2 }} spacing="md">
                      <Stack gap="xs">
                        <Text fw={500} size="sm" c="dimmed">
                          {t('shared:labels.doctor', 'Doctor')}
                        </Text>
                        {procedure.practitioner_id ? (
                          <Text
                            size="sm"
                            fw={600}
                            c="blue"
                            style={{
                              cursor: 'pointer',
                              textDecoration: 'underline',
                            }}
                            onClick={() =>
                              navigateToEntity(
                                'practitioner',
                                procedure.practitioner_id,
                                navigate
                              )
                            }
                            title={t(
                              'shared:labels.viewPractitionerDetails',
                              'View practitioner details'
                            )}
                          >
                            {practitioner?.name ||
                              t(
                                'shared:labels.practitionerId',
                                'Practitioner ID: {{id}}',
                                { id: procedure.practitioner_id }
                              )}
                          </Text>
                        ) : (
                          <Text size="sm" c="dimmed">
                            {t('shared:labels.notSpecified', 'Not specified')}
                          </Text>
                        )}
                      </Stack>
                      <Stack gap="xs">
                        <Text fw={500} size="sm" c="dimmed">
                          {t('shared:labels.specialty', 'Specialty')}
                        </Text>
                        <Text
                          size="sm"
                          c={practitioner?.specialty ? 'inherit' : 'dimmed'}
                        >
                          {practitioner?.specialty ||
                            t('shared:labels.notSpecified', 'Not specified')}
                        </Text>
                      </Stack>
                    </SimpleGrid>
                  </div>

                  {/* Description */}
                  <div>
                    <Title order={4} mb="sm">
                      {t('shared:labels.description', 'Description')}
                    </Title>
                    <NotesView
                      value={procedure.description}
                      emptyText={t(
                        'procedures.viewModal.noDescription',
                        'No description available'
                      )}
                    />
                  </div>

                  {/* Tags Section */}
                  {procedure.tags && procedure.tags.length > 0 && (
                    <div>
                      <Title order={4} mb="sm">
                        {t('shared:labels.tags', 'Tags')}
                      </Title>
                      <Group gap="xs">
                        {procedure.tags.map((tag, index) => (
                          <ClickableTagBadge
                            key={index}
                            tag={tag}
                            color={getTagColor(tag)}
                          />
                        ))}
                      </Group>
                    </div>
                  )}
                </Stack>
              </Box>
            </Tabs.Panel>

            {/* Clinical Details Tab */}
            <Tabs.Panel value="clinical">
              <Box mt="md">
                <Stack gap="lg">
                  {/* Anesthesia Information */}
                  <div>
                    <Title order={4} mb="sm">
                      {t(
                        'procedures.viewModal.anesthesiaInfo',
                        'Anesthesia Information'
                      )}
                    </Title>
                    <SimpleGrid cols={{ base: 1, sm: 2 }} spacing="md">
                      <Stack gap="xs">
                        <Text fw={500} size="sm" c="dimmed">
                          {t('shared:fields.anesthesiaType', 'Anesthesia Type')}
                        </Text>
                        <Text
                          size="sm"
                          c={procedure.anesthesia_type ? 'inherit' : 'dimmed'}
                        >
                          {procedure.anesthesia_type ||
                            t('shared:labels.notSpecified', 'Not specified')}
                        </Text>
                      </Stack>
                      <Stack gap="xs" style={{ gridColumn: '1 / -1' }}>
                        <Text fw={500} size="sm" c="dimmed">
                          {t(
                            'shared:fields.anesthesiaNotes',
                            'Anesthesia Notes'
                          )}
                        </Text>
                        <NotesView
                          value={procedure.anesthesia_notes}
                          emptyText={t(
                            'procedures.viewModal.noAnesthesiaNotes',
                            'No anesthesia notes available'
                          )}
                        />
                      </Stack>
                    </SimpleGrid>
                  </div>

                  {/* Complications */}
                  <div>
                    <Title order={4} mb="sm">
                      {t('shared:fields.complications', 'Complications')}
                    </Title>
                    <NotesView
                      value={procedure.procedure_complications}
                      emptyText={t(
                        'procedures.viewModal.noComplications',
                        'No complications reported'
                      )}
                      c="#d63384"
                    />
                  </div>
                </Stack>
              </Box>
            </Tabs.Panel>

            {/* Visits Tab */}
            <Tabs.Panel value="visits">
              <Box mt="md">
                {activeTab === 'visits' && (
                  <RecordVisitsTab
                    recordType="procedures"
                    recordId={procedure.id}
                    isViewMode
                    navigate={navigate}
                  />
                )}
              </Box>
            </Tabs.Panel>

            {/* Lab Results Tab */}
            <Tabs.Panel value="labResults">
              <Box mt="md">
                {activeTab === 'labResults' && (
                  <RecordLinkCard
                    kind="labResults"
                    recordPath="procedures"
                    recordId={procedure.id}
                    isViewMode
                    navigate={navigate}
                  />
                )}
              </Box>
            </Tabs.Panel>

            {/* Imaging Studies Tab */}
            <Tabs.Panel value="imagingStudies">
              <Box mt="md">
                {activeTab === 'imagingStudies' && (
                  <RecordLinkCard
                    kind="imagingStudies"
                    recordPath="procedures"
                    recordId={procedure.id}
                    isViewMode
                    navigate={navigate}
                  />
                )}
              </Box>
            </Tabs.Panel>

            {/* Injuries and Symptoms Tabs */}
            <RecordLinkPanels
              kinds={RECORD_OWNER_KINDS.procedures}
              recordPath="procedures"
              record="procedure"
              recordId={procedure.id}
              activeTab={activeTab}
              isViewMode
              navigate={navigate}
            />

            {/* Notes Tab */}
            <Tabs.Panel value="notes">
              <Box mt="md">
                <Stack gap="lg">
                  <div>
                    <Title order={4} mb="sm">
                      {t('shared:labels.clinicalNotes', 'Clinical Notes')}
                    </Title>
                    <NotesView
                      value={procedure.notes}
                      emptyText={t(
                        'procedures.viewModal.noClinicalNotes',
                        'No clinical notes available'
                      )}
                    />
                  </div>
                </Stack>
              </Box>
            </Tabs.Panel>

            {/* Documents Tab */}
            <Tabs.Panel value="documents">
              <Box mt="md">
                <DocumentManagerWithProgress
                  entityType="procedure"
                  entityId={procedure.id}
                  mode="view"
                  onError={handleDocumentError}
                />
              </Box>
            </Tabs.Panel>
          </Tabs>

          <ViewModalFooter
            onClose={onClose}
            onEdit={handleEditClick}
            disableEdit={disableEdit}
            disableEditTooltip={disableEditTooltip}
          />
        </Stack>
      </Modal>
    );
  } catch (error) {
    handleError(error, 'render');
    return null;
  }
};

export default ProcedureViewModal;
