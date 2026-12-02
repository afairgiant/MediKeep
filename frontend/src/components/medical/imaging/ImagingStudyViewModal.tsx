import { useEffect, useState } from 'react';
import type { ReactNode } from 'react';
import {
  Alert,
  Anchor,
  Badge,
  Group,
  Modal,
  SimpleGrid,
  Skeleton,
  Stack,
  Table,
  Text,
  Title,
} from '@mantine/core';
import { useTranslation } from 'react-i18next';
import { useNavigate } from 'react-router-dom';
import NotesView from '../../shared/NotesView';
import ViewModalFooter from '../../shared/ViewModalFooter';
import OpenViewerButton from './OpenViewerButton';
import { ClickableTagBadge } from '../../common/ClickableTagBadge';
import { useDateFormat } from '../../../hooks/useDateFormat';
import { useTagColors } from '../../../hooks/useTagColors';
import { apiService } from '../../../services/api';
import logger from '../../../services/logger';
import { formatFileSize } from '../../../utils/helpers';
import { navigateToEntity } from '../../../utils/linkNavigation';
import {
  getModalityColor,
  getModalityLabel,
  getStudyTitle,
} from '../../../constants/imagingConstants';
import type {
  ImagingSeries,
  ImagingStudy,
  LinkOption,
} from '../../../types/imaging';

interface ImagingStudyViewModalProps {
  isOpen: boolean;
  onClose: () => void;
  study: ImagingStudy | null;
  onEdit: (_study: ImagingStudy) => void;
  procedureOptions?: LinkOption[];
  encounterOptions?: LinkOption[];
  practitionerOptions?: LinkOption[];
  linksLoading?: boolean;
  disableEdit?: boolean;
  disableEditTooltip?: string;
}

const DetailItem = ({ label, value }: { label: string; value: ReactNode }) => (
  <Stack gap={4}>
    <Text fw={500} size="sm" c="dimmed">
      {label}
    </Text>
    <Text size="sm" component="div">
      {value}
    </Text>
  </Stack>
);

