/** One-time Cornerstone setup and the image IDs the viewer loads. */

import {
  Enums,
  cache,
  eventTarget,
  getShouldUseCPURendering,
  utilities,
  init as initCore,
  type Types,
} from '@cornerstonejs/core';
import { init as initLoader } from '@cornerstonejs/dicom-image-loader';
import {
  Enums as MetadataEnums,
  metaData as metadataStore,
} from '@cornerstonejs/metadata';
import {
  AngleTool,
  LengthTool,
  PanTool,
  RectangleROITool,
  StackScrollTool,
  WindowLevelTool,
  ZoomTool,
  addTool,
  annotation,
  init as initTools,
} from '@cornerstonejs/tools';
import { apiService } from '../../../../services/api';
import { handleUnauthorized } from '../../../../utils/loginRedirect';
import type { ImagingSeries } from '../../../../types/imaging';

const MB = 1024 * 1024;
// A 450-slice CT needs about 230 MB; phones and tablets get less room
const DESKTOP_CACHE_BYTES = 1024 * MB;
const TOUCH_CACHE_BYTES = 256 * MB;
// Each decode worker holds its own WASM decoders in memory
const MAX_DECODE_WORKERS = 2;
const NATURALIZED = MetadataEnums.MetadataModules.NATURALIZED;
// Thumbnails share the network with the shown series' images
const THUMBNAIL_CONCURRENCY = 2;

let ready: Promise<void> | null = null;

const isTouchDevice = () =>
  typeof window !== 'undefined' &&
  window.matchMedia?.('(pointer: coarse)').matches === true;

// Cached frames per DICOM file, so a multi-frame file is kept until its last frame leaves the cache
const cachedFrames = new Map<string, Set<string>>();

// The loader stores each file's bytes under its image ID without the frame number
const fileImageId = (imageId: string) => imageId.replace(/[?&]frame=\d+$/, '');

const onImageCached = (event: Event) => {
  const { imageId } = (event as Types.EventTypes.ImageCacheImageAddedEvent)
    .detail.image;
  const file = fileImageId(imageId);
  const frames = cachedFrames.get(file) ?? new Set<string>();
  frames.add(imageId);
  cachedFrames.set(file, frames);
};

const forgetFrame = (imageId: string) => {
  const file = fileImageId(imageId);
  const frames = cachedFrames.get(file);
  frames?.delete(imageId);
  // Metadata derived for a frame can hold the file's contents too
  metadataStore.clearQuery(NATURALIZED, imageId);
  if (frames?.size) return;
  cachedFrames.delete(file);
  metadataStore.clearQuery(NATURALIZED, file);
};

// A load that finishes after its cache entry was released still stores the file
const onImageLoaded = (event: Event) => {
  const { imageId } = (event as Types.EventTypes.ImageLoadedEvent).detail.image;
  if (!cache.getImageLoadObject(imageId)) forgetFrame(imageId);
};

const onImageFailed = (event: Event) =>
  forgetFrame(
    (event as Types.EventTypes.ImageLoadedFailedEvent).detail.imageId
  );

const onImageRemoved = (event: Event) =>
  forgetFrame(
    (event as Types.EventTypes.ImageCacheImageRemovedEvent).detail.imageId
  );

const setUp = async () => {
  await initCore();
  initLoader({
    maxWebWorkers: Math.min(
      MAX_DECODE_WORKERS,
      Math.max(1, Math.floor((navigator.hardwareConcurrency || 2) / 2))
    ),
    // The image endpoint is authenticated by the session cookie
    beforeSend: xhr => {
      xhr.withCredentials = true;
    },
    // The loader's own XHR bypasses the API client, so an expired session must be handled here
    errorInterceptor: error => {
      if (error.status === 401) handleUnauthorized(null);
    },
  });
  initTools();
  [
    WindowLevelTool,
    PanTool,
    ZoomTool,
    StackScrollTool,
    LengthTool,
    AngleTool,
    RectangleROITool,
  ].forEach(tool => addTool(tool));
  cache.setMaxCacheSize(
    isTouchDevice() ? TOUCH_CACHE_BYTES : DESKTOP_CACHE_BYTES
  );
  // The loader never frees a file's bytes itself, so they go when its decoded images do
  eventTarget.addEventListener(
    Enums.Events.IMAGE_CACHE_IMAGE_ADDED,
    onImageCached
  );
  eventTarget.addEventListener(
    Enums.Events.IMAGE_CACHE_IMAGE_REMOVED,
    onImageRemoved
  );
  eventTarget.addEventListener(Enums.Events.IMAGE_LOADED, onImageLoaded);
  eventTarget.addEventListener(Enums.Events.IMAGE_LOAD_FAILED, onImageFailed);
};

// Finished and running thumbnail renders by image ID; Cornerstone cannot run two for one image at once
const thumbnails = new Map<
  string,
  { render: Promise<HTMLCanvasElement>; settled: boolean }
>();
let freeThumbnailSlots = THUMBNAIL_CONCURRENCY;
const thumbnailQueue: { start: () => void; cancel: () => void }[] = [];

