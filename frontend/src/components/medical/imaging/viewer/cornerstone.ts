/** One-time Cornerstone setup and the image IDs the viewer loads. */

import { cache, init as initCore } from '@cornerstonejs/core';
import { init as initLoader } from '@cornerstonejs/dicom-image-loader';
import {
  Enums as MetadataEnums,
  metaData as metadataStore,
} from '@cornerstonejs/metadata';
import {
  PanTool,
  StackScrollTool,
  WindowLevelTool,
  ZoomTool,
  addTool,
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

let ready: Promise<void> | null = null;

const isTouchDevice = () =>
  typeof window !== 'undefined' &&
  window.matchMedia?.('(pointer: coarse)').matches === true;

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
  [WindowLevelTool, PanTool, ZoomTool, StackScrollTool].forEach(tool =>
    addTool(tool)
  );
  cache.setMaxCacheSize(
    isTouchDevice() ? TOUCH_CACHE_BYTES : DESKTOP_CACHE_BYTES
  );
};

/** Free decoded images and the loader's copies of the DICOM files. Call only once no viewport is open. */
export const releaseImageMemory = () => {
  cache.purgeCache();
  // The loader keeps each file's bytes as metadata, which purging the image cache leaves behind
  metadataStore.clear(MetadataEnums.MetadataModules.NATURALIZED);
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