/** The study's series, fetched while a study id is given. */
const useStudySeries = (studyId: number | undefined) => {
  const [series, setSeries] = useState<ImagingSeries[]>([]);
  const [loading, setLoading] = useState(false);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    setSeries([]);
    setFailed(false);
    if (studyId === undefined) return undefined;
    const controller = new AbortController();
    setLoading(true);
    apiService
      .getImagingStudySeries(studyId, controller.signal)
      .then((data: ImagingSeries[]) => setSeries(data ?? []))
      .catch((error: Error) => {
        if (error?.name === 'AbortError') return;
        logger.error('imaging_series_load_error', {
          message: 'Failed to load imaging series',
          studyId,
          error: error?.message,
          component: 'ImagingStudyViewModal',
        });
        setFailed(true);
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [studyId]);

  return { series, loading, failed };
};

const ImagingStudyViewModal = ({
  isOpen,
  onClose,
  study,
  onEdit,
  procedureOptions = [],
  encounterOptions = [],
  practitionerOptions = [],
  linksLoading = false,
  disableEdit = false,
  disableEditTooltip,
}: ImagingStudyViewModalProps) => {
  const { t } = useTranslation(['imaging', 'shared']);
  const { formatLongDate } = useDateFormat() as {
    formatLongDate: (_date: string) => string;
  };
  const navigate = useNavigate();
  const { getTagColor } = useTagColors();
  const { series, loading, failed } = useStudySeries(
    isOpen ? study?.id : undefined
  );

  if (!isOpen || !study) return null;

  const notSpecified = t('shared:labels.notSpecified', 'Not specified');
  const modalities = study.modalities ?? [];
  const tags = study.tags ?? [];

  const handleEdit = () => {
    onEdit(study);
    onClose();
  };

  const linkValue = (
    entityType: string,
    id: number | null,
    options: LinkOption[]
  ) => {
    if (!id) return notSpecified;
    const option = options.find(item => item.value === String(id));
    if (!option && linksLoading) {
      return t('form.loadingOptions', 'Loading...');
    }
    const label = option?.label ?? `#${id}`;
    return (
      <Anchor
        component="button"
        type="button"
        size="sm"
        onClick={() => navigateToEntity(entityType, id, navigate)}
      >
        {label}
      </Anchor>
    );
  };

  const fromFiles = [
    // Only a named study has a heading other than the files' description
    ...(study.title
      ? [
          {
            label: t('fields.description', 'Description'),
            value: study.study_description,
          },
        ]
      : []),
    {
      label: t('fields.studyDate', 'Study Date'),
      value: study.study_date ? formatLongDate(study.study_date) : notSpecified,
    },
    { label: t('fields.bodyPart', 'Body Part'), value: study.body_part },
    {
      label: t('fields.institution', 'Institution'),
      value: study.institution_name,
    },
    {
      label: t('fields.referringPhysician', 'Referring Physician'),
      value: study.referring_physician,
    },
    {
      label: t('fields.accessionNumber', 'Accession Number'),
      value: study.accession_number,
    },
    { label: t('fields.series', 'Series'), value: study.series_count },
    { label: t('fields.images', 'Images'), value: study.instance_count },
    {
      label: t('fields.size', 'Size'),
      value: formatFileSize(study.total_size),
    },
  ];

  return (
    <Modal
      opened={isOpen}
      onClose={onClose}
      title={t('view.title', 'Imaging Study Details')}
      size="lg"
      centered
      zIndex={2000}
    >
      <Stack gap="lg">
        <div>
          <Title order={3}>{getStudyTitle(study, t)}</Title>
          {modalities.length > 0 && (
            <Group gap="xs" mt="xs">
              {modalities.map(code => (
                <Badge
                  key={code}
                  variant="light"
                  color={getModalityColor(code)}
                >
                  {getModalityLabel(code, t)}
                </Badge>
              ))}
            </Group>
          )}
        </div>

        <div>
          <Title order={4} mb="sm">
            {t('view.fromFiles', 'From the Imported Files')}
          </Title>
          <SimpleGrid cols={{ base: 1, sm: 2 }} spacing="md">
            {fromFiles.map(item => (
              <DetailItem
                key={item.label}
                label={item.label}
                value={item.value ?? notSpecified}
              />
            ))}
          </SimpleGrid>
        </div>

        <div>
          <Title order={4} mb="sm">
            {t('view.linkedRecords', 'Linked Records')}
          </Title>
          <SimpleGrid cols={{ base: 1, sm: 3 }} spacing="md">
            <DetailItem
              label={t('fields.procedure', 'Procedure')}
              value={linkValue(
                'procedure',
                study.procedure_id,
                procedureOptions
              )}
            />
            <DetailItem
              label={t('fields.visit', 'Visit')}
              value={linkValue(
                'encounter',
                study.encounter_id,
                encounterOptions
              )}
            />
            <DetailItem
              label={t('fields.practitioner', 'Practitioner')}
              value={linkValue(
                'practitioner',
                study.practitioner_id,
                practitionerOptions
              )}
            />
          </SimpleGrid>
        </div>

        <div>
          <Title order={4} mb="sm">
            {t('view.seriesList', 'Series')}
          </Title>
          {loading && (
            <Skeleton
              height={60}
              aria-label={t('view.seriesLoading', 'Loading series...')}
            />
          )}
          {failed && (
            <Alert color="red" variant="light">
              {t('view.seriesError', 'The series list could not be loaded.')}
            </Alert>
          )}
          {!loading && !failed && series.length > 0 && (
            <Table striped>
              <Table.Thead>
                <Table.Tr>
                  <Table.Th>{t('fields.seriesNumber', 'No.')}</Table.Th>
                  <Table.Th>{t('fields.description', 'Description')}</Table.Th>
                  <Table.Th>{t('fields.modality', 'Modality')}</Table.Th>
                  <Table.Th>{t('fields.images', 'Images')}</Table.Th>
                </Table.Tr>
              </Table.Thead>
              <Table.Tbody>
                {series.map(item => (
                  <Table.Tr key={item.id}>
                    <Table.Td>{item.series_number ?? ''}</Table.Td>
                    <Table.Td>{item.series_description ?? ''}</Table.Td>
                    <Table.Td>
                      {item.modality ? getModalityLabel(item.modality, t) : ''}
                    </Table.Td>
                    <Table.Td>{item.instance_count}</Table.Td>
                  </Table.Tr>
                ))}
              </Table.Tbody>
            </Table>
          )}
        </div>

        {study.report_text && (
          <div>
            <Title order={4} mb="sm">
              {t('fields.report', 'Report')}
            </Title>
            <Text size="sm" style={{ whiteSpace: 'pre-wrap' }}>
              {study.report_text}
            </Text>
          </div>
        )}

        {study.notes && (
          <div>
            <Title order={4} mb="sm">
              {t('shared:tabs.notes', 'Notes')}
            </Title>
            <NotesView value={study.notes} />
          </div>
        )}

        {tags.length > 0 && (
          <div>
            <Title order={4} mb="sm">
              {t('shared:labels.tags', 'Tags')}
            </Title>
            <Group gap="xs">
              {tags.map(tag => (
                <ClickableTagBadge
                  key={tag}
                  tag={tag}
                  color={getTagColor(tag)}
                />
              ))}
            </Group>
          </div>
        )}

        <ViewModalFooter
          onClose={onClose}
          onEdit={handleEdit}
          disableEdit={disableEdit}
          disableEditTooltip={disableEditTooltip}
        >
          <OpenViewerButton studyId={study.id} variant="light" />
        </ViewModalFooter>
      </Stack>
    </Modal>
  );
};

export default ImagingStudyViewModal;
