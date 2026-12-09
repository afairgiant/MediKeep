import { useEffect, useMemo, useRef, useState } from 'react';
import type { ComponentType, KeyboardEvent, ReactNode } from 'react';
import { Link, useParams } from 'react-router-dom';
import {
  Alert,
  Badge,
  Box,
  Button,
  Center,
  Container,
  Grid,
  Group,
  NavLink,
  Select,
  SegmentedControl,
  Skeleton,
  Slider,
  Stack,
  Text,
  Title,
} from '@mantine/core';
import { useMediaQuery } from '@mantine/hooks';
import { IconArrowLeft, IconBodyScan } from '@tabler/icons-react';
import { useTranslation } from 'react-i18next';
import { PageHeader as PageHeaderJs } from '../../components';
import DicomViewport from '../../components/medical/imaging/viewer/DicomViewport';
import type {
  DicomViewportHandle,
  VoiRange,
} from '../../components/medical/imaging/viewer/DicomViewport';
import DicomTagPanel from '../../components/medical/imaging/viewer/DicomTagPanel';
import SeriesThumbnail from '../../components/medical/imaging/viewer/SeriesThumbnail';
import ViewerToolbar from '../../components/medical/imaging/viewer/ViewerToolbar';
import { useFullscreen } from '../../components/medical/imaging/viewer/useFullscreen';
import {
  clearAllMeasurements,
  getSeriesImageCount,
  getSeriesImageIds,
  getSeriesInstanceAt,
  getSeriesThumbnailImageId,
  releaseImageMemory,
} from '../../components/medical/imaging/viewer/cornerstone';
import { useDateFormat } from '../../hooks/useDateFormat';
import { apiService } from '../../services/api';
import logger from '../../services/logger';
import {
  CT_WINDOW_PRESETS,
  DEFAULT_FRAME_RATE,
  VIEWER_TOOL_KEYS,
  isPointerTool,
  type PointerTool,
  type ViewerTool,
  getModalityColor,
  getModalityLabel,
  getStudyTitle,
} from '../../constants/imagingConstants';
import type { ImagingSeries, ImagingStudy } from '../../types/imaging';

// The shared page components are untyped JS; this declares the props this page passes
const PageHeader = PageHeaderJs as ComponentType<{
  title: string;
  icon: ReactNode;
  showBackButton: boolean;
}>;

type LoadState =
  | { status: 'loading' }
  | { status: 'notFound' }
  | { status: 'failed' }
  | { status: 'ready'; study: ImagingStudy; series: ImagingSeries[] };

const FROM_FILE = 'file';
const THUMBNAIL_SIZE = 56;
// Matches the md breakpoint the series list is shown from; the phone layout uses a menu instead
const WIDE_SCREEN = '(min-width: 62em)';
const PAGE_STEP = 10;
const KEY_MOVES: Record<string, number> = {
  ArrowUp: -1,
  ArrowLeft: -1,
  ArrowDown: 1,
  ArrowRight: 1,
  PageUp: -PAGE_STEP,
  PageDown: PAGE_STEP,
};
const DELETE_KEYS = ['Delete', 'Backspace'];
const MOVE_SHORTCUTS = [...Object.keys(KEY_MOVES), 'Home', 'End'];
const ALL_TOOLS = Object.keys(VIEWER_TOOL_KEYS) as ViewerTool[];
const TOOL_BY_KEY = new Map(
  ALL_TOOLS.map(tool => [VIEWER_TOOL_KEYS[tool].key, tool])
);
const TOOL_BY_CODE = new Map(
  ALL_TOOLS.map(tool => [VIEWER_TOOL_KEYS[tool].code, tool])
);

const toolForKey = (event: KeyboardEvent) =>
  TOOL_BY_KEY.get(event.key.toLowerCase()) ??
  // Layouts without Latin letters type another character, so the key's position stands in
  (/^[a-z]$/i.test(event.key) ? undefined : TOOL_BY_CODE.get(event.code));

const toVoiRange = (presetId: string): VoiRange | null => {
  const preset = CT_WINDOW_PRESETS.find(item => item.id === presetId);
  return preset
    ? {
        lower: preset.center - preset.width / 2,
        upper: preset.center + preset.width / 2,
      }
    : null;
};

