import {
  useDeferredValue,
  useEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
} from 'react';
import {
  Alert,
  Box,
  Drawer,
  Group,
  Loader,
  Skeleton,
  Stack,
  Text,
  TextInput,
} from '@mantine/core';
import { IconSearch } from '@tabler/icons-react';
import { useTranslation } from 'react-i18next';
import { List, type RowComponentProps } from 'react-window';
import { apiService } from '../../../../services/api';
import logger from '../../../../services/logger';
import { formatFileSize } from '../../../../utils/helpers';
import type { DicomTag, ImagingInstanceTags } from '../../../../types/imaging';
import {
  filterTagRows,
  flattenTags,
  isPrivateTag,
  type TagRow,
} from './dicomTagRows';

interface DicomTagPanelProps {
  studyId: number;
  /** The image whose tags are shown; null while no image is on screen. */
  instanceId: number | null;
  opened: boolean;
  onClose: () => void;
}

type TagState =
  | { status: 'idle' }
  | { status: 'loading' }
  | { status: 'failed' }
  | { status: 'ready'; data: ImagingInstanceTags; instanceId: number };

const ROW_HEIGHT = 48;
const INDENT = 16;
// Scrolling through a series changes the image many times a second
const FETCH_DELAY_MS = 250;
// Enough to step back and forth near an image without refetching; each can be large
const MAX_CACHED_IMAGES = 20;

type RowProps = {
  rows: TagRow[];
  describe: (_tag: DicomTag) => { name: string; value: string };
  itemLabel: (_number: number) => string;
};

const TagListRow = ({
  index,
  style,
  ariaAttributes,
  rows,
  describe,
  itemLabel,
}: RowComponentProps<RowProps>) => {
  const row = rows[index];
  const rowStyle: CSSProperties = {
    ...style,
    paddingLeft: row.depth * INDENT,
    borderBottom: '1px solid var(--mantine-color-default-border)',
    display: 'flex',
    flexDirection: 'column',
    justifyContent: 'center',
    overflow: 'hidden',
  };
  if (row.kind === 'item') {
    return (
      <div {...ariaAttributes} style={rowStyle}>
        <Text size="xs" fw={600} c="dimmed">
          {itemLabel(row.number)}
        </Text>
      </div>
    );
  }
  const { name, value } = describe(row.tag);
  return (
    <div {...ariaAttributes} style={rowStyle}>
      <Group gap={6} wrap="nowrap">
        <Text size="xs" ff="monospace" c="dimmed" style={{ flexShrink: 0 }}>
          ({row.tag.tag}) {row.tag.vr}
        </Text>
        <Text size="xs" fw={600} truncate="end">
          {name}
        </Text>
      </Group>
      <Text size="sm" truncate="end" title={value}>
        {value}
      </Text>
    </div>
  );
};

