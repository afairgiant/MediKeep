import { useState, useEffect } from 'react';
import { useTranslation } from 'react-i18next';
import {
  Modal,
  Tabs,
  Stack,
  Group,
  Text,
  Badge,
  Box,
  SimpleGrid,
  Title,
  Paper,
} from '@mantine/core';
import {
  IconInfoCircle,
  IconStethoscope,
  IconNotes,
  IconFileText,
} from '@tabler/icons-react';
import { useDateFormat } from '../../../hooks/useDateFormat';
import { useTagColors } from '../../../hooks/useTagColors';
import StatusBadge from '../StatusBadge';
import { ClickableTagBadge } from '../../common/ClickableTagBadge';
import DocumentManagerWithProgress from '../../shared/DocumentManagerWithProgress';
import RecordLinkCard from '../../shared/RecordLinkCard';
import RecordLinkPanels from '../../shared/RecordLinkPanels';
import { RECORD_OWNER_KINDS } from '../../../constants/injurySymptomLinks';
import RecordLinkTabButtons from '../../shared/RecordLinkTabButtons';
import RecordVisitsTab from '../../shared/RecordVisitsTab';
import { rememberEditTab } from '../../../utils/editTabHandoff';
import ViewModalFooter from '../../shared/ViewModalFooter';
import NotesView from '../../shared/NotesView';