const ImagingViewer = () => {
  const { t } = useTranslation(['imaging', 'shared']);
  const { formatLongDate } = useDateFormat() as {
    formatLongDate: (_date: string) => string;
  };
  const studyId = Number(useParams().studyId);
  const validId = Number.isInteger(studyId) && studyId > 0;
  const [load, setLoad] = useState<LoadState>({ status: 'loading' });
  const [seriesId, setSeriesId] = useState<number | null>(null);
  const [index, setIndex] = useState(0);
  const [failed, setFailed] = useState<ReadonlySet<number>>(new Set());
  const [preset, setPreset] = useState<string>(FROM_FILE);
  const [inverted, setInverted] = useState(false);
  const [playing, setPlaying] = useState(false);
  const [framesPerSecond, setFramesPerSecond] = useState(DEFAULT_FRAME_RATE);
  const [pointerTool, setPointerTool] = useState<PointerTool>('windowLevel');
  const [tagsOpen, setTagsOpen] = useState(false);
  // Thumbnails cost a download each, so they load only where the series list is shown
  const wide = useMediaQuery(WIDE_SCREEN);
  // The tools act on the shown image, so they wait for the series' first one
  const [hasImage, setHasImage] = useState(false);
  const [unavailable, setUnavailable] = useState(false);
  const viewportRef = useRef<DicomViewportHandle>(null);
  const {
    ref: fullscreenRef,
    fullscreen,
    supported: canFullscreen,
    toggle: toggleFullscreen,
  } = useFullscreen<HTMLDivElement>();

  // Decoded images can take hundreds of MB and nothing else frees them in this SPA
  useEffect(() => releaseImageMemory, []);
  // Measurements are not saved, so they go when the viewer closes
  useEffect(() => clearAllMeasurements, []);

  useEffect(() => {
    if (!validId) {
      setLoad({ status: 'notFound' });
      return undefined;
    }
    const controller = new AbortController();
    setLoad({ status: 'loading' });
    Promise.all([
      apiService.getImagingStudy(studyId, controller.signal),
      apiService.getImagingStudySeries(studyId, controller.signal),
    ])
      .then(([study, series]: [ImagingStudy, ImagingSeries[]]) => {
        setLoad({ status: 'ready', study, series });
        setSeriesId(series[0]?.id ?? null);
      })
      .catch((error: { name?: string; status?: number; message?: string }) => {
        if (error?.name === 'AbortError') return;
        logger.error('imaging_viewer_load_failed', {
          message: 'Failed to load the study for the viewer',
          studyId,
          error: error?.message,
          component: 'ImagingViewer',
        });
        setLoad({ status: error?.status === 404 ? 'notFound' : 'failed' });
      });
    return () => controller.abort();
  }, [studyId, validId]);

  const series = useMemo(
    () => (load.status === 'ready' ? load.series : []),
    [load]
  );
  const current = series.find(item => item.id === seriesId) ?? null;
  const imageIds = useMemo(
    () => (current ? getSeriesImageIds(studyId, current) : []),
    [studyId, current]
  );
  const total = imageIds.length;
  const voiRange = useMemo(() => toVoiRange(preset), [preset]);
  const imageCounts = useMemo(
    () => new Map(series.map(item => [item.id, getSeriesImageCount(item)])),
    [series]
  );
  const thumbnailIds = useMemo(
    () =>
      new Map(
        series.map(item => [item.id, getSeriesThumbnailImageId(studyId, item)])
      ),
    [studyId, series]
  );
  const shownInstanceId = current
    ? (getSeriesInstanceAt(current, index)?.id ?? null)
    : null;

  const seriesName = (item: ImagingSeries) =>
    item.series_description ||
    (item.series_number !== null
      ? t('viewer.seriesNumber', 'Series {{number}}', {
          number: item.series_number,
        })
      : t('fields.series', 'Series'));

  const selectSeries = (id: number) => {
    if (id === seriesId) return;
    setSeriesId(id);
    setIndex(0);
    setFailed(new Set());
    setPreset(FROM_FILE);
    setInverted(false);
    setPlaying(false);
    setHasImage(false);
  };

  const tools = useMemo(
    () =>
      new Set(
        ALL_TOOLS.filter(tool =>
          tool === 'play'
            ? total > 1
            : tool === 'fullscreen'
              ? canFullscreen
              : true
        )
      ),
    [total, canFullscreen]
  );
  const keyShortcuts = useMemo(
    () =>
      [
        ...MOVE_SHORTCUTS,
        ...DELETE_KEYS,
        ...ALL_TOOLS.filter(tool => tools.has(tool)).map(
          tool => VIEWER_TOOL_KEYS[tool].label
        ),
      ].join(' '),
    [tools]
  );

  // Moving by hand pauses playback, which would otherwise carry on from elsewhere
  const goTo = (next: number) => {
    setPlaying(false);
    setIndex(Math.min(Math.max(next, 0), Math.max(total - 1, 0)));
  };

  const toolActions: Record<Exclude<ViewerTool, PointerTool>, () => void> = {
    rotate: () => viewportRef.current?.rotate(),
    flipHorizontal: () => viewportRef.current?.flipHorizontal(),
    flipVertical: () => viewportRef.current?.flipVertical(),
    invert: () => setInverted(value => !value),
    play: () => setPlaying(value => !value),
    fullscreen: toggleFullscreen,
    tags: () => setTagsOpen(value => !value),
  };
  const runTool = (tool: ViewerTool) =>
    isPointerTool(tool) ? setPointerTool(tool) : toolActions[tool]();

  const resetView = () => {
    viewportRef.current?.reset();
    setPreset(FROM_FILE);
    setInverted(false);
  };

  const handleKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const tool = toolForKey(event);
    // Leaves browser shortcuts such as Ctrl+R alone
    const modified = event.ctrlKey || event.metaKey || event.altKey;
    if (event.key in KEY_MOVES) goTo(index + KEY_MOVES[event.key]);
    else if (event.key === 'Home') goTo(0);
    else if (event.key === 'End') goTo(total - 1);
    else if (DELETE_KEYS.includes(event.key) && !modified) {
      viewportRef.current?.deleteSelectedMeasurements();
    } else if (tool && tools.has(tool) && hasImage && !modified) {
      if (!event.repeat || VIEWER_TOOL_KEYS[tool].repeatable) runTool(tool);
    } else return;
    event.preventDefault();
  };

  const backPath = `/imaging-studies?view=${studyId}`;
  const header = (
    <PageHeader
      title={t('viewer.title', 'Imaging Viewer')}
      icon={<IconBodyScan size={24} />}
      // The page shows its own, more prominent back button
      showBackButton={false}
    />
  );
  const backButton = (
    <Button
      component={Link}
      to={backPath}
      variant="light"
      leftSection={<IconArrowLeft size={16} aria-hidden="true" />}
      style={{ alignSelf: 'flex-start' }}
    >
      {t('viewer.back', 'Back to Imaging Studies')}
    </Button>
  );

  if (load.status !== 'ready') {
    return (
      <Container size="xl" py="sm">
        {header}
        <Stack gap="sm" mt="md">
          {backButton}
          {load.status === 'loading' ? (
            <Stack aria-label={t('viewer.loading', 'Loading study...')}>
              <Skeleton height={32} width="40%" />
              <Skeleton height={420} />
            </Stack>
          ) : (
            <Alert color="red" variant="light">
              {load.status === 'notFound'
                ? t(
                    'viewer.notFound',
                    "This study couldn't be found, or you don't have access to it."
                  )
                : t(
                    'viewer.loadError',
                    "The study couldn't be loaded. Try again later."
                  )}
            </Alert>
          )}
        </Stack>
      </Container>
    );
  }

  const { study } = load;
  const isCt = current?.modality === 'CT';
  const position = t('viewer.position', 'Image {{current}} of {{total}}', {
    current: index + 1,
    total,
  });

  return (
    <Container size="xl" py="sm">
      {header}
      <Stack gap="sm" mt="md">
        {backButton}
        <div>
          <Title order={3}>{getStudyTitle(study, t)}</Title>
          <Group gap="xs" mt={4}>
            {study.study_date && (
              <Text size="sm" c="dimmed">
                {formatLongDate(study.study_date)}
              </Text>
            )}
            {(study.modalities ?? []).map(code => (
              <Badge key={code} variant="light" color={getModalityColor(code)}>
                {getModalityLabel(code, t)}
              </Badge>
            ))}
          </Group>
        </div>

        <Grid>
          <Grid.Col span={{ base: 12, md: 3 }}>
            <Box hiddenFrom="md">
              <Select
                label={t('fields.series', 'Series')}
                data={series.map(item => ({
                  value: String(item.id),
                  label: seriesName(item),
                }))}
                value={seriesId === null ? null : String(seriesId)}
                onChange={value => value && selectSeries(Number(value))}
                allowDeselect={false}
              />
            </Box>
            <Stack gap={0} visibleFrom="md">
              <Text fw={600} mb="xs">
                {t('fields.series', 'Series')}
              </Text>
              {series.map(item => (
                <NavLink
                  key={item.id}
                  component="button"
                  active={item.id === seriesId}
                  leftSection={
                    wide && (
                      <SeriesThumbnail
                        imageId={thumbnailIds.get(item.id) ?? null}
                        size={THUMBNAIL_SIZE}
                      />
                    )
                  }
                  label={seriesName(item)}
                  description={[
                    item.modality && getModalityLabel(item.modality, t),
                    t('viewer.imageCount', 'Images: {{total}}', {
                      total: imageCounts.get(item.id),
                    }),
                  ]
                    .filter(Boolean)
                    .join(' · ')}
                  onClick={() => selectSeries(item.id)}
                />
              ))}
            </Stack>
          </Grid.Col>

          <Grid.Col span={{ base: 12, md: 9 }}>
            <Stack
              ref={fullscreenRef}
              gap="xs"
              // The browser draws only this element in fullscreen, on a black backdrop
              {...(fullscreen && {
                h: '100%',
                p: 'md',
                bg: 'var(--mantine-color-body)',
              })}
            >
              <Group justify="space-between" gap="xs">
                {isCt ? (
                  <SegmentedControl
                    size="xs"
                    aria-label={t('viewer.window', 'Window')}
                    value={preset}
                    onChange={setPreset}
                    data={[
                      {
                        value: FROM_FILE,
                        label: t('viewer.presets.file', 'From file'),
                      },
                      ...CT_WINDOW_PRESETS.map(item => ({
                        value: item.id,
                        label: t(`viewer.presets.${item.id}`, item.label),
                      })),
                    ]}
                  />
                ) : (
                  <span />
                )}
                <ViewerToolbar
                  disabled={!hasImage}
                  onTool={runTool}
                  onReset={resetView}
                  onClearMeasurements={() =>
                    viewportRef.current?.clearMeasurements()
                  }
                  pointerTool={pointerTool}
                  tagsOpen={tagsOpen}
                  tools={tools}
                  inverted={inverted}
                  playing={playing}
                  framesPerSecond={framesPerSecond}
                  onFramesPerSecondChange={setFramesPerSecond}
                  fullscreen={fullscreen}
                />
              </Group>

              <Box
                tabIndex={0}
                onKeyDown={handleKeyDown}
                // The wheel moves through images, which pauses playback like the other ways of moving
                onWheel={() => setPlaying(false)}
                aria-keyshortcuts={keyShortcuts}
                pos="relative"
                h={fullscreen ? undefined : { base: 360, md: 560 }}
                bg="black"
                style={{
                  borderRadius: 4,
                  overflow: 'hidden',
                  ...(fullscreen && { flex: 1, minHeight: 0 }),
                }}
              >
                {unavailable ? (
                  <Center h="100%" p="md">
                    <Text c="white" ta="center">
                      {t(
                        'viewer.unavailable',
                        "The viewer couldn't start in this browser."
                      )}
                    </Text>
                  </Center>
                ) : total === 0 ? (
                  <Center h="100%">
                    <Text c="white">
                      {t('viewer.noImages', 'This series has no images.')}
                    </Text>
                  </Center>
                ) : (
                  <>
                    <DicomViewport
                      // A fresh viewport per series, so a late image from the last one cannot draw
                      key={seriesId}
                      ref={viewportRef}
                      imageIds={imageIds}
                      index={index}
                      onIndexChange={setIndex}
                      onImageFailed={failedIndex =>
                        setFailed(prev => new Set(prev).add(failedIndex))
                      }
                      onImageShown={shownIndex => {
                        setHasImage(true);
                        setFailed(prev => {
                          if (!prev.has(shownIndex)) return prev;
                          const next = new Set(prev);
                          next.delete(shownIndex);
                          return next;
                        });
                      }}
                      onUnavailable={() => setUnavailable(true)}
                      voiRange={voiRange}
                      inverted={inverted}
                      playing={playing}
                      framesPerSecond={framesPerSecond}
                      onPlaybackStopped={() => setPlaying(false)}
                      pointerTool={pointerTool}
                      label={`${current ? seriesName(current) : ''}, ${position}`}
                    />
                    {failed.has(index) && (
                      <Center
                        pos="absolute"
                        inset={0}
                        style={{ pointerEvents: 'none' }}
                      >
                        <Text c="white" bg="rgba(0,0,0,0.7)" p="sm">
                          {t(
                            'viewer.imageError',
                            "This image couldn't be displayed."
                          )}
                        </Text>
                      </Center>
                    )}
                  </>
                )}
              </Box>

              {total > 1 && (
                <Slider
                  min={0}
                  max={total - 1}
                  value={index}
                  onChange={goTo}
                  label={null}
                  aria-label={t('viewer.slider', 'Image')}
                />
              )}
              <Group justify="space-between" gap="xs">
                <Text size="sm">{position}</Text>
                <Text size="xs" c="dimmed">
                  {pointerTool === 'windowLevel'
                    ? t(
                        'viewer.controls',
                        'Drag to adjust brightness and contrast, right-drag to zoom, middle-drag to pan, scroll or use the arrow keys to move through images.'
                      )
                    : t(
                        'viewer.measureControls',
                        'Drag to measure; for an angle, click once more to place its second arm. Click a measurement to select it and press Delete to remove it. Right-drag to zoom, middle-drag to pan, scroll or use the arrow keys to move through images. Measurements are not saved.'
                      )}
                </Text>
              </Group>
              <DicomTagPanel
                studyId={studyId}
                instanceId={shownInstanceId}
                opened={tagsOpen}
                onClose={() => setTagsOpen(false)}
              />
            </Stack>
          </Grid.Col>
        </Grid>
      </Stack>
    </Container>
  );
};

export default ImagingViewer;
