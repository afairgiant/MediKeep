import { useState, useEffect, useCallback } from 'react';
import {
  Modal,
  Stack,
  Group,
  Text,
  Badge,
  Button,
  Divider,
  Grid,
  Card,
  Title,
  Anchor,
  Paper,
  Skeleton,
} from '@mantine/core';
import { IconEdit, IconStar, IconBuilding } from '@tabler/icons-react';
import { useTranslation } from 'react-i18next';
import apiService from '../../../services/api';
import logger from '../../../services/logger';
import PracticeEditModal from './PracticeEditModal';
import FieldLabel from '../../shared/FieldLabel';
import ViewModalFooter from '../../shared/ViewModalFooter';
import NotesView from '../../shared/NotesView';

const PractitionerViewModal = ({
  isOpen,
  onClose,
  practitioner,
  onEdit,
  navigate: _navigate,
}) => {
  const { t } = useTranslation(['common', 'shared']);
  const [practiceDetails, setPracticeDetails] = useState(null);
  const [isLoadingPractice, setIsLoadingPractice] = useState(false);
  const [showPracticeEditModal, setShowPracticeEditModal] = useState(false);

  const fetchPracticeDetails = useCallback(async practiceId => {
    setIsLoadingPractice(true);
    try {
      const data = await apiService.getPractice(practiceId);
      setPracticeDetails(data);
    } catch (error) {
      logger.error(
        'practice_details_load_failed',
        'Failed to load practice details',
        {
          component: 'PractitionerViewModal',
          practiceId,
          error: error.message,
        }
      );
      setPracticeDetails(null);
    } finally {
      setIsLoadingPractice(false);
    }
  }, []);

  useEffect(() => {
    if (isOpen && practitioner?.practice_id) {
      fetchPracticeDetails(practitioner.practice_id);
    } else {
      setPracticeDetails(null);
    }
  }, [isOpen, practitioner?.practice_id, fetchPracticeDetails]);

  if (!isOpen || !practitioner) return null;

  const handleEdit = () => {
    onEdit(practitioner);
    onClose();
  };

  const handlePracticeSaved = () => {
    if (practitioner.practice_id) {
      fetchPracticeDetails(practitioner.practice_id);
    }
  };

  const getSpecialtyColor = specialty => {
    const specialtyColors = {
      Cardiology: 'red',
      'Emergency Medicine': 'red',
      'Family Medicine': 'green',
      'Internal Medicine': 'green',
      Pediatrics: 'blue',
      Surgery: 'orange',
      'General Surgery': 'orange',
      Psychiatry: 'purple',
      Neurology: 'yellow',
    };

    return specialtyColors[specialty] || 'gray';
  };

  const notSpecified = t('shared:labels.notSpecified', 'Not specified');

  return (
    <Modal
      opened={isOpen}
      onClose={onClose}
      title={t('practitioners.viewModal.title', 'Practitioner Details')}
      size="lg"
      centered
      zIndex={2000}
      styles={{
        body: {
          maxHeight: 'calc(100vh - 200px)',
          overflowY: 'auto',
        },
      }}
    >
      <Stack gap="md">
        {/* Header Card */}
        <Paper
          withBorder
          p="md"
          style={{ backgroundColor: 'var(--color-bg-secondary)' }}
        >
          <Group justify="space-between" align="center">
            <div>
              <Title order={3} mb="xs">
                {practitioner.name}
              </Title>
              <Group gap="xs">
                {practitioner.specialty && (
                  <Badge
                    color={getSpecialtyColor(practitioner.specialty)}
                    variant="light"
                    size="sm"
                  >
                    {practitioner.specialty}
                  </Badge>
                )}
                {(practitioner.practice_name || practitioner.practice) && (
                  <Badge variant="light" color="gray" size="sm">
                    {practitioner.practice_name || practitioner.practice}
                  </Badge>
                )}
              </Group>
            </div>
            {practitioner.rating !== null &&
              practitioner.rating !== undefined && (
                <Badge
                  variant="filled"
                  color="yellow"
                  size="lg"
                  leftSection={<IconStar size={14} />}
                >
                  {practitioner.rating}/5
                </Badge>
              )}
          </Group>
        </Paper>

        <Card withBorder p="md">
          <Stack gap="sm">
            <Title order={4}>
              {t(
                'practitioners.viewModal.practitionerContact',
                'PRACTITIONER CONTACT'
              )}
            </Title>
            <Divider />
            <Grid>
              <Grid.Col span={{ base: 12, sm: 6 }}>
                <Stack gap={2}>
                  <FieldLabel>
                    {t('shared:labels.practice', 'Practice')}
                  </FieldLabel>
                  <Text
                    size="sm"
                    c={
                      practitioner.practice_name || practitioner.practice
                        ? 'inherit'
                        : 'dimmed'
                    }
                  >
                    {practitioner.practice_name ||
                      practitioner.practice ||
                      notSpecified}
                  </Text>
                </Stack>
              </Grid.Col>
              <Grid.Col span={{ base: 12, sm: 6 }}>
                <Stack gap={2}>
                  <FieldLabel>
                    {t('shared:labels.specialty', 'Specialty')}
                  </FieldLabel>
                  <Text
                    size="sm"
                    c={practitioner.specialty ? 'inherit' : 'dimmed'}
                  >
                    {practitioner.specialty || notSpecified}
                  </Text>
                </Stack>
              </Grid.Col>
              <Grid.Col span={{ base: 12, sm: 6 }}>
                <Stack gap={2}>
                  <FieldLabel>{t('shared:labels.phone', 'Phone')}</FieldLabel>
                  <Text
                    size="sm"
                    c={practitioner.phone_number ? 'inherit' : 'dimmed'}
                  >
                    {practitioner.phone_number || notSpecified}
                  </Text>
                </Stack>
              </Grid.Col>
              <Grid.Col span={{ base: 12, sm: 6 }}>
                <Stack gap={2}>
                  <FieldLabel>{t('shared:labels.email', 'Email')}</FieldLabel>
                  <Text size="sm" c={practitioner.email ? 'inherit' : 'dimmed'}>
                    {practitioner.email ? (
                      <Anchor
                        href={`mailto:${practitioner.email}`}
                        size="sm"
                        c="blue"
                      >
                        {practitioner.email}
                      </Anchor>
                    ) : (
                      notSpecified
                    )}
                  </Text>
                </Stack>
              </Grid.Col>
              <Grid.Col span={{ base: 12, sm: 6 }}>
                <Stack gap={2}>
                  <FieldLabel>
                    {t('shared:labels.website', 'Website')}
                  </FieldLabel>
                  <Text
                    size="sm"
                    c={practitioner.website ? 'inherit' : 'dimmed'}
                  >
                    {practitioner.website ? (
                      <Anchor
                        href={practitioner.website}
                        target="_blank"
                        rel="noopener noreferrer"
                        size="sm"
                        c="blue"
                      >
                        {practitioner.website.replace(/^https?:\/\//, '')}
                      </Anchor>
                    ) : (
                      notSpecified
                    )}
                  </Text>
                </Stack>
              </Grid.Col>
              <Grid.Col span={{ base: 12, sm: 6 }}>
                <Stack gap={2}>
                  <FieldLabel>{t('shared:labels.rating', 'Rating')}</FieldLabel>
                  <Text
                    size="sm"
                    c={
                      practitioner.rating !== null &&
                      practitioner.rating !== undefined
                        ? 'inherit'
                        : 'dimmed'
                    }
                  >
                    {practitioner.rating !== null &&
                    practitioner.rating !== undefined ? (
                      <Group gap="xs">
                        <IconStar
                          size={16}
                          color="var(--mantine-color-yellow-6)"
                          fill="var(--mantine-color-yellow-6)"
                        />
                        <Text size="sm" fw={500}>
                          {practitioner.rating}/5
                        </Text>
                      </Group>
                    ) : (
                      notSpecified
                    )}
                  </Text>
                </Stack>
              </Grid.Col>
            </Grid>
          </Stack>
        </Card>

        {/* Practice Details Section */}
        {practitioner.practice_id && (
          <Card withBorder p="md">
            <Stack gap="sm">
              <Group justify="space-between" align="center">
                <Group gap="xs">
                  <IconBuilding size={16} color="var(--mantine-color-dimmed)" />
                  <Title order={4}>
                    {t(
                      'practitioners.viewModal.practiceDetails',
                      'PRACTICE DETAILS'
                    )}
                  </Title>
                </Group>
                {practiceDetails && (
                  <Button
                    variant="light"
                    size="xs"
                    leftSection={<IconEdit size={14} />}
                    onClick={() => setShowPracticeEditModal(true)}
                  >
                    {t('practitioners.viewModal.editPractice', 'Edit Practice')}
                  </Button>
                )}
              </Group>
              <Divider />

              {isLoadingPractice ? (
                <Stack gap="xs">
                  <Skeleton height={16} width="60%" />
                  <Skeleton height={16} width="45%" />
                  <Skeleton height={16} width="70%" />
                </Stack>
              ) : practiceDetails ? (
                <Stack gap="sm">
                  {/* Phone & Fax row */}
                  <Grid>
                    <Grid.Col span={{ base: 12, sm: 6 }}>
                      <Stack gap={2}>
                        <FieldLabel>
                          {t('shared:labels.phone', 'Phone')}
                        </FieldLabel>
                        <Text
                          size="sm"
                          c={
                            practiceDetails.phone_number ? 'inherit' : 'dimmed'
                          }
                        >
                          {practiceDetails.phone_number || notSpecified}
                        </Text>
                      </Stack>
                    </Grid.Col>
                    <Grid.Col span={{ base: 12, sm: 6 }}>
                      <Stack gap={2}>
                        <FieldLabel>
                          {t('practitioners.viewModal.practiceFax', 'Fax')}
                        </FieldLabel>
                        <Text
                          size="sm"
                          c={practiceDetails.fax_number ? 'inherit' : 'dimmed'}
                        >
                          {practiceDetails.fax_number || notSpecified}
                        </Text>
                      </Stack>
                    </Grid.Col>
                  </Grid>

                  {/* Website & Portal row */}
                  <Grid>
                    <Grid.Col span={{ base: 12, sm: 6 }}>
                      <Stack gap={2}>
                        <FieldLabel>
                          {t('shared:labels.website', 'Website')}
                        </FieldLabel>
                        <Text
                          size="sm"
                          c={practiceDetails.website ? 'inherit' : 'dimmed'}
                        >
                          {practiceDetails.website ? (
                            <Anchor
                              href={practiceDetails.website}
                              target="_blank"
                              rel="noopener noreferrer"
                              size="sm"
                              c="blue"
                            >
                              {practiceDetails.website.replace(
                                /^https?:\/\//,
                                ''
                              )}
                            </Anchor>
                          ) : (
                            notSpecified
                          )}
                        </Text>
                      </Stack>
                    </Grid.Col>
                    <Grid.Col span={{ base: 12, sm: 6 }}>
                      <Stack gap={2}>
                        <FieldLabel>
                          {t(
                            'practitioners.viewModal.practicePortal',
                            'Patient Portal'
                          )}
                        </FieldLabel>
                        <Text
                          size="sm"
                          c={
                            practiceDetails.patient_portal_url
                              ? 'inherit'
                              : 'dimmed'
                          }
                        >
                          {practiceDetails.patient_portal_url ? (
                            <Anchor
                              href={practiceDetails.patient_portal_url}
                              target="_blank"
                              rel="noopener noreferrer"
                              size="sm"
                              c="blue"
                            >
                              {practiceDetails.patient_portal_url.replace(
                                /^https?:\/\//,
                                ''
                              )}
                            </Anchor>
                          ) : (
                            notSpecified
                          )}
                        </Text>
                      </Stack>
                    </Grid.Col>
                  </Grid>

                  {/* Notes */}
                  <Stack gap={2}>
                    <FieldLabel>{t('shared:tabs.notes', 'Notes')}</FieldLabel>
                    <NotesView
                      value={practiceDetails.notes}
                      emptyText={notSpecified}
                    />
                  </Stack>

                  {/* Locations */}
                  {practiceDetails.locations &&
                    practiceDetails.locations.length > 0 && (
                      <div>
                        <FieldLabel mb={4}>
                          {t(
                            'practitioners.viewModal.practiceLocations',
                            'Locations'
                          )}
                        </FieldLabel>
                        <Stack gap={4}>
                          {practiceDetails.locations.map((loc, idx) => (
                            <Text key={idx} size="xs" c="dimmed">
                              {[
                                loc.label,
                                loc.address,
                                loc.city,
                                loc.state,
                                loc.zip,
                                loc.phone,
                              ]
                                .filter(Boolean)
                                .join(' - ')}
                            </Text>
                          ))}
                        </Stack>
                      </div>
                    )}
                </Stack>
              ) : (
                <Text size="sm" c="dimmed" fs="italic">
                  {t(
                    'practitioners.viewModal.practiceLoadError',
                    'Failed to load practice details'
                  )}
                </Text>
              )}
            </Stack>
          </Card>
        )}

        <ViewModalFooter
          onClose={onClose}
          onEdit={handleEdit}
          editLabel={t('practitioners.viewModal.editButton', 'Edit Practitioner')}
        />
      </Stack>

      {/* Practice Edit Modal */}
      <PracticeEditModal
        isOpen={showPracticeEditModal}
        onClose={() => setShowPracticeEditModal(false)}
        practiceData={practiceDetails}
        onSaved={handlePracticeSaved}
      />
    </Modal>
  );
};

export default PractitionerViewModal;