/** Side drawer listing the shown image's DICOM header tags, with search. Non-modal, so the image stays usable. */
const DicomTagPanel = ({
  studyId,
  instanceId,
  opened,
  onClose,
}: DicomTagPanelProps) => {
  const { t } = useTranslation('imaging');
  const [state, setState] = useState<TagState>({ status: 'idle' });
  const [query, setQuery] = useState('');
  const deferredQuery = useDeferredValue(query);
  // Tags never change for a stored image; the most recently shown are kept, oldest dropped first
  const cache = useRef(new Map<number, ImagingInstanceTags>());

  useEffect(() => {
    if (!opened) return undefined;
    if (instanceId === null) {
      // Another image's tags must not stay up for a series with none
      setState({ status: 'idle' });
      return undefined;
    }
    const cached = cache.current.get(instanceId);
    if (cached) {
      cache.current.delete(instanceId);
      cache.current.set(instanceId, cached);
      setState({ status: 'ready', data: cached, instanceId });
      return undefined;
    }
    setState(prev => (prev.status === 'ready' ? prev : { status: 'loading' }));
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      apiService
        .getImagingInstanceTags(studyId, instanceId, controller.signal)
        .then((data: ImagingInstanceTags) => {
          cache.current.set(instanceId, data);
          if (cache.current.size > MAX_CACHED_IMAGES) {
            cache.current.delete(cache.current.keys().next().value!);
          }
          // A reply that lands after the image changed must not replace the newer one
          if (!controller.signal.aborted) {
            setState({ status: 'ready', data, instanceId });
          }
        })
        .catch((error: { name?: string; message?: string }) => {
          if (error?.name === 'AbortError' || controller.signal.aborted) return;
          logger.error('imaging_tags_load_failed', {
            message: 'Failed to load the DICOM tags of an image',
            studyId,
            error: error?.message,
            component: 'DicomTagPanel',
          });
          setState({ status: 'failed' });
        });
    }, FETCH_DELAY_MS);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [opened, studyId, instanceId]);

  const allRows = useMemo(
    () => (state.status === 'ready' ? flattenTags(state.data.tags) : []),
    [state]
  );
  const rows = useMemo(
    () => filterTagRows(allRows, deferredQuery),
    [allRows, deferredQuery]
  );
  const showing = state.status === 'ready' ? state.data : null;
  // The last image's tags stay up while the next one's load
  const stale = state.status === 'ready' && state.instanceId !== instanceId;

  const rowProps = useMemo<RowProps>(
    () => ({
      rows,
      describe: tag => ({
        name:
          tag.name ||
          (isPrivateTag(tag)
            ? t('viewer.tagPanel.privateTag', 'Private tag')
            : t('viewer.tagPanel.unknownTag', 'Unknown tag')),
        value:
          tag.binary_length !== null
            ? t('viewer.tagPanel.binary', 'Binary data, {{size}}', {
                size: formatFileSize(tag.binary_length),
              })
            : tag.items !== null
              ? t('viewer.tagPanel.itemCount', 'Items: {{count}}', {
                  count: tag.items.length,
                })
              : (tag.value ?? ''),
      }),
      itemLabel: number =>
        t('viewer.tagPanel.item', 'Item {{number}}', { number }),
    }),
    [rows, t]
  );

  return (
    <Drawer
      opened={opened}
      onClose={onClose}
      position="right"
      size="md"
      title={
        <Group gap="xs">
          <Text fw={600}>{t('viewer.tools.tags', 'DICOM tags')}</Text>
          {(state.status === 'loading' || stale) && (
            <Loader
              size="xs"
              aria-label={t('viewer.tagPanel.loading', 'Loading tags...')}
            />
          )}
        </Group>
      }
      // Non-modal: the image, its keys and the toolbar keep working while it is open
      withOverlay={false}
      trapFocus={false}
      lockScroll={false}
      closeOnClickOutside={false}
      // In fullscreen only the viewer is drawn, so a drawer portalled to the body would be hidden
      withinPortal={false}
      styles={{
        content: { display: 'flex', flexDirection: 'column' },
        body: {
          flex: 1,
          minHeight: 0,
          display: 'flex',
          flexDirection: 'column',
        },
      }}
    >
      <Stack gap="xs" style={{ flex: 1, minHeight: 0 }}>
        <TextInput
          aria-label={t('viewer.tagPanel.search', 'Search tags')}
          placeholder={t('viewer.tagPanel.search', 'Search tags')}
          leftSection={<IconSearch size={16} aria-hidden="true" />}
          value={query}
          onChange={event => setQuery(event.currentTarget.value)}
        />
        {instanceId === null && (
          <Text size="sm" c="dimmed">
            {t('viewer.noImages', 'This series has no images.')}
          </Text>
        )}
        {state.status === 'failed' && (
          <Alert color="red" variant="light">
            {t('viewer.tagPanel.loadError', "The tags couldn't be loaded.")}
          </Alert>
        )}
        {state.status === 'loading' && (
          <Stack gap="xs">
            {Array.from({ length: 8 }, (_, i) => (
              <Skeleton key={i} height={ROW_HEIGHT - 8} />
            ))}
          </Stack>
        )}
        {showing?.truncated && (
          <Alert color="yellow" variant="light">
            {t(
              'viewer.tagPanel.truncated',
              'This image has more tags or sequence items than can be shown, so some are left out.'
            )}
          </Alert>
        )}
        {state.status === 'ready' &&
          (rows.length === 0 ? (
            <Text size="sm" c="dimmed">
              {t('viewer.tagPanel.noMatches', 'No tags match your search.')}
            </Text>
          ) : (
            <Box style={{ flex: 1, minHeight: 0 }}>
              <List
                aria-label={t('viewer.tools.tags', 'DICOM tags')}
                rowComponent={TagListRow}
                rowCount={rows.length}
                rowHeight={ROW_HEIGHT}
                rowProps={rowProps}
                // Rendered before the list can measure itself, e.g. in tests
                defaultHeight={ROW_HEIGHT * 12}
                style={{ height: '100%' }}
              />
            </Box>
          ))}
      </Stack>
    </Drawer>
  );
};

export default DicomTagPanel;