const ConditionViewModal = ({
  isOpen,
  onClose,
  condition,
  onEdit,
  practitioners = [],
  onPractitionerClick,
  navigate,
  disableEdit = false,
  disableEditTooltip,
}) => {
  const { t } = useTranslation(['common', 'shared']);
  const { formatDate } = useDateFormat();
  const { getTagColor } = useTagColors();
  const [activeTab, setActiveTab] = useState('overview');

  // Reset tab when modal opens or condition changes
  useEffect(() => {
    if (isOpen) {
      setActiveTab('overview');
    }
  }, [isOpen, condition?.id]);

  if (!isOpen || !condition) return null;

  // Helper function to get practitioner name from ID
  const getPractitionerName = practitionerId => {
    if (!practitionerId || !practitioners || practitioners.length === 0) {
      return null;
    }
    const practitioner = practitioners.find(p => p.id === practitionerId);
    return practitioner
      ? practitioner.name ||
          `${practitioner.first_name || ''} ${practitioner.last_name || ''}`.trim()
      : null;
  };

  const handlePractitionerClick = practitionerId => {
    if (onPractitionerClick) {
      onPractitionerClick(practitionerId);
    }
  };

  const handleEdit = () => {
    rememberEditTab('conditions', activeTab);
    onEdit(condition);
    onClose();
  };

  const getSeverityColor = severity => {
    switch (severity) {
      case 'life-threatening':
        return 'red';
      case 'severe':
        return 'orange';
      case 'moderate':
        return 'yellow';
      case 'mild':
        return 'blue';
      default:
        return 'gray';
    }
  };

  // Helper function to calculate condition duration
  const getConditionDuration = (onsetDate, endDate, status) => {
    if (!onsetDate) return null;

    const onset = new Date(onsetDate);
    const endPoint = endDate ? new Date(endDate) : new Date();
    const diffTime = Math.abs(endPoint - onset);
    const diffDays = Math.ceil(diffTime / (1000 * 60 * 60 * 24));

    let duration;
    if (diffDays < 30) {
      duration = `${diffDays} day${diffDays === 1 ? '' : 's'}`;
    } else if (diffDays < 365) {
      const months = Math.floor(diffDays / 30);
      duration = `${months} month${months === 1 ? '' : 's'}`;
    } else {
      const years = Math.floor(diffDays / 365);
      duration = `${years} year${years === 1 ? '' : 's'}`;
    }

    if (endDate || status === 'resolved' || status === 'inactive') {
      return t('conditions.card.durationEnded', '{{duration}} (ended)', {
        duration,
      });
    } else {
      return t('conditions.card.durationOngoing', '{{duration}} (ongoing)', {
        duration,
      });
    }
  };

  return (
    <Modal
      opened={isOpen}
      onClose={onClose}
      title={t('conditions.modal.title', 'Condition Details')}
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
                {condition.diagnosis || condition.condition_name}
              </Title>
              <Group gap="xs">
                <StatusBadge status={condition.status} />
              </Group>
            </div>
            {condition.severity && (
              <Badge
                color={getSeverityColor(condition.severity)}
                variant="filled"
                size="lg"
              >
                {condition.severity}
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
              recordPath="conditions"
              recordId={condition.id}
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
                        {t('shared:labels.diagnosis', 'Diagnosis')}
                      </Text>
                      <Text
                        size="sm"
                        c={condition.diagnosis ? 'inherit' : 'dimmed'}
                      >
                        {condition.diagnosis ||
                          t('shared:labels.notSpecified', 'Not specified')}
                      </Text>
                    </Stack>
                    <Stack gap="xs">
                      <Text fw={500} size="sm" c="dimmed">
                        {t('shared:fields.conditionName', 'Condition Name')}
                      </Text>
                      <Text
                        size="sm"
                        c={condition.condition_name ? 'inherit' : 'dimmed'}
                      >
                        {condition.condition_name ||
                          t('shared:labels.notSpecified', 'Not specified')}
                      </Text>
                    </Stack>
                    <Stack gap="xs">
                      <Text fw={500} size="sm" c="dimmed">
                        {t('shared:fields.severity', 'Severity')}
                      </Text>
                      <Badge
                        color={
                          condition.severity
                            ? getSeverityColor(condition.severity)
                            : 'gray'
                        }
                        variant={condition.severity ? 'filled' : 'light'}
                        size="sm"
                      >
                        {condition.severity ||
                          t('shared:labels.notSpecified', 'Not specified')}
                      </Badge>
                    </Stack>
                    <Stack gap="xs">
                      <Text fw={500} size="sm" c="dimmed">
                        {t('shared:fields.status', 'Status')}
                      </Text>
                      <StatusBadge status={condition.status} />
                    </Stack>
                  </SimpleGrid>
                </div>

                {/* Timeline */}
                <div>
                  <Title order={4} mb="sm">
                    {t('shared:labels.timeline', 'Timeline')}
                  </Title>
                  <SimpleGrid cols={{ base: 1, sm: 2 }} spacing="md">
                    <Stack gap="xs">
                      <Text fw={500} size="sm" c="dimmed">
                        {t('conditions.modal.labels.onsetDate', 'Onset Date')}
                      </Text>
                      <Text
                        size="sm"
                        c={condition.onset_date ? 'inherit' : 'dimmed'}
                      >
                        {condition.onset_date
                          ? formatDate(condition.onset_date)
                          : t('shared:labels.notSpecified', 'Not specified')}
                      </Text>
                    </Stack>
                    <Stack gap="xs">
                      <Text fw={500} size="sm" c="dimmed">
                        {t('conditions.modal.labels.endDate', 'End Date')}
                      </Text>
                      <Text
                        size="sm"
                        c={condition.end_date ? 'inherit' : 'dimmed'}
                      >
                        {condition.end_date
                          ? formatDate(condition.end_date)
                          : t('shared:labels.notSpecified', 'Not specified')}
                      </Text>
                    </Stack>
                    {condition.onset_date && (
                      <Stack gap="xs">
                        <Text fw={500} size="sm" c="dimmed">
                          {t('shared:labels.duration', 'Duration')}
                        </Text>
                        <Text size="sm">
                          {getConditionDuration(
                            condition.onset_date,
                            condition.end_date,
                            condition.status
                          )}
                        </Text>
                      </Stack>
                    )}
                  </SimpleGrid>
                </div>

                {/* Practitioner */}
                <div>
                  <Title order={4} mb="sm">
                    {t('shared:fields.practitioner', 'Practitioner')}
                  </Title>
                  <Stack gap="xs">
                    {condition.practitioner_id ? (
                      <Text
                        size="sm"
                        fw={600}
                        style={{
                          cursor: 'pointer',
                          color: 'var(--mantine-color-blue-6)',
                          textDecoration: 'underline',
                        }}
                        onClick={() =>
                          handlePractitionerClick(condition.practitioner_id)
                        }
                      >
                        {condition.practitioner?.name ||
                          getPractitionerName(condition.practitioner_id) ||
                          `Practitioner #${condition.practitioner_id}`}
                      </Text>
                    ) : (
                      <Text size="sm" c="dimmed">
                        {t(
                          'shared:labels.noPractitionerAssigned',
                          'No practitioner assigned'
                        )}
                      </Text>
                    )}
                  </Stack>
                </div>

                {/* Tags Section */}
                {condition.tags && condition.tags.length > 0 && (
                  <div>
                    <Title order={4} mb="sm">
                      {t('shared:labels.tags', 'Tags')}
                    </Title>
                    <Group gap="xs">
                      {condition.tags.map((tag, index) => (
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
                {/* Medical Codes */}
                <div>
                  <Title order={4} mb="sm">
                    {t(
                      'conditions.modal.sections.medicalCodes',
                      'Medical Codes'
                    )}
                  </Title>
                  <SimpleGrid cols={{ base: 1, sm: 2 }} spacing="md">
                    <Stack gap="xs">
                      <Text fw={500} size="sm" c="dimmed">
                        {t('shared:fields.icd10Code', 'ICD-10 Code')}
                      </Text>
                      <Text
                        size="sm"
                        c={condition.icd10_code ? 'inherit' : 'dimmed'}
                      >
                        {condition.icd10_code ||
                          t('shared:labels.notSpecified', 'Not specified')}
                      </Text>
                    </Stack>
                    <Stack gap="xs">
                      <Text fw={500} size="sm" c="dimmed">
                        {t('shared:fields.snomedCode', 'SNOMED Code')}
                      </Text>
                      <Text
                        size="sm"
                        c={condition.snomed_code ? 'inherit' : 'dimmed'}
                      >
                        {condition.snomed_code ||
                          t('shared:labels.notSpecified', 'Not specified')}
                      </Text>
                    </Stack>
                    <Stack gap="xs" style={{ gridColumn: '1 / -1' }}>
                      <Text fw={500} size="sm" c="dimmed">
                        {t('shared:fields.codeDescription', 'Code Description')}
                      </Text>
                      <Text
                        size="sm"
                        c={condition.code_description ? 'inherit' : 'dimmed'}
                      >
                        {condition.code_description ||
                          t('shared:labels.notSpecified', 'Not specified')}
                      </Text>
                    </Stack>
                  </SimpleGrid>
                </div>
              </Stack>
            </Box>
          </Tabs.Panel>

          {/* Visits Tab */}
          <Tabs.Panel value="visits">
            <Box mt="md">
              {activeTab === 'visits' && (
                <RecordVisitsTab
                  recordType="conditions"
                  recordId={condition.id}
                  isViewMode
                  navigate={navigate}
                />
              )}
            </Box>
          </Tabs.Panel>

          {/* Injuries and Symptoms Tabs */}
          <RecordLinkPanels
            kinds={RECORD_OWNER_KINDS.conditions}
            recordPath="conditions"
            record="condition"
            recordId={condition.id}
            activeTab={activeTab}
            isViewMode
            navigate={navigate}
          />

          {/* Notes Tab */}
          <Tabs.Panel value="notes">
            <Box mt="md">
              <Stack gap="lg">
                {/* Clinical Notes */}
                <div>
                  <Title order={4} mb="sm">
                    {t('shared:labels.clinicalNotes', 'Clinical Notes')}
                  </Title>
                  <NotesView
                    value={condition.notes}
                    emptyText={t(
                      'conditions.modal.noNotesAvailable',
                      'No clinical notes available'
                    )}
                  />
                </div>
              </Stack>
            </Box>
          </Tabs.Panel>

          {/* Medications Tab */}
          <Tabs.Panel value="medications">
            <Box mt="md">
              {activeTab === 'medications' && (
                <RecordLinkCard
                  kind="medications"
                  recordPath="conditions"
                  recordId={condition.id}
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
                  recordPath="conditions"
                  recordId={condition.id}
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
                  recordPath="conditions"
                  recordId={condition.id}
                  isViewMode
                  navigate={navigate}
                />
              )}
            </Box>
          </Tabs.Panel>

          {/* Documents Tab */}
          <Tabs.Panel value="documents">
            <Box mt="md">
              <DocumentManagerWithProgress
                entityType="condition"
                entityId={condition.id}
              />
            </Box>
          </Tabs.Panel>
        </Tabs>

        <ViewModalFooter
          onClose={onClose}
          onEdit={handleEdit}
          disableEdit={disableEdit}
          disableEditTooltip={disableEditTooltip}
        />
      </Stack>
    </Modal>
  );
};

export default ConditionViewModal;