const takeThumbnailSlot = () =>
  new Promise<void>((resolve, reject) => {
    if (freeThumbnailSlots > 0) {
      freeThumbnailSlots -= 1;
      resolve();
      return;
    }
    thumbnailQueue.push({
      start: resolve,
      cancel: () => reject(new Error('Thumbnail cancelled')),
    });
  });

const freeThumbnailSlot = () => {
  const next = thumbnailQueue.shift();
  if (next) next.start();
  else freeThumbnailSlots += 1;
};

/**
 * A 256-pixel square canvas showing the image, drawn at most a few at a time and once per
 * image until releaseImageMemory, which rejects the ones not yet started. Do not draw on
 * the returned canvas; copy it.
 */
export const renderThumbnail = (
  imageId: string
): Promise<HTMLCanvasElement> => {
  const existing = thumbnails.get(imageId);
  if (existing) return existing.render;
  const render = takeThumbnailSlot().then(async () => {
    try {
      await initCornerstone();
      const canvas = document.createElement('canvas');
      await utilities.loadImageToCanvas({
        canvas,
        imageId,
        thumbnail: true,
        useCPURendering: getShouldUseCPURendering(),
      });
      return canvas;
    } finally {
      freeThumbnailSlot();
    }
  });
  const entry = { render, settled: false };
  thumbnails.set(imageId, entry);
  render.then(
    () => {
      entry.settled = true;
    },
    () => {
      entry.settled = true;
      // A failed render is tried again the next time it is asked for
      if (thumbnails.get(imageId) === entry) thumbnails.delete(imageId);
    }
  );
  return render;
};

/** Free decoded images and the loader's copies of the DICOM files. Call only once no viewport is open. */
export const releaseImageMemory = () => {
  cache.purgeCache();
  // The loader keeps each file's bytes as metadata, which purging the image cache leaves behind
  metadataStore.clear(NATURALIZED);
  cachedFrames.clear();
  // Waiting thumbnails would load images for a viewer that has closed
  thumbnailQueue.splice(0).forEach(job => job.cancel());
  // A running render stays listed, so reopening the viewer waits for it rather than starting another
  thumbnails.forEach((entry, imageId) => {
    if (entry.settled) thumbnails.delete(imageId);
  });
};

/** Remove every measurement; they last only while the viewer is open. */
export const clearAllMeasurements = () => {
  annotation.state.removeAllAnnotations();
};

/** Free one series' loaded images and their file bytes; loads still running are cached and evicted as usual. */
export const releaseSeriesImages = (imageIds: string[]) => {
  imageIds.forEach(imageId => {
    // Dropping a pending entry lets its late result be charged to the cache again if the ID is reloaded
    if (!cache.isLoaded(imageId)) return;
    cache.removeImageLoadObject(imageId);
    forgetFrame(imageId);
  });
};

/** Images either side of the current one that prefetch may load, given the size of one decoded image. */
export const getPrefetchReach = (imageBytes: number): number => {
  // A window over half the cache would evict the images it just loaded
  const windowImages = Math.floor(
    cache.getMaxCacheSize() / 2 / Math.max(imageBytes, 1)
  );
  return Math.max(1, Math.floor((windowImages - 1) / 2));
};

/** Initialise Cornerstone once per page load; later calls share the first. */
export const initCornerstone = (): Promise<void> => {
  if (!ready) {
    ready = setUp().catch(error => {
      ready = null;
      throw error;
    });
  }
  return ready;
};

const frameCount = (instance: ImagingSeries['instances'][number]) =>
  Math.max(instance.number_of_frames ?? 1, 1);

/** Images the viewer steps through: one per frame of every instance. */
export const getSeriesImageCount = (
  series: Pick<ImagingSeries, 'instances'>
): number =>
  series.instances.reduce((sum, instance) => sum + frameCount(instance), 0);

/** One image ID per frame, in the series' stored order. */
export const getSeriesImageIds = (
  studyId: number,
  series: Pick<ImagingSeries, 'instances'>
): string[] =>
  series.instances.flatMap(instance => {
    const url = `wadouri:${apiService.getImagingInstanceFileUrl(studyId, instance.id)}`;
    const frames = frameCount(instance);
    if (frames === 1) return [url];
    // The loader's frame numbers start at 1
    return Array.from({ length: frames }, (_, i) => `${url}?frame=${i + 1}`);
  });

/** The instance holding image index of a series, counting each frame as an image; null past the end. */
export const getSeriesInstanceAt = (
  series: Pick<ImagingSeries, 'instances'>,
  index: number
): ImagingSeries['instances'][number] | null => {
  let remaining = index;
  for (const instance of series.instances) {
    const frames = frameCount(instance);
    if (remaining < frames) return instance;
    remaining -= frames;
  }
  return null;
};

/** A single-frame image from the middle of the series, or null when it has none; multi-frame files are whole cines. */
export const getSeriesThumbnailImageId = (
  studyId: number,
  series: Pick<ImagingSeries, 'instances'>
): string | null => {
  const singles = series.instances.filter(
    instance => frameCount(instance) === 1
  );
  const middle = singles[Math.floor(singles.length / 2)];
  return middle ? getSeriesImageIds(studyId, { instances: [middle] })[0] : null;
};
